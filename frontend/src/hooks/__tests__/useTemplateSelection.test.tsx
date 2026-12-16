import { StrictMode } from 'react';
import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { getTemplateVersions } from '../../services/api';
import type { TemplateInfo, TemplateVersionInfo } from '../../types/ui-schema';
import { useTemplateSelection } from '../useTemplateSelection';

vi.mock('../../services/api', () => ({ getTemplateVersions: vi.fn() }));

const active: TemplateInfo = {
  name: 'Handover Documentation',
  path: 'handover',
  url: '',
  idta_number: '02004',
  title: null,
  sha: null,
  status: 'published',
  versions: ['2.0.3', '2.0.4'],
};
const item = (version: string): TemplateVersionInfo => ({ version, path: version, sha: null });
const older: TemplateInfo = { ...active, status: 'deprecated', versions: ['1.0'] };
const load = vi.mocked(getTemplateVersions);
afterEach(() => {
  cleanup();
  load.mockReset();
});

describe('classic template selection', () => {
  it('discards a late response from the same directory under a different status', async () => {
    let finish!: (items: TemplateVersionInfo[]) => void;
    load.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        })
    );
    load.mockResolvedValueOnce([item('1.0')]);
    const { result } = renderHook(useTemplateSelection, { wrapper: StrictMode });
    expect(load).not.toHaveBeenCalled();
    act(() => result.current.selectTemplate(active, '2.0.3'));
    const signal = load.mock.calls[0][2]!;
    expect(signal.aborted).toBe(false);
    await act(async () => result.current.selectTemplate(older, '1.0'));
    expect(signal.aborted).toBe(true);
    expect(load).toHaveBeenLastCalledWith(older.name, 'deprecated', expect.any(AbortSignal));
    await act(async () => finish([item('2.0.3')]));
    expect(result.current.selectedTemplate).toBe(older);
    expect(result.current.templateStatus).toBe('deprecated');
    expect(result.current.selectedVersion).toBe('1.0');
    expect(result.current.versions).toEqual({ status: 'ready', items: [item('1.0')] });
  });

  it('can retry a failed list without changing the release or refetching on a version change', async () => {
    load.mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce([item('2.0.4')]);
    const { result } = renderHook(useTemplateSelection);
    await act(async () => result.current.selectTemplate(active, '2.0.3'));
    expect(result.current.versions?.status).toBe('unavailable');
    act(() => result.current.retryVersions());
    expect(result.current.versions?.status).toBe('loading');
    await waitFor(() => expect(result.current.versions?.status).toBe('ready'));
    expect(result.current.selectedVersion).toBe('2.0.3');
    act(() => result.current.selectVersion('2.0.4'));
    expect(result.current.selectedVersion).toBe('2.0.4');
    expect(load).toHaveBeenCalledTimes(2);
  });

  it('clears a pin and the previous list when selecting another template, including legacy directories', async () => {
    load.mockResolvedValueOnce([item('2.0.3')]).mockImplementationOnce(() => new Promise(() => {}));
    const { result, unmount } = renderHook(useTemplateSelection);
    await act(async () => result.current.selectTemplate(active, '2.0.3'));
    expect(result.current.allowUnindexedVersion).toBe(false);
    act(() => result.current.selectTemplate({ ...active, name: 'Legacy', versions: [] }));
    expect(result.current.selectedVersion).toBeNull();
    expect(result.current.versions).toEqual({ status: 'loading' });
    expect(result.current.allowUnindexedVersion).toBe(true);
    unmount();
    expect(load.mock.calls[1][2]?.aborted).toBe(true);
  });
});

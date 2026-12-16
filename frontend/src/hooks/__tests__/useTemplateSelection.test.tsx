import { StrictMode } from 'react';
import { act, cleanup, render, renderHook, screen, waitFor } from '@testing-library/react';
import { afterEach, assert, describe, expect, it, vi } from 'vitest';
import { getTemplateVersions } from '../../services/api';
import type { TemplateInfo, TemplateVersionInfo } from '../../types/ui-schema';
import VersionPicker from '../../components/TemplateSelector/VersionPicker';
import { pending } from './pending';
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
  vi.useRealTimers();
});

describe('classic template selection', () => {
  it('discards a late response from the same directory under a different status', async () => {
    const late = pending<TemplateVersionInfo[]>();
    load.mockReturnValueOnce(late.promise);
    load.mockResolvedValueOnce([item('1.0')]);
    const { result } = renderHook(useTemplateSelection, { wrapper: StrictMode });
    expect(load).not.toHaveBeenCalled();
    act(() => result.current.selectTemplate(active, '2.0.3'));
    const signal = load.mock.calls[0]?.[2];
    assert.isDefined(signal, 'the version request must support cancellation');
    expect(signal.aborted).toBe(false);
    await act(async () => result.current.selectTemplate(older, '1.0'));
    expect(signal.aborted).toBe(true);
    expect(load).toHaveBeenLastCalledWith(older.name, 'deprecated', expect.any(AbortSignal));
    await act(async () => late.resolve([item('2.0.3')]));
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
    load.mockResolvedValueOnce([item('2.0.3')]).mockResolvedValueOnce([]);
    const { result, unmount } = renderHook(useTemplateSelection);
    await act(async () => result.current.selectTemplate(active, '2.0.3'));
    expect(result.current.allowUnindexedVersion).toBe(false);
    act(() => result.current.selectTemplate({ ...active, name: 'Legacy', versions: [] }));
    expect(result.current.selectedVersion).toBeNull();
    expect(result.current.versions).toEqual({ status: 'loading' });
    expect(result.current.allowUnindexedVersion).toBe(true);
    await waitFor(() => expect(result.current.versions).toEqual({ status: 'ready', items: [] }));
    render(
      <VersionPicker
        versions={result.current.versions}
        selected={result.current.selectedVersion}
        onChange={result.current.selectVersion}
        onRetry={result.current.retryVersions}
      />
    );
    expect(screen.queryByRole('combobox')).toBeNull();
    unmount();
    expect(load.mock.calls[1][2]?.aborted).toBe(true);
  });

  it('lets the user retry a stalled request and ignores its eventual result', async () => {
    vi.useFakeTimers();
    const stalled = pending<TemplateVersionInfo[]>();
    load.mockReturnValueOnce(stalled.promise).mockResolvedValueOnce([item('2.0.3')]);
    const { result } = renderHook(useTemplateSelection);
    act(() => result.current.selectTemplate(active, '2.0.3'));
    const signal = load.mock.calls[0]?.[2];
    assert.isDefined(signal);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    expect(result.current.versions?.status).toBe('unavailable');
    expect(signal.aborted).toBe(true);
    expect(result.current.selectedVersion).toBe('2.0.3');
    await act(async () => result.current.retryVersions());
    await act(async () => stalled.resolve([item('2.0.4')]));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    expect(result.current.versions).toEqual({ status: 'ready', items: [item('2.0.3')] });
    expect(load).toHaveBeenCalledTimes(2);
  });
});

import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import * as api from '../../services/magicImportApi';
import { useMagicImport } from './useMagicImport';

vi.mock('../../services/magicImportApi');

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

it('shows the unmapped values that are left after a field is read again', async () => {
  const job = { job_id: 'job', status: 'done' } as api.MagicImportJob;
  const result = (values: string[]) =>
    ({
      extractions: [{ path: 'ManufacturerName' }],
      unmapped_findings: values.map((value) => ({ value })),
    }) as api.MagicImportResult;
  vi.mocked(api.createMagicImportJob).mockResolvedValue(job);
  vi.mocked(api.getMagicImportJob).mockResolvedValue(job);
  vi.mocked(api.getMagicImportResult).mockResolvedValue(result(['ACME', 'blue']));
  vi.mocked(api.reExtractFields).mockResolvedValue(result(['blue']));
  const { result: hook } = renderHook(() =>
    useMagicImport({ templateName: 'T', templateStatus: 'published', form: {} as never })
  );
  const shown = () => hook.current.unmappedFindings.map((finding) => finding.value);

  await act(async () => {
    await hook.current.uploadPdf(new File([], 'datasheet.pdf'));
  });
  await waitFor(() => expect(shown()).toEqual(['ACME', 'blue']));
  await act(() => hook.current.reextractPaths(['ManufacturerName']));

  expect(shown()).toEqual(['blue']);
  act(() => hook.current.reset());
  expect(shown()).toEqual([]);
});

describe('while fields are read again', () => {
  const job = { job_id: 'job', status: 'done' } as api.MagicImportJob;
  const result = (value_raw: string) =>
    ({
      extractions: ['A', 'B'].map((path) => ({ path, value_raw })),
      unmapped_findings: [],
    }) as unknown as api.MagicImportResult;

  async function startReading() {
    let answer!: (result: api.MagicImportResult) => void;
    vi.mocked(api.createMagicImportJob).mockResolvedValue(job);
    vi.mocked(api.getMagicImportJob).mockResolvedValue(job);
    vi.mocked(api.getMagicImportResult).mockResolvedValue(result(''));
    vi.mocked(api.reExtractFields).mockReturnValue(new Promise((resolve) => (answer = resolve)));
    const { result: hook } = renderHook(() =>
      useMagicImport({ templateName: 'T', templateStatus: 'published', form: {} as never })
    );
    const values = () => hook.current.extractions.map((item) => item.value_raw);
    await act(async () => {
      await hook.current.uploadPdf(new File([], 'datasheet.pdf'));
    });
    await waitFor(() => expect(values()).toEqual(['', '']));
    let reading!: Promise<void>;
    act(() => {
      reading = hook.current.reextractPaths(['A', 'B']);
    });
    const finish = () =>
      act(async () => {
        answer(result('read'));
        await reading;
      });
    return { hook, values, finish };
  }

  it('keeps a value that is typed in', async () => {
    const { hook, values, finish } = await startReading();
    act(() => hook.current.updateExtraction('A', 'typed'));
    await finish();
    expect(values()).toEqual(['typed', 'read']);

    // Reading a field again on purpose still replaces the typed value.
    vi.mocked(api.reExtractFields).mockResolvedValue(result('read'));
    await act(() => hook.current.reextractPaths(['A']));
    expect(values()).toEqual(['read', 'read']);
  });

  it('takes the value for an empty field that is approved', async () => {
    const { hook, values, finish } = await startReading();
    act(() => hook.current.approveExtraction('A'));
    await finish();
    expect(values()).toEqual(['read', 'read']);
  });

  it('ignores the answer for an import that is no longer open', async () => {
    const { hook, values, finish } = await startReading();
    act(() => hook.current.reset());
    await finish();
    expect(values()).toEqual([]);
    expect(hook.current.result).toBeNull();
  });
});

import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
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

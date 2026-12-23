import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import MagicImportPanel from './MagicImportPanel';
import { useMagicImport } from './useMagicImport';

vi.mock('./useMagicImport');
vi.mock('./PdfViewer', () => ({ default: () => null }));

afterEach(cleanup);

const reextractPaths = vi.fn();

function show(unread_fields: string[] | undefined, more: object = {}) {
  vi.mocked(useMagicImport).mockReturnValue({
    job: { job_id: 'job', status: 'done' },
    result: { extractions: [], unread_fields },
    extractions: [],
    unmappedFindings: [],
    previewSnippets: [],
    pdfUrl: '/file.pdf',
    reextractPaths,
    ...more,
  } as never);
  render(<MagicImportPanel templateName="T" templateStatus="published" form={{} as never} />);
}

it('names the fields that could not be read and reads them again', () => {
  show(['SerialNumber', 'BatchNumber'], {
    extractions: ['SerialNumber', 'BatchNumber'].map((path) => ({
      path,
      value_raw: '',
      confidence: 0,
      status: 'empty',
    })),
  });

  const notice = screen.getByRole('alert');
  expect(notice.textContent).toContain('2 fields could not be read');
  expect(notice.textContent).toContain('SerialNumber');
  fireEvent.click(screen.getByRole('button', { name: 'Read again' }));

  expect(reextractPaths).toHaveBeenCalledExactlyOnceWith(['SerialNumber', 'BatchNumber']);
});

it('leaves out a field that the user has filled in', () => {
  show(['SerialNumber', 'BatchNumber'], {
    extractions: [
      { path: 'SerialNumber', value_raw: 'SN-1', confidence: 1, status: 'filled', user_edited: true },
    ],
  });

  const notice = screen.getByRole('alert');
  expect(notice.textContent).toContain('1 field could not be read');
  expect(notice.textContent).not.toContain('SerialNumber');
});

it.each([[[]], [undefined]])('shows no notice if every field was read', (unread) => {
  show(unread);

  expect(screen.queryByRole('alert')).toBeNull();
});

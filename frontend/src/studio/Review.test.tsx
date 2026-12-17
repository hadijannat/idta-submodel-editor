import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import Review from './Review';
import { BatchDialog } from './BatchDialog';
import { MaterialIdentifiers } from './MaterialIdentifiers';
import { Language } from './locale';
import { check, checkBatch } from './api';
import { download, saveJson } from './downloads';
import { printReport } from './desktop';
import type { Draft, Report } from './types';

vi.mock('./api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./api')>()),
  check: vi.fn(),
  checkBatch: vi.fn(),
}));
vi.mock('./downloads', () => ({ download: vi.fn(), saveJson: vi.fn() }));
vi.mock('./desktop', () => ({ printReport: vi.fn() }));

const draft: Draft = {
  id: 'local',
  rev: 1,
  label: 'Pump',
  updated: 1,
  format: 'json',
  target: '3.1',
  buyer: null,
  files: [],
  environment: {},
  history: [],
  citations: [],
};
const report: Report = {
  ready: true,
  format: 'json',
  target: '3.1',
  buyer: null,
  engine: 'test reader',
  issues: [],
  parts: [],
  reader: { status: 'not-tested' },
  roundtrip: true,
  sha256: 'test digest',
  data: 'e30=',
  size: 2,
};

const modalMethods = (['showModal', 'close'] as const).map((name) => ({
  name,
  original: Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, name),
}));

beforeEach(() => {
  // jsdom does not implement native modal dialogs in every supported runtime.
  Object.defineProperties(HTMLDialogElement.prototype, {
    showModal: {
      configurable: true,
      value: function (this: HTMLDialogElement) {
        this.open = true;
      },
    },
    close: {
      configurable: true,
      value: function (this: HTMLDialogElement) {
        this.open = false;
      },
    },
  });
  vi.mocked(check).mockImplementation(async (d) => ({ ...report, format: d.format }));
  vi.mocked(checkBatch).mockResolvedValue({
    count: 1,
    sha256: 'catalogue digest',
    data: 'e30=',
    products: [{ index: 1, label: 'Pump', report, file: 'pump.json' }],
  });
  vi.mocked(download).mockResolvedValue(true);
  vi.mocked(saveJson).mockResolvedValue(true);
});
afterEach(() => {
  cleanup();
  for (const { name, original } of modalMethods) {
    if (original) Object.defineProperty(HTMLDialogElement.prototype, name, original);
    else Reflect.deleteProperty(HTMLDialogElement.prototype, name);
  }
  vi.resetAllMocks();
});

const button = (name: string) => screen.findByRole('button', { name });

describe('material ID comparison', () => {
  it('omits empty and older reports', () => {
    const { container, rerender } = render(<MaterialIdentifiers />);
    expect(container).toBeEmptyDOMElement();
    rerender(<MaterialIdentifiers rows={[]} />);
    expect(container).toBeEmptyDOMElement();
  });

  it('localizes a single difference and keeps identifiers as text', () => {
    const rows = [{ element: 'Material', template: 'urn:other', pdf: 'urn:<example>' }];
    const { container } = render(
      <Language.Provider value="de">
        <MaterialIdentifiers rows={rows} />
      </Language.Provider>
    );
    expect(screen.getByText(/Eine semantische ID/)).toBeInTheDocument();
    expect(screen.getByText('urn:<example>')).toBeInTheDocument();
    expect(container.querySelector('mark, example')).toBeNull();
    expect(screen.getByText(/Tabellen 1 und 2/)).toHaveAttribute('rel', 'noreferrer');
  });
});

describe('review actions', () => {
  it.each(['Save report', 'Print report'])(
    'cancels a pending %s when a new format supersedes it',
    async (action) => {
      const verifyCatalogue = vi.fn(async () => {});
      const renderReview = (product: Draft) => (
        <Review
          draft={product}
          drafts={[product]}
          verifyCatalogue={verifyCatalogue}
          close={vi.fn()}
          fix={vi.fn()}
          buyer={vi.fn()}
          definitions={vi.fn()}
          mutate={vi.fn()}
        />
      );
      const view = render(renderReview(draft));
      const first = await button(action);
      let release!: () => void;
      const pending = new Promise<void>((resolve) => {
        release = resolve;
      });
      verifyCatalogue.mockImplementationOnce(() => pending);
      fireEvent.click(first);
      view.rerender(renderReview({ ...draft, format: 'xml', rev: 2 }));
      await screen.findByText('Pump.xml');
      await act(async () => {
        release();
        await pending;
      });
      expect(printReport).not.toHaveBeenCalled();
      expect(saveJson).not.toHaveBeenCalled();
      fireEvent.click(await button(action));
      if (action === 'Print report')
        await waitFor(() => expect(printReport).toHaveBeenCalledOnce());
      else
        await waitFor(() =>
          expect(saveJson).toHaveBeenCalledWith(
            'Pump-checks.json',
            expect.objectContaining({ file: 'Pump.xml' })
          )
        );
    }
  );

  it('discards a batch when the selected products change during a catalogue check', async () => {
    const other = { ...draft, id: 'second', label: 'Motor' };
    const products = [draft, other];
    const verifyCatalogue = vi.fn(async () => {});
    const open = vi.fn();
    const dialog = (id: string) => (
      <BatchDialog
        drafts={products}
        visibleIds={new Set([id])}
        verifyCatalogue={verifyCatalogue}
        close={vi.fn()}
        open={open}
      />
    );
    let finish!: () => void;
    const pending = new Promise<void>((resolve) => {
      finish = resolve;
    });
    verifyCatalogue.mockImplementationOnce(() => pending);
    const view = render(dialog(draft.id));
    fireEvent.click(await button('Run checks'));
    view.rerender(dialog(other.id));
    await act(async () => {
      finish();
      await pending;
    });
    expect(checkBatch).not.toHaveBeenCalled();
    expect(screen.queryByRole('button', { name: 'Download ZIP' })).toBeNull();
    expect(screen.getByText('Motor')).toBeInTheDocument();
    expect(screen.queryByText('Pump')).toBeNull();
    expect(await button('Run checks')).toBeEnabled();
  });

  it('keeps a failed row attached to its checked product when the filter changes', async () => {
    const second = { ...draft, id: 'second', label: 'Motor' };
    const products = [draft, second];
    const open = vi.fn();
    const verifyCatalogue = vi.fn(async () => {});
    vi.mocked(checkBatch).mockResolvedValueOnce({
      count: 1,
      sha256: 'catalogue digest',
      data: 'e30=',
      products: [
        { index: 1, label: draft.label, report, file: 'pump.json' },
        { index: 2, label: second.label, report: { ...report, ready: false } },
      ],
    });
    const dialog = (rows: Draft[]) => (
      <BatchDialog drafts={rows} verifyCatalogue={verifyCatalogue} close={vi.fn()} open={open} />
    );
    const view = render(dialog(products));
    fireEvent.click(await button('Run checks'));
    fireEvent.click(await button('All (2)'));
    fireEvent.click(await button('Open product'));
    expect(open).toHaveBeenLastCalledWith(second);
    view.rerender(dialog([second, draft]));
    expect(screen.queryByRole('button', { name: 'Open product' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Download ZIP' })).toBeNull();
    expect(await button('Run checks')).toBeEnabled();
  });

  it('limits batch choices to matching products but verifies the full workspace before delivery', async () => {
    const hidden = { ...draft, id: 'hidden', label: 'Other product' };
    const all = [draft, hidden];
    const verifyCatalogue = vi.fn(async () => {});
    render(
      <BatchDialog
        drafts={all}
        visibleIds={new Set([draft.id])}
        verifyCatalogue={verifyCatalogue}
        close={vi.fn()}
        open={vi.fn()}
      />
    );
    expect(screen.queryByText('Other product')).toBeNull();
    fireEvent.click(await button('Clear selection'));
    fireEvent.click(await button('Select up to 100'));
    fireEvent.click(await button('Run checks'));
    const downloadButton = await button('Download ZIP');
    expect(checkBatch).toHaveBeenCalledWith([draft], all, expect.any(AbortSignal));
    // The hidden draft changes after the review but before downloading.
    verifyCatalogue.mockRejectedValueOnce(new Error('Catalogue changed'));
    fireEvent.click(downloadButton);
    await screen.findByText('Catalogue changed');
    expect(verifyCatalogue).toHaveBeenLastCalledWith(all);
    expect(download).not.toHaveBeenCalled();
    expect(screen.queryByRole('button', { name: 'Download ZIP' })).toBeNull();
  });

  it.each(['Save report', 'Download ZIP'])(
    'allows %s to retry a local write failure without repeating the batch',
    async (action) => {
      const verifyCatalogue = vi.fn(async () => {});
      const write = action === 'Save report' ? vi.mocked(saveJson) : vi.mocked(download);
      write.mockRejectedValueOnce(new Error('File write failed'));
      render(
        <BatchDialog
          drafts={[draft]}
          verifyCatalogue={verifyCatalogue}
          close={vi.fn()}
          open={vi.fn()}
        />
      );
      fireEvent.click(await button('Run checks'));
      fireEvent.click(await button(action));
      await screen.findByText('File write failed');
      fireEvent.click(await button(action));
      await waitFor(() => expect(write).toHaveBeenCalledTimes(2));
      expect(checkBatch).toHaveBeenCalledOnce();
      expect(screen.queryByText('File write failed')).not.toBeInTheDocument();
      verifyCatalogue.mockRejectedValueOnce(new Error('Catalogue changed'));
      fireEvent.click(await button(action));
      await screen.findByText('Catalogue changed');
      expect(screen.queryByRole('button', { name: action })).not.toBeInTheDocument();
      expect(write).toHaveBeenCalledTimes(2);
    }
  );
});

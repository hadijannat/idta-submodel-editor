import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import Review from './Review';
import { BatchDialog } from './BatchDialog';
import { InputReport } from './InputReport';
import { MaterialIdentifiers } from './MaterialIdentifiers';
import { Language } from './locale';
import { buyerArchive, check, checkBatch } from './api';
import { download, saveJson } from './downloads';
import { printReport } from './desktop';
import type { Draft, Issue, Report } from './types';

vi.mock('./api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./api')>()),
  check: vi.fn(),
  buyerArchive: vi.fn(),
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
  const props = () => ({
    verifyCatalogue: vi.fn(async () => {}),
    close: vi.fn(),
    fix: vi.fn(),
    buyer: vi.fn(),
    definitions: vi.fn(),
    mutate: vi.fn(),
  });

  it('discloses omitted findings on an individual report', async () => {
    vi.mocked(check).mockResolvedValueOnce({ ...report, omittedIssues: 68 });
    render(<Review draft={draft} drafts={[draft]} {...props()} />);
    expect(await screen.findByText(/68 additional findings omitted/)).toBeVisible();
  });

  it('labels omitted findings on each affected batch result', async () => {
    vi.mocked(checkBatch).mockResolvedValueOnce({
      count: 0,
      sha256: 'catalogue digest',
      data: 'e30=',
      products: [
        { index: 1, label: draft.label, report: { ...report, ready: false, omittedIssues: 1 } },
      ],
    });
    render(
      <BatchDialog
        drafts={[draft]}
        verifyCatalogue={vi.fn(async () => {})}
        close={vi.fn()}
        open={vi.fn()}
      />
    );
    fireEvent.click(await button('Run checks'));
    expect(await screen.findByText(/1 additional finding omitted/)).toBeVisible();
  });

  it('localizes omitted findings on import and hides the notice on older reports', () => {
    const source = { ...report, size: 2, sha256: 'digest' };
    const dialog = (count?: number) => (
      <Language.Provider value="de">
        <InputReport
          candidate={draft}
          source={{ ...source, omittedIssues: count }}
          onChoose={vi.fn()}
        />
      </Language.Provider>
    );
    const view = render(dialog(64));
    expect(screen.getByText(/64 weitere Befunde ausgeblendet/)).toBeVisible();
    view.rerender(dialog(1));
    expect(screen.getByText(/1 weiterer Befund ausgeblendet/)).toBeVisible();
    for (const count of [0, undefined]) {
      view.rerender(dialog(count));
      expect(screen.queryByText(/ausgeblendet/)).toBeNull();
    }
  });

  describe('unnamed list members', () => {
    const path = 'submodels[1].submodelElements[0].value[0].value[0].value[1]';
    const issue: Issue = { group: 'template', severity: 'error', path, message: 'Enter list item.' };
    const server: Draft = {
      ...draft,
      environment: {
        submodels: [
          { modelType: 'Submodel', id: 'urn:first', idShort: 'Other' },
          {
            modelType: 'Submodel',
            id: 'urn:second',
            idShort: 'Server',
            submodelElements: [
              {
                modelType: 'SubmodelElementList',
                idShort: 'Endpoints',
                value: [
                  {
                    modelType: 'SubmodelElementCollection',
                    value: [
                      {
                        modelType: 'SubmodelElementList',
                        idShort: 'DiscoveryUrls',
                        value: [{ modelType: 'Property' }, { modelType: 'Property' }],
                      },
                    ],
                  },
                ],
              },
            ],
          },
        ],
      },
    };

    it.each([
      ['en', 'Fix', 'Item'],
      ['de', 'Ändern', 'Eintrag'],
    ] as const)('names the exact member in %s and keeps the original fix target', async (lang, fix, item) => {
      const first = { ...issue, path: path.slice(0, -2) + '0]' };
      vi.mocked(check).mockResolvedValue({ ...report, ready: false, issues: [first, issue] });
      const actions = props();
      render(
        <Language.Provider value={lang}>
          <Review draft={server} drafts={[server]} {...actions} />
        </Language.Provider>
      );
      const trail = 'Server / Endpoints / ' + item + ' 1 / DiscoveryUrls / ' + item + ' ';
      expect(await screen.findByText(trail + '1')).toBeVisible();
      expect(screen.getByText(trail + '2')).toBeVisible();
      expect(screen.getByText(path)).toBeVisible();
      expect(screen.getAllByText(issue.message)).toHaveLength(2);
      fireEvent.click(screen.getByRole('button', { name: fix, description: trail + '2' }));
      expect(actions.fix).toHaveBeenCalledOnce();
      expect(actions.fix.mock.calls[0][0]).toBe(issue);
    });

    it('does not guess at missing, malformed, unrelated or partial locations', async () => {
      const issues: Issue[] = [
        { ...issue, group: 'buyer' },
        { ...issue, path: path + '.MissingField' },
        { ...issue, path: path.replace('submodels[1]', 'submodels[0]') },
        { ...issue, path: path.replace('submodelElements', 'value') },
        { ...issue, path: path.replace('.value[1]', '.value[9]') },
        { ...issue, path: path.replace('.value[1]', '.value[0].value[1]') },
        { ...issue, path: path.replace('.value[1]', '') },
      ];
      vi.mocked(check).mockResolvedValue({ ...report, ready: false, issues });
      render(<Review draft={server} drafts={[server]} {...props()} />);
      await screen.findByText(path);
      expect(screen.queryByText(/Server \/ Endpoints/)).toBeNull();
      expect(screen.getAllByRole('button', { name: 'Fix' })).toHaveLength(issues.length);
      for (const row of issues) expect(screen.getByText(row.path)).toBeVisible();
    });
  });

  it('shows BaSyx Java only for AASX and starts with the 3-arg check', async () => {
    const view = render(<Review draft={draft} drafts={[draft]} {...props()} />);
    await button('Save report');
    expect(screen.queryByRole('checkbox', { name: /BaSyx Java/ })).toBeNull();
    const aasx: Draft = { ...draft, format: 'aasx-xml', rev: 2 };
    view.rerender(<Review draft={aasx} drafts={[aasx]} {...props()} />);
    expect(await screen.findByRole('checkbox', { name: /BaSyx Java/ })).not.toBeChecked();
    await waitFor(() => expect(check).toHaveBeenLastCalledWith(aasx, [aasx], expect.anything()));
    expect(vi.mocked(check).mock.calls.every((c) => c.length === 3)).toBe(true);
  });

  it('reruns check with the BaSyx Java profile on opt-in and without it when off', async () => {
    const aasx: Draft = { ...draft, format: 'aasx-json' };
    render(<Review draft={aasx} drafts={[aasx]} {...props()} />);
    const box = await screen.findByRole('checkbox', { name: /BaSyx Java/ });
    await waitFor(() => expect(check).toHaveBeenCalledTimes(1));
    fireEvent.click(box);
    await waitFor(() =>
      expect(check).toHaveBeenLastCalledWith(
        aasx,
        [aasx],
        expect.anything(),
        'basyx-java-explicit-order'
      )
    );
    expect(box).toBeChecked();
    fireEvent.click(box);
    await waitFor(() => expect(check).toHaveBeenCalledTimes(3));
    expect(check).toHaveBeenLastCalledWith(aasx, [aasx], expect.anything());
    expect(box).not.toBeChecked();
  });

  it('offers explicit instance kinds only for AAS 3.1 JSON packages and resets on edit', async () => {
    const item: Draft = { ...draft, format: 'aasx-json' };
    const open = (d: Draft) => <Review draft={d} drafts={[d]} {...props()} />;
    const view = render(open(draft));
    const box = () => screen.queryByRole('checkbox', { name: /instance kind/i });
    await button('Save report');
    expect(box()).toBeNull();
    view.rerender(open({ ...item, target: '3.0' }));
    await button('Save report');
    expect(box()).toBeNull();
    view.rerender(open({ ...item, format: 'aasx-xml' }));
    await button('Save report');
    expect(box()).toBeNull();
    view.rerender(open(item));
    await button('Save report');
    expect(box()).not.toBeChecked();
    const order = screen.getByRole('checkbox', { name: /BaSyx Java/ });
    fireEvent.click(order);
    expect(box()).toBeDisabled();
    fireEvent.click(order);
    fireEvent.click(box()!);
    expect(order).toBeDisabled();
    expect(box()).toBeChecked();
    await waitFor(() =>
      expect(check).toHaveBeenLastCalledWith(
        item,
        [item],
        expect.anything(),
        'aasx-json-explicit-instance'
      )
    );
    const edited = { ...item, rev: 2 };
    view.rerender(open(edited));
    await button('Save report');
    expect(box()).not.toBeChecked();
    expect(check).toHaveBeenLastCalledWith(edited, [edited], expect.anything());
  });

  it('reports the instance count in German and preserves the option for the buyer ZIP', async () => {
    const item: Draft = { ...draft, format: 'aasx-json' };
    const writerProfile = 'aasx-json-explicit-instance' as const;
    vi.mocked(buyerArchive).mockResolvedValue(new Uint8Array([1, 2]));
    render(
      <Language.Provider value="de">
        <Review draft={item} drafts={[item]} {...props()} />
      </Language.Provider>
    );
    const opt = await screen.findByRole('checkbox', { name: /Instanzart/ });
    await waitFor(() => expect(check).toHaveBeenCalledOnce());
    vi.mocked(check).mockResolvedValueOnce({
      ...report,
      format: 'aasx-json',
      writerProfile,
      explicitInstanceDefaults: 2,
    });
    fireEvent.click(opt);
    expect(await screen.findByText(/Explizite Instanzarten · 2/)).toBeInTheDocument();
    fireEvent.click(await button('Kunden-ZIP'));
    await waitFor(() => expect(buyerArchive).toHaveBeenCalledOnce());
    expect(vi.mocked(buyerArchive).mock.calls[0][5]).toBe(writerProfile);
  });

  it('ignores a stale pending review after the profile changes again', async () => {
    const aasx: Draft = { ...draft, format: 'aasx-json' };
    render(<Review draft={aasx} drafts={[aasx]} {...props()} />);
    const box = await screen.findByRole('checkbox', { name: /BaSyx Java/ });
    await waitFor(() => expect(check).toHaveBeenCalledTimes(1));
    let release!: (r: Report) => void;
    vi.mocked(check).mockImplementationOnce(
      () =>
        new Promise<Report>((r) => {
          release = r;
        })
    );
    fireEvent.click(box);
    await waitFor(() => expect(check).toHaveBeenCalledTimes(2));
    vi.mocked(check).mockResolvedValueOnce({
      ...report,
      format: 'aasx-json',
      sha256: 'current digest',
    });
    fireEvent.click(box);
    await screen.findByText(/current digest/);
    await act(async () => release({ ...report, format: 'aasx-json', sha256: 'stale digest' }));
    expect(screen.queryByText(/stale digest/)).toBeNull();
    expect(screen.getByText(/current digest/)).toBeInTheDocument();
  });

  it('passes the selected profile to the buyer ZIP as the sixth argument', async () => {
    vi.mocked(buyerArchive).mockResolvedValue(new Uint8Array([1, 2]));
    const aasx: Draft = { ...draft, format: 'aasx-json' };
    render(<Review draft={aasx} drafts={[aasx]} {...props()} />);
    fireEvent.click(await screen.findByRole('checkbox', { name: /BaSyx Java/ }));
    await waitFor(() =>
      expect(check).toHaveBeenLastCalledWith(
        aasx,
        [aasx],
        expect.anything(),
        'basyx-java-explicit-order'
      )
    );
    fireEvent.click(await button('Buyer ZIP'));
    await waitFor(() => expect(buyerArchive).toHaveBeenCalledOnce());
    expect(vi.mocked(buyerArchive).mock.calls[0][5]).toBe('basyx-java-explicit-order');
  });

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

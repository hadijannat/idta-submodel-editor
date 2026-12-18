// SPDX-License-Identifier: MPL-2.0
import { useSyncExternalStore } from 'react';
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { makeExamples } from './catalogueExamples';
import { makeShell, subRef } from './model';
import { defaults } from './storage';
import Studio from './Studio';
import { useWorkspace } from './useWorkspace';
import type { Buyer, Catalogue, Draft, Element, Submodel } from './types';
import { draft, quickStarts } from '../../tests/studioFixtures';

vi.mock('./useWorkspace', () => ({ useWorkspace: vi.fn() }));
vi.mock('./catalogueExamples', () => ({ makeExamples: vi.fn() }));
// The two buyer dialogs are not under test. Each stands in as one recognisable control.
vi.mock('./BuyerDesigner', () => ({ default: () => <p>Requirement designer</p> }));
const request = vi.hoisted(
  (): Buyer => ({
    schemaVersion: 1,
    name: 'Fictional buyer',
    version: '1',
    template: 'any',
    target: '3.1',
    format: 'aasx-json',
    languages: ['en'],
    require: [],
  })
);
vi.mock('./BuyerDialog', () => ({
  default: ({ apply }: { apply: (profile: Buyer, store: boolean) => Promise<void> }) => (
    <button onClick={() => void apply(request, true)}>Save request</button>
  ),
}));

const element = (idShort: string, modelType = 'Property', more: object = {}): Element => ({
  idShort,
  modelType,
  ...more,
});
const words = (idShort: string, text?: string) =>
  element(idShort, 'MultiLanguageProperty', text ? { value: [{ language: 'en', text }] } : {});
// The nameplate fields the editor shows. A product fills all but the marking file.
function nameplate(id?: string, postalCode = '8010', marked = false): Submodel {
  const value = (text: string) => (id ? { value: text } : {});
  return {
    modelType: 'Submodel',
    id: id ? 'urn:test:' + id + ':plate' : 'urn:test:template',
    idShort: 'Nameplate',
    semanticId: subRef('https://admin-shell.io/idta/cds/nameplate/4'),
    submodelElements: [
      words('ManufacturerName', id && 'Fictional Pumps'),
      element('AddressInformation', 'SubmodelElementCollection', {
        value: [
          words('StreetName'),
          element('StreetNo'),
          words('CityName', id && 'Graz'),
          element('PostalCode', 'Property', value(postalCode)),
          element('CountryCode', 'Property', value('AT')),
        ],
      }),
      words('TypeNameOfProduct', id && 'Pump'),
      element('CompanyLogo', 'File', { contentType: 'image/png' }),
      ...[
        'ManufacturerId',
        'SerialNumber',
        'ArticleNumber',
        'UniqueProductIdentifier',
        'ProductTypeId',
        'ModelNameOfProduct',
        'OrderCodeOfProduct',
        'CountryOfOrigin',
        'DateOfManufacture',
      ].map((name) => element(name)),
      element('Markings', 'SubmodelElementList', {
        typeValueListElement: 'SubmodelElementCollection',
        value: [
          {
            modelType: 'SubmodelElementCollection',
            value: [
              element('MarkingFile', 'File', {
                contentType: 'image/png',
                ...(marked ? { value: '/aasx/files/ce.png' } : {}),
              }),
              element('TypeOfConformityRegulation', 'Property', marked ? {} : value('CE')),
              ...[
                'IdentifierOfCertificate',
                'CertificateSupplement',
                'DateOfIssue',
                'EndOfValidity',
                'AdditionalMarkingText',
              ].map((name) => element(name)),
            ],
          },
        ],
      }),
    ],
  };
}
const catalogue: Catalogue = {
  ...quickStarts,
  '02006': { ...quickStarts['02006'], environment: { submodels: [nameplate()] } },
};

const product = (id: string): Draft => ({
  ...draft(id),
  environment: {
    submodels: ['Data', 'Service'].map((idShort) => ({
      modelType: 'Submodel',
      id: 'urn:test:' + id + ':' + idShort,
      idShort,
    })),
  },
});
// One empty marking file and one identifier with a trailing space.
function plated(id: string, postalCode?: string, marked?: boolean): Draft {
  const submodels = [
    nameplate(id, postalCode, marked),
    { modelType: 'Submodel', id: 'urn:test:' + id + ':data ', idShort: 'TechnicalData' },
  ];
  return {
    ...draft(id),
    environment: { submodels, assetAdministrationShells: [makeShell(submodels)] },
  };
}

// The stand-in keeps products as the workspace does, without storage.
let drafts: Draft[];
const watchers = new Set<() => void>();
function keep(next: Draft[]) {
  drafts = next;
  watchers.forEach((notify) => notify());
}
const watch = (notify: () => void) => {
  watchers.add(notify);
  return () => void watchers.delete(notify);
};
const updateDraft = vi.fn((next: Draft) =>
  keep(drafts.map((item) => (item.id === next.id ? next : item)))
);
const addDrafts = vi.fn((items: Draft[]) => keep([...drafts, ...items]));
const removeDraft = vi.fn<(item: Draft) => Promise<string>>();
const commit = vi.fn<() => Promise<string>>();
function useLocalProducts(active: string) {
  const current = useSyncExternalStore(watch, () => drafts);
  return {
    catalogue,
    setCatalogue: vi.fn(),
    startup: '',
    retry: vi.fn(),
    draft: current.find((item) => item.id === active),
    drafts: current,
    latest: (id: string) => drafts.find((item) => item.id === id),
    updateDraft,
    addDrafts,
    async removeDraft(item: Draft) {
      const result = await removeDraft(item);
      if (result === 'saved') keep(drafts.filter((other) => other.id !== item.id));
      return result;
    },
    commit,
    status: 'saved',
    failed: '',
    verifyCatalogue: vi.fn(),
    prefs: defaults,
    settings: vi.fn(),
  } as unknown as ReturnType<typeof useWorkspace>;
}

// Back and Forward change the address at once and report it in a later task.
const address = (hash: string) => history.replaceState(null, '', '/studio' + hash);
const report = () => act(() => void window.dispatchEvent(new HashChangeEvent('hashchange')));
const travel = (hash: string) => {
  address(hash);
  report();
};
const section = (name: string) =>
  screen
    .getByRole('navigation', { name: 'Editing sections' })
    .querySelector<HTMLElement>('button[aria-current="page"]')
    ?.textContent?.startsWith(name);
// A section shows the number of fields it holds after its name.
const open = (name: string | RegExp) =>
  fireEvent.click(
    screen.getByRole('button', { name: typeof name === 'string' ? new RegExp('^' + name) : name })
  );

const browser = {
  showModal: Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'showModal'),
  close: Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'close'),
  scrollIntoView: Element.prototype.scrollIntoView,
  scrollTo: window.scrollTo,
};

beforeEach(() => {
  // jsdom does not implement native modal dialogs or scrolling.
  Object.defineProperties(HTMLDialogElement.prototype, {
    showModal: {
      configurable: true,
      value(this: HTMLDialogElement) {
        this.open = true;
      },
    },
    close: {
      configurable: true,
      value(this: HTMLDialogElement) {
        this.open = false;
      },
    },
  });
  Element.prototype.scrollIntoView = vi.fn();
  window.scrollTo = vi.fn();
  drafts = [product('pump'), product('valve')];
  for (const mock of [updateDraft, addDrafts, removeDraft, commit]) mock.mockClear();
  removeDraft.mockReset();
  commit.mockReset();
  vi.mocked(makeExamples).mockReset();
  vi.mocked(useWorkspace).mockImplementation(useLocalProducts);
  address('');
});
afterEach(() => {
  cleanup();
  watchers.clear();
  for (const name of ['showModal', 'close'] as const) {
    if (browser[name]) Object.defineProperty(HTMLDialogElement.prototype, name, browser[name]);
    else Reflect.deleteProperty(HTMLDialogElement.prototype, name);
  }
  if (browser.scrollIntoView) Element.prototype.scrollIntoView = browser.scrollIntoView;
  else Reflect.deleteProperty(Element.prototype, 'scrollIntoView');
  window.scrollTo = browser.scrollTo;
});

describe('Studio navigation', () => {
  it('opens the product named by the address and lists products otherwise', () => {
    address('#product/valve');
    render(<Studio />);
    expect(screen.getByLabelText('Switch product')).toHaveValue('valve');
    travel('#product/gone');
    expect(screen.queryByLabelText('Switch product')).toBeNull();
    expect(screen.getAllByRole('button', { name: 'Open example' })[0]).toBeVisible();
  });

  it('starts each product that Back or Forward opens on its first submodel and section, without the earlier undo steps', () => {
    address('#product/pump');
    render(<Studio />);
    fireEvent.change(screen.getByLabelText('Switch submodel'), { target: { value: '1' } });
    open('Identifiers');
    fireEvent.change(screen.getByLabelText('Draft label'), { target: { value: 'Pump 2' } });
    expect(updateDraft).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('button', { name: 'Undo' })).toBeEnabled();
    expect(section('Identifiers')).toBe(true);

    travel('#product/valve');
    expect(screen.getByLabelText('Switch product')).toHaveValue('valve');
    expect(screen.getByLabelText('Switch submodel')).toHaveValue('0');
    expect(section('All fields')).toBe(true);
    expect(screen.getByRole('button', { name: 'Undo' })).toBeDisabled();
    travel('#product/pump');
    expect(section('All fields')).toBe(true);
    expect(screen.getByRole('button', { name: 'Undo' })).toBeDisabled();
  });

  it('refuses an edit made after Back changed the address and before its hash event', () => {
    address('#product/pump');
    render(<Studio />);
    open('Identifiers');
    address('#product/valve');
    fireEvent.change(screen.getByLabelText('Draft label'), { target: { value: 'Wrong product' } });
    expect(updateDraft).not.toHaveBeenCalled();
    expect(screen.getByRole('alert')).toHaveTextContent('The draft changed during this action.');
    report();
    expect(screen.getByLabelText('Switch product')).toHaveValue('valve');
  });

  it('records a visit from the product switch and none for the product already open', () => {
    address('#product/pump');
    render(<Studio />);
    const entries = history.length;
    fireEvent.change(screen.getByLabelText('Switch product'), { target: { value: 'valve' } });
    expect(location.hash).toBe('#product/valve');
    expect(history.length).toBe(entries + 1);
    fireEvent.change(screen.getByLabelText('Switch product'), { target: { value: 'valve' } });
    expect(history.length).toBe(entries + 1);
  });

  async function removePump(result: string, during: string) {
    let finish!: (value: string) => void;
    removeDraft.mockReturnValue(new Promise((resolve) => (finish = resolve)));
    render(<Studio />);
    open('Remove pump');
    open('Delete draft');
    expect(removeDraft).toHaveBeenCalledWith(drafts[0]);
    travel(during);
    // The pending deletion still owns its dialog on the new address.
    expect(screen.getByRole('dialog')).toHaveTextContent('Delete local draft?');
    const entries = history.length;
    await act(async () => finish(result));
    return entries;
  }

  it('leaves the address of a product whose deletion finishes after Forward returned to it', async () => {
    const entries = await removePump('saved', '#product/pump');
    expect(location.pathname + location.hash).toBe('/studio');
    expect(history.length).toBe(entries);
  });

  it('stays on another product when a deletion finishes there', async () => {
    await removePump('saved', '#product/valve');
    expect(location.hash).toBe('#product/valve');
    expect(screen.getByLabelText('Switch product')).toHaveValue('valve');
  });

  it('keeps the address of a product whose deletion was refused', async () => {
    await removePump('conflict', '#product/pump');
    expect(location.hash).toBe('#product/pump');
    expect(screen.getByRole('alert')).toHaveTextContent('Could not delete “pump”.');
  });

  it('keeps the product list when an example finishes after the user chose Home again', async () => {
    let finish!: (value: Draft[]) => void;
    vi.mocked(makeExamples).mockReturnValue(new Promise((resolve) => (finish = resolve)));
    render(<Studio />);
    fireEvent.click(screen.getAllByRole('button', { name: 'Open example' })[0]);
    // Home is already the address, so only the visit itself can tell the two apart.
    open('Supplier Studio home');
    await act(async () => finish([product('example')]));
    expect(addDrafts).toHaveBeenCalledTimes(1);
    expect(location.hash).toBe('');
  });

  it('opens the first example when the user stayed on the product list', async () => {
    vi.mocked(makeExamples).mockResolvedValue([product('example')]);
    render(<Studio />);
    await act(async () =>
      fireEvent.click(screen.getAllByRole('button', { name: 'Open example' })[0])
    );
    expect(location.hash).toBe('#product/example');
    expect(screen.getByLabelText('Switch product')).toHaveValue('example');
  });

  it('closes a dialog when Back or Forward opens another product', () => {
    address('#product/pump');
    render(<Studio />);
    open('History');
    expect(screen.getByRole('dialog')).toBeVisible();
    travel('#product/valve');
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('keeps unsaved buyer requirements open over the product that Forward opens', () => {
    render(<Studio />);
    open('Design requirements');
    travel('#product/pump');
    expect(screen.getByText('Requirement designer')).toBeVisible();
    expect(screen.getByLabelText('Switch product')).toHaveValue('pump');
  });

  it('starts the product chosen from the product switch without the earlier undo steps', () => {
    address('#product/pump');
    render(<Studio />);
    open('Identifiers');
    fireEvent.change(screen.getByLabelText('Draft label'), { target: { value: 'Pump 2' } });
    expect(screen.getByRole('button', { name: 'Undo' })).toBeEnabled();
    fireEvent.change(screen.getByLabelText('Switch product'), { target: { value: 'valve' } });
    expect(screen.getByRole('button', { name: 'Undo' })).toBeDisabled();
    expect(section('All fields')).toBe(true);
  });

  async function saveRequest(between: () => void) {
    let finish!: (value: string) => void;
    commit.mockReturnValue(new Promise((resolve) => (finish = resolve)));
    address('#product/pump');
    render(<Studio />);
    open(/Buyer request/);
    open('Save request');
    expect(commit).toHaveBeenCalledTimes(1);
    between();
    await act(async () => finish('saved'));
  }

  it('applies a buyer request to the product it was saved for', async () => {
    await saveRequest(() => undefined);
    expect(drafts[0].buyer).toMatchObject({ name: 'Fictional buyer' });
  });

  it('drops a buyer request when Back and Forward returned to the same product during its save', async () => {
    await saveRequest(() => {
      travel('');
      travel('#product/pump');
    });
    expect(updateDraft).not.toHaveBeenCalled();
    expect(drafts[0].buyer).toBeNull();
  });
});

describe('Studio corrections', () => {
  const idField = () => screen.getByLabelText('TechnicalData ID');
  const picker = () => document.getElementById('studio-MarkingFile')!;

  function start(products = [plated('pump'), plated('valve')]) {
    drafts = products;
    address('#product/pump');
    render(<Studio />);
  }

  it('moves focus to the identifier a delivery check names and shows the problem beside it', () => {
    start();
    open(/Product IDs/);
    expect(section('Identifiers')).toBe(true);
    expect(idField()).toHaveFocus();
    expect(idField().closest('.field')).toHaveTextContent('Remove spaces around this identifier.');
    expect(document.querySelectorAll('.field.invalid')).toHaveLength(1);
  });

  it('follows the marking file to the control that replaces it', () => {
    start();
    open(/Template fields/);
    expect(section('Files')).toBe(true);
    expect(picker()).toHaveFocus();
    expect(picker()).not.toHaveTextContent('Add marking');

    open('Remove group');
    fireEvent.click(within(screen.getByRole('dialog')).getByText('Remove markings'));
    expect(screen.getByRole('button', { name: 'Add marking' })).toHaveFocus();

    open('Add marking');
    expect(picker()).toHaveFocus();
    expect(picker()).not.toHaveTextContent('Add marking');
  });

  it('returns to the field when the same check is selected again', () => {
    start();
    open(/Template fields/);
    expect(picker()).toHaveFocus();
    screen.getByDisplayValue('CE').focus();
    open(/Template fields/);
    expect(picker()).toHaveFocus();
  });

  it('returns to a marking field after Remove group and Add marking', () => {
    // The marking has its file, so the first open template field is the regulation.
    start([plated('pump', undefined, true)]);
    const regulation = () => document.getElementById('studio-TypeOfConformityRegulation');
    open(/Template fields/);
    expect(regulation()).toHaveFocus();

    open('Remove group');
    fireEvent.click(within(screen.getByRole('dialog')).getByText('Remove markings'));
    expect(regulation()).toBeNull();

    open('Add marking');
    expect(regulation()).toHaveFocus();
  });

  it('leaves focus alone when markings are removed and added after a correction', () => {
    // The buyer asks for a logo, so a check names a field outside the marking group.
    start([{ ...plated('pump'), buyer: { ...request, require: ['logo'] } }]);
    const logo = () => document.getElementById('studio-CompanyLogo');
    open(/Fictional buyer/);
    expect(logo()).toHaveFocus();

    open('Remove group');
    fireEvent.click(within(screen.getByRole('dialog')).getByText('Remove markings'));
    expect(logo()).not.toHaveFocus();
    open('Add marking');
    expect(logo()).not.toHaveFocus();

    open(/Fictional buyer/);
    expect(logo()).toHaveFocus();
  });

  it('leaves focus on the next field the user edits after a correction', () => {
    start();
    open(/Template fields/);
    expect(picker()).toHaveFocus();
    const regulation = screen.getByDisplayValue('CE');
    regulation.focus();
    fireEvent.change(regulation, { target: { value: 'UKCA' } });
    expect(updateDraft).toHaveBeenCalledTimes(1);
    expect(screen.getByDisplayValue('UKCA')).toHaveFocus();
  });

  it.each([
    ['Back or Forward opens', () => travel('#product/valve')],
    [
      'the product switch opens',
      () =>
        fireEvent.change(screen.getByLabelText('Switch product'), { target: { value: 'valve' } }),
    ],
  ])('forgets a correction when %s another product', (_, leave) => {
    // The editor of the next product starts on the section that holds this field.
    const postalCode = () => document.getElementById('studio-PostalCode');
    start([plated('pump', ''), plated('valve', '')]);
    open(/Template fields/);
    expect(postalCode()).toHaveFocus();
    leave();
    expect(screen.getByLabelText('Switch product')).toHaveValue('valve');
    expect(postalCode()).toBeVisible();
    expect(postalCode()).not.toHaveFocus();
  });
});

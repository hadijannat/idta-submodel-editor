import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { makeExamples } from './catalogueExamples';
import { defaults } from './storage';
import Studio from './Studio';
import { useWorkspace } from './useWorkspace';
import type { Draft } from './types';
import { draft, quickStarts as catalogue } from '../../tests/studioFixtures';

vi.mock('./useWorkspace', () => ({ useWorkspace: vi.fn() }));
vi.mock('./catalogueExamples', () => ({ makeExamples: vi.fn() }));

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
let drafts: Draft[];
const updateDraft = vi.fn();
const addDrafts = vi.fn();
const removeDraft = vi.fn<(item: Draft) => Promise<string>>();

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
const open = (name: string) =>
  fireEvent.click(screen.getByRole('button', { name: new RegExp('^' + name) }));

beforeEach(() => {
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
  window.scrollTo = vi.fn();
  drafts = [product('pump'), product('valve')];
  updateDraft.mockReset();
  addDrafts.mockReset();
  removeDraft.mockReset();
  vi.mocked(useWorkspace).mockImplementation(
    (active) =>
      ({
        catalogue,
        setCatalogue: vi.fn(),
        startup: '',
        retry: vi.fn(),
        draft: drafts.find((item) => item.id === active),
        drafts,
        latest: (id: string) => drafts.find((item) => item.id === id),
        updateDraft,
        addDrafts,
        removeDraft,
        commit: vi.fn(),
        status: 'saved',
        failed: '',
        verifyCatalogue: vi.fn(),
        prefs: defaults,
        settings: vi.fn(),
      }) as unknown as ReturnType<typeof useWorkspace>
  );
  address('');
});
afterEach(cleanup);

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
  });
});

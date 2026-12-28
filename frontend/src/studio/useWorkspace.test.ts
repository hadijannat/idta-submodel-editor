import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { getCatalogue } from './api';
import { persistenceStatus } from './desktop';
import {
  assertCurrent,
  createWriteQueue,
  defaults,
  recover,
  RevisionConflict,
  UpgradeBlocked,
} from './storage';
import { useWorkspace } from './useWorkspace';
import { draft, quickStarts as catalogue } from '../../tests/studioFixtures';

vi.mock('./api', () => ({ getCatalogue: vi.fn() }));
vi.mock('./desktop', () => ({ persistenceStatus: vi.fn() }));
vi.mock('./storage', async (original) => {
  const storage = await original<typeof import('./storage')>();
  return {
    ...storage,
    recover: vi.fn(),
    assertCurrent: vi.fn(),
    createWriteQueue: vi.fn(storage.createWriteQueue),
  };
});

const product = draft('pump');
const write = vi.fn<() => Promise<void>>();
const report = vi.fn();
const leave = () => window.dispatchEvent(new Event('beforeunload', { cancelable: true }));

beforeEach(async () => {
  vi.stubGlobal('isSecureContext', true);
  const storage = await vi.importActual<typeof import('./storage')>('./storage');
  vi.mocked(createWriteQueue).mockImplementation(() => storage.createWriteQueue(write));
  write.mockResolvedValue(undefined);
  vi.mocked(getCatalogue).mockResolvedValue(catalogue);
  vi.mocked(recover).mockResolvedValue([[product], defaults]);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.resetAllMocks();
});

describe('workspace storage lifecycle', () => {
  it('refuses to open saved work that contains unfamiliar buyer pins', async () => {
    const stored = {
      ...product,
      buyer: {
        schemaVersion: 2 as const,
        name: 'Factory',
        version: '1',
        template: 'any' as const,
        target: product.target,
        format: product.format,
        languages: [],
        require: [],
        guides: [
          { guide: '02006' as const, version: '4.0', releaseHash: 'f'.repeat(64), rules: [] },
        ],
      },
    };
    vi.mocked(recover)
      .mockResolvedValueOnce([[stored], defaults])
      .mockResolvedValueOnce([[], { ...defaults, locale: 'de', buyers: [stored.buyer] }]);
    const { result } = renderHook(() => useWorkspace('pump', report));
    await waitFor(() => expect(result.current.startup).toContain('matching version'));
    expect(result.current.draft).toBeUndefined();
    act(() => result.current.retry());
    await waitFor(() => expect(result.current.startup).toContain('passende Version'));
    expect(result.current.catalogue).toBeUndefined();
    expect(write).not.toHaveBeenCalled();
    act(() => result.current.retry());
    await waitFor(() => expect(result.current.draft).toEqual(product));
  });
  it('ignores a late storage failure from a superseded startup and saves after retry', async () => {
    let reject!: (error: Error) => void;
    vi.mocked(getCatalogue).mockRejectedValueOnce(new Error('Different catalogue'));
    vi.mocked(recover).mockReturnValueOnce(
      new Promise((_, fail) => {
        reject = fail;
      })
    );
    const { result, unmount } = renderHook(() => useWorkspace('pump', report));
    await waitFor(() => expect(result.current.startup).toBe('Different catalogue'));
    expect(result.current.catalogue).toBeUndefined();
    act(() => result.current.retry());
    await waitFor(() => expect(result.current.draft).toEqual(product));
    expect(vi.mocked(getCatalogue).mock.calls[0][0]?.aborted).toBe(true);
    await act(async () => reject(new UpgradeBlocked()));
    expect(result.current.failed).toBe('');
    expect(result.current.startup).toBe('');
    expect(leave()).toBe(true);
    const edited = { ...product, rev: 2 };
    await act(async () => {
      result.current.updateDraft(edited);
      expect(result.current.latest(product.id)).toBe(edited);
      expect(leave()).toBe(false);
      await result.current.verifyCatalogue([edited]);
    });
    expect(write).toHaveBeenCalledTimes(1);
    expect(assertCurrent).toHaveBeenCalledWith([edited]);
    expect(leave()).toBe(true);
    expect(vi.mocked(persistenceStatus).mock.calls.flat()).toEqual(['saved', 'saving', 'saved']);
    unmount();
    expect(vi.mocked(getCatalogue).mock.calls[1][0]?.aborted).toBe(true);
  });

  it('offers retry for a blank startup error and protects work after an unknown write error', async () => {
    vi.mocked(getCatalogue).mockRejectedValueOnce(new Error('  '));
    const { result } = renderHook(() => useWorkspace('pump', report));
    await waitFor(() => expect(result.current.startup).toMatch(/open the workspace/i));
    act(() => result.current.retry());
    await waitFor(() => expect(result.current.draft).toBe(product));
    write.mockRejectedValueOnce(null);
    await act(async () => {
      expect(await result.current.removeDraft(product)).toBe('unavailable');
    });
    expect(result.current.failed).toMatch(/back up/i);
    expect(result.current.status).toBe('error');
    expect(result.current.draft).toBe(product);
    expect(leave()).toBe(false);
  });

  it('warns about a blocked upgrade and protects temporary data without writing it', async () => {
    vi.mocked(recover).mockRejectedValue(new UpgradeBlocked());
    const { result, unmount } = renderHook(() => useWorkspace('', report));
    await waitFor(() => expect(result.current.catalogue).toBe(catalogue));
    expect(result.current.failed).toContain('Close other Supplier Studio tabs');
    expect(result.current.status).toBe('error');
    expect(leave()).toBe(false);
    await expect(result.current.commit([product])).resolves.toBe('unavailable');
    expect(write).not.toHaveBeenCalled();
    await expect(result.current.verifyCatalogue([])).rejects.toThrow('Cannot verify');
    expect(assertCurrent).not.toHaveBeenCalled();
    unmount();
    expect(leave()).toBe(true);
  });

  it('publishes the import and mapping only after commit and retains drafts on failed delete', async () => {
    let finish!: () => void;
    write.mockReturnValueOnce(
      new Promise<void>((resolve) => {
        finish = resolve;
      })
    );
    const { result } = renderHook(() => useWorkspace('pump', report));
    await waitFor(() => expect(result.current.draft).toEqual(product));
    const replacement = { ...product, rev: 2 };
    const mapping = { name: 'ERP', columns: ['Label'], mapping: { label: 0 } };
    let pending!: ReturnType<typeof result.current.commit>;
    act(() => {
      pending = result.current.commit([replacement], { ...defaults, mappings: [mapping] });
    });
    expect(result.current.draft).toBe(product);
    expect(result.current.prefs.mappings).toEqual([]);
    expect(result.current.status).toBe('saving');
    await act(async () => {
      finish();
      await pending;
    });
    expect(result.current.draft).toBe(replacement);
    expect(result.current.prefs.mappings).toEqual([mapping]);
    write.mockRejectedValueOnce(new Error('Out of storage'));
    await act(async () => {
      expect(await result.current.removeDraft(replacement)).toBe('unavailable');
    });
    expect(result.current.failed).toBe('Out of storage');
    expect(result.current.draft).toBe(replacement);
    expect(leave()).toBe(false);
  });

  it('quarantines the stale product while allowing other products to save', async () => {
    const other = { ...product, id: 'motor' };
    vi.mocked(recover).mockResolvedValue([[product, other], defaults]);
    write.mockRejectedValueOnce(new RevisionConflict('Pump changed', product.id));
    const { result, rerender } = renderHook((id: string) => useWorkspace(id, report), {
      initialProps: product.id,
    });
    await waitFor(() => expect(result.current.draft).toBe(product));
    await act(async () => {
      expect(await result.current.commit([product])).toBe('conflict');
    });
    expect(result.current.failed).toBe('Pump changed');
    rerender(other.id);
    await act(async () => {
      expect(await result.current.commit([other])).toBe('saved');
    });
    expect(result.current.failed).toBe('');
    expect(result.current.status).toBe('saved');
    expect(persistenceStatus).toHaveBeenLastCalledWith('error');
    expect(leave()).toBe(false);
    await expect(result.current.verifyCatalogue([other, product])).rejects.toThrow('Cannot verify');
    rerender('');
    expect(result.current.failed).toBe('Pump changed');
  });
});

describe('restoring an imported spreadsheet', () => {
  const update = { ...product, rev: 2, label: 'New label' };
  const added = draft('new');
  const unrelated = draft('unrelated');
  async function setup() {
    vi.mocked(recover).mockResolvedValue([[product, unrelated], defaults]);
    const { result } = renderHook(() => useWorkspace('pump', report));
    await waitFor(() => expect(result.current.draft).toEqual(product));
    await act(async () => {
      expect(await result.current.importDrafts([update, added])).toBe('saved');
    });
    return result;
  }

  it('keeps new revisions visible until the rollback is durable', async () => {
    const result = await setup();
    const snapshot = result.current.lastImport!;
    expect(snapshot.before).toEqual([product]);
    let release!: () => void;
    write.mockImplementationOnce(
      () =>
        new Promise<void>((resolve) => {
          release = resolve;
        })
    );
    let completed!: ReturnType<typeof result.current.finishImport>;
    act(() => {
      completed = result.current.finishImport(snapshot, 'Undone');
    });
    await waitFor(() => expect(release).toBeDefined());
    expect(result.current.draft).toBe(update);
    expect(result.current.drafts).toContain(added);
    expect(result.current.lastImport).toBe(snapshot);
    await act(async () => {
      release();
      expect(await completed).toBe('saved');
    });
    expect(result.current.draft).toMatchObject({ label: product.label, rev: 3 });
    expect(result.current.drafts).toContain(unrelated);
    expect(result.current.drafts).not.toContain(added);
    expect(result.current.lastImport).toBeUndefined();
    expect(write).toHaveBeenLastCalledWith(
      expect.objectContaining({ remove: [added], sheet: { consume: snapshot.token } })
    );
  });

  it('retains the snapshot after unrelated edits and releases it after a member changes', async () => {
    const result = await setup();
    const snapshot = result.current.lastImport!;
    await act(async () => result.current.updateDraft({ ...unrelated, rev: 2 }));
    expect(result.current.lastImport).toBe(snapshot);
    await act(async () => result.current.updateDraft({ ...added, rev: 2 }));
    expect(result.current.lastImport).toBeUndefined();
    expect(await result.current.finishImport(snapshot, 'Undone')).toBe('conflict');
    expect(result.current.draft).toBe(update);
  });

  it('keeps every product when a queued rollback fails', async () => {
    const result = await setup();
    const snapshot = result.current.lastImport!;
    write.mockRejectedValueOnce(new Error('Out of storage'));
    await act(async () => {
      expect(await result.current.finishImport(snapshot, 'Undone')).toBe('unavailable');
    });
    expect(result.current.draft).toBe(update);
    expect(result.current.drafts).toContain(added);
    expect(result.current.lastImport).toBe(snapshot);
    expect(result.current.status).toBe('error');
  });

  it('discards the undo data without removing the imported drafts', async () => {
    const result = await setup();
    await act(async () => {
      expect(await result.current.finishImport(result.current.lastImport!)).toBe('saved');
    });
    expect(result.current.lastImport).toBeUndefined();
    expect(result.current.draft).toBe(update);
    expect(result.current.drafts).toContain(added);
  });
});

describe('restoring all products', () => {
  it('uses a single empty-catalogue transaction and publishes only when the write completes', async () => {
    vi.mocked(recover).mockResolvedValueOnce([[], defaults]);
    let finish!: () => void;
    write.mockImplementationOnce(
      () =>
        new Promise<void>((resolve) => {
          finish = resolve;
        })
    );
    const { result } = renderHook(() => useWorkspace('pump', report));
    await waitFor(() => expect(result.current.catalogue).toBeDefined());
    const products = [draft('first'), draft('second')];
    let outcome!: Promise<boolean>;
    await act(async () => {
      outcome = result.current.restoreProducts(products);
    });
    expect(write).toHaveBeenCalledWith(
      expect.objectContaining({ save: products, requireEmpty: true })
    );
    expect(result.current.drafts).toEqual([]);
    await act(async () => {
      finish();
      expect(await outcome).toBe(true);
    });
    expect(result.current.drafts).toEqual(products);
    await expect(result.current.restoreProducts(products)).resolves.toBe(false);
    expect(write).toHaveBeenCalledTimes(1);
  });

  it('leaves no partially visible rows on quota failure', async () => {
    vi.mocked(recover).mockResolvedValueOnce([[], defaults]);
    write.mockRejectedValueOnce(new Error('quota'));
    const { result } = renderHook(() => useWorkspace('pump', report));
    await waitFor(() => expect(result.current.catalogue).toBeDefined());
    await act(async () => {
      expect(await result.current.restoreProducts([draft('nameplate')])).toBe(false);
    });
    expect(result.current.drafts).toEqual([]);
    expect(result.current.status).toBe('error');
  });
});

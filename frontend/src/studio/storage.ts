import type { Draft, FilePart, Preferences } from './types';

import {
  affectsImport,
  planUndo,
  type ImportChange,
  type ImportHead,
  type ImportSnapshot,
} from './importUndo';
import { firstLocale, storageName } from './webSession';

const drafts = 'drafts';
const settings = 'preferences';
const attachments = 'attachments';
const byProduct = 'attachment-links';
const importHead = 'last-import';
const importOriginals = 'pre-import-drafts';
// Product IDs are UUIDs. One reserved link owns the previous attachment versions.
const importLinks = '@pre-import-files';
type SavedDraft = Omit<Draft, 'files'> & {
  files: (Omit<FilePart, 'data'> & { data?: string })[];
};
let session: Promise<IDBDatabase> | undefined;
export const defaults: Preferences = { buyers: [], mappings: [], locale: 'en' };

export class UpgradeBlocked extends Error {
  constructor() {
    super('Close other Supplier Studio tabs and reload.');
  }
}

function open() {
  if (!session)
    session = new Promise<IDBDatabase>((resolve, reject) => {
      // A client that only understands v1 must never reopen or edit a v2
      // request as if it contained only the shared package terms.
      const req = indexedDB.open(storageName(), 4);
      req.onupgradeneeded = (event) => {
        if (event.oldVersion === 0) {
          req.result.createObjectStore(drafts, { keyPath: 'id' });
          req.result.createObjectStore(settings);
        }
        // Check a catalogue without reading each product's attachments into memory.
        if (event.oldVersion < 2)
          req.transaction!.objectStore(drafts).createIndex('revision', ['id', 'rev']);
        if (event.oldVersion < 3) req.result.createObjectStore(attachments, { keyPath: 'sha256' });
      };
      let blocked = false;
      req.onblocked = () => {
        blocked = true;
        reject(new UpgradeBlocked());
      };
      req.onerror = () => reject(req.error);
      req.onsuccess = () => {
        // The rejected startup cannot use a connection which arrived after onblocked.
        if (blocked) {
          req.result.close();
          return;
        }
        req.result.onversionchange = () => {
          req.result.close();
          session = undefined;
        };
        resolve(req.result);
      };
    });
  return session;
}

function read<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    request.onerror = () => reject(request.error);
    request.onsuccess = () => resolve(request.result);
  });
}

// IndexedDB returns records by their random primary key. Keep one spreadsheet
// transaction together and in source order when its products share a timestamp.
export function compareSavedDrafts(a: Draft, b: Draft) {
  if (a.updated !== b.updated) return b.updated - a.updated;
  const left = a.sourceRow?.sha256 ?? '';
  const right = b.sourceRow?.sha256 ?? '';
  if (left !== right) return left < right ? -1 : 1;
  return (a.sourceRow?.row ?? 0) - (b.sourceRow?.row ?? 0);
}

export async function recover(): Promise<[Draft[], Preferences, ImportSnapshot?]> {
  const db = await open();
  const tx = db.transaction([drafts, settings, attachments], 'readonly');
  const [list, parts, prefs, head, originals] = await Promise.all([
    read<SavedDraft[]>(tx.objectStore(drafts).getAll()),
    read<Pick<FilePart, 'sha256' | 'data'>[]>(tx.objectStore(attachments).getAll()),
    read<Preferences>(tx.objectStore(settings).get('current')),
    read<ImportHead | undefined>(tx.objectStore(settings).get(importHead)),
    read<SavedDraft[] | undefined>(tx.objectStore(settings).get(importOriginals)),
  ]);
  const bytes = new Map(parts.map((part) => [part.sha256, part.data]));
  const unpack = (draft: SavedDraft): Draft => ({
    ...draft,
    files: draft.files.map((file) => {
      // v1 and v2 keep bytes inline until the draft is next saved.
      const data = file.data ?? bytes.get(file.sha256);
      if (data === undefined) throw new Error('Missing a saved attachment. Restore a backup.');
      return { ...file, data };
    }),
  });
  const products = list.map(unpack).sort(compareSavedDrafts);
  const preferences = prefs ?? { ...defaults, locale: firstLocale() };
  if (
    head &&
    originals &&
    originals.every((item) => item.files.every((part) => bytes.has(part.sha256)))
  ) {
    const snapshot = { ...head, before: originals.map(unpack) };
    // A previous client may already have changed one of the imported revisions.
    if (planUndo(snapshot, products)) return [products, preferences, snapshot];
  }
  return [products, preferences];
}

// A second tab may have reserved this revision while the designer was open.
// Fetch only the settings object. Products and their attachments can be large.
export async function savedBuyers() {
  const db = await open();
  const tx = db.transaction(settings, 'readonly');
  const current = await read<Preferences | undefined>(tx.objectStore(settings).get('current'));
  return current?.buyers ?? [];
}

export async function assertCurrent(products: Draft[]) {
  const db = await open();
  const unique = new Set(products.map((d) => d.id));
  const tx = db.transaction(drafts, 'readonly');
  const storage = tx.objectStore(drafts);
  const [count, matches] = await Promise.all([
    read(storage.count()),
    Promise.all(products.map((d) => read(storage.index('revision').getKey([d.id, d.rev])))),
  ]);
  if (
    count !== products.length ||
    unique.size !== count ||
    matches.some((id, i) => id !== products[i].id)
  )
    throw new Error(
      'The catalogue changed in another tab. Reload Supplier Studio and run the checks again.'
    );
}

export class RevisionConflict extends Error {
  constructor(
    message = 'Another tab changed this product. Download your work before reloading.',
    readonly productId?: string
  ) {
    super(message);
  }
}

export class PreferenceConflict extends RevisionConflict {}

type Write = {
  save: Draft[];
  remove?: Draft[];
  prefs?: Preferences;
  previous?: Preferences;
  expectedRev?: number;
  requireEmpty?: boolean;
  sheet?: ImportChange;
};

export function mergePreferences(
  stored: Preferences,
  before: Preferences,
  next: Preferences
): Preferences {
  // Buyers and mappings are append-only. A language change must not overwrite
  // entries added by a different tab after this tab opened.
  function append<T>(saved: T[], old: T[], incoming: T[], key: (entry: T) => string) {
    const merged = new Map(saved.map((entry) => [key(entry), entry]));
    for (const entry of incoming.slice(old.length)) {
      const match = merged.get(key(entry));
      if (match && JSON.stringify(match) !== JSON.stringify(entry))
        throw new PreferenceConflict(
          'Another tab saved different settings under this name. Choose a different name or reload.'
        );
      merged.set(key(entry), entry);
    }
    return Array.from(merged.values());
  }
  return {
    locale: before.locale === next.locale ? stored.locale : next.locale,
    mappings: append(stored.mappings, before.mappings, next.mappings, (m) => m.name),
    buyers: append(stored.buyers, before.buyers, next.buyers, (b) =>
      JSON.stringify([b.name, b.version])
    ),
  };
}

// Collapse adjacent edits while an earlier transaction is running. Keep the
// revision preceding the first edit so a write from another tab still conflicts.
export function createWriteQueue(write = persist) {
  let tail = Promise.resolve();
  let pending: Write | undefined;
  let previousResult = tail;
  const conflicts = new Set<string>();
  return {
    settled: () => tail,
    hasConflict: (id?: string) => (id ? conflicts.has(id) : conflicts.size > 0),
    enqueue(change: Write) {
      const single = change.save.length === 1 && !change.remove && !change.prefs && !change.sheet && !change.requireEmpty;
      if (
        single &&
        pending &&
        pending.save[0].id === change.save[0].id &&
        pending.save[0].rev + 1 === change.save[0].rev
      ) {
        pending.save = change.save;
        return previousResult;
      }
      pending = single ? { ...change, expectedRev: change.save[0].rev - 1 } : undefined;
      const next = pending ?? change;
      const affected = [...change.save, ...(change.remove ?? [])].map((item) => item.id);
      previousResult = tail.then(() => {
        if (pending === next) pending = undefined;
        const stale = affected.find((id) => conflicts.has(id));
        if (stale) throw new RevisionConflict(undefined, stale);
        return write(next);
      });
      // Keep later edits to a conflicted draft quarantined even if its local
      // revision eventually equals the revision that the other tab committed.
      tail = previousResult.catch((error) => {
        if (!(error instanceof RevisionConflict)) throw error;
        // A rejected mapping rolls back the transaction without making any draft stale.
        if (error instanceof PreferenceConflict) return;
        for (const id of error.productId ? [error.productId] : affected) conflicts.add(id);
      });
      // A storage failure stops the queue. Each caller handles its own result.
      void tail.catch(() => {});
      return previousResult;
    },
  };
}

// Store a shared file once, including across imports. Update references and
// collect unused files in the same transaction as the revision checks.
function syncAttachments(tx: IDBTransaction, save: Draft[], remove: Draft[], originals?: Draft[]) {
  const preferences = tx.objectStore(settings);
  const store = tx.objectStore(attachments);
  const request = preferences.get(byProduct);
  request.onsuccess = () => {
    const links: Map<string, string[]> = request.result ?? new Map();
    const before = new Set(Array.from(links.values()).flat());
    let changed = false;
    for (const draft of remove) {
      if (links.delete(draft.id)) changed = true;
    }
    const added = new Set<string>();
    const owners: Pick<Draft, 'id' | 'files'>[] = [...save];
    if (originals) owners.push({ id: importLinks, files: originals.flatMap((d) => d.files) });
    for (const draft of owners) {
      const current = links.get(draft.id) ?? [];
      const next = Array.from(new Set(draft.files.map((part) => part.sha256)));
      if (current.length === next.length && next.every((id, i) => current[i] === id)) continue;
      changed = true;
      if (next.length) links.set(draft.id, next);
      else links.delete(draft.id);
      for (const { sha256, data } of draft.files) {
        if (before.has(sha256) || added.has(sha256)) continue;
        store.add({ sha256, data });
        added.add(sha256);
      }
    }
    if (!changed) return;
    const after = new Set(Array.from(links.values()).flat());
    for (const id of before) if (!after.has(id)) store.delete(id);
    preferences.put(links, byProduct);
  };
}

function compact(draft: Draft): SavedDraft {
  return {
    ...draft,
    files: draft.files.map(({ path, media, role, size, sha256 }) => ({
      path,
      media,
      role,
      size,
      sha256,
    })),
  };
}

// A second import supersedes the first, even when it touches unrelated products.
// Undo must consume its own token in the same transaction as the revision checks.
function updateImport(
  tx: IDBTransaction,
  save: Draft[],
  remove: Draft[],
  sheet: ImportChange | undefined,
  expired: () => void
) {
  const store = tx.objectStore(settings);
  const request = store.get(importHead);
  request.onsuccess = () => {
    const previous: ImportHead | undefined = request.result;
    if (sheet && 'consume' in sheet && previous?.token !== sheet.consume) {
      expired();
      return;
    }
    let originals: Draft[] | undefined;
    if (sheet && 'record' in sheet) {
      const { before, ...head } = sheet.record;
      store.put(head, importHead);
      store.put(before.map(compact), importOriginals);
      originals = before;
    } else if (sheet || (previous && affectsImport(previous, [...save, ...remove]))) {
      store.delete(importHead);
      store.delete(importOriginals);
      originals = [];
    }
    syncAttachments(tx, save, remove, originals);
  };
}

async function persist({ save, remove = [], prefs, previous, expectedRev, sheet, requireEmpty }: Write) {
  const db = await open();
  return new Promise<void>((resolve, reject) => {
    const tx = db.transaction([drafts, settings, attachments], 'readwrite');
    const storage = tx.objectStore(drafts);
    let conflict: RevisionConflict | undefined;
    tx.oncomplete = () => resolve();
    tx.onabort = () =>
      reject(
        conflict ??
          new Error(
            'Could not save on this device. Check browser storage and download your work before leaving.'
          )
      );
    if (requireEmpty) {
      // The count and every inserted product/file share one transaction.
      // No other tab can add a product between the check and the last write.
      const count = storage.count();
      count.onsuccess = () => {
        if (count.result !== 0) {
          conflict = new PreferenceConflict('Another tab added products. Reload before restoring.');
          tx.abort();
        }
      };
    }
    if (prefs) {
      const preferences = tx.objectStore(settings);
      const req = preferences.get('current');
      req.onsuccess = () => {
        if (conflict) return;
        try {
          preferences.put(
            mergePreferences(req.result ?? defaults, previous ?? defaults, prefs),
            'current'
          );
        } catch (error) {
          if (error instanceof RevisionConflict) conflict = error;
          tx.abort();
        }
      };
    }
    function edit(d: Draft, drop: boolean) {
      const expected = drop ? d.rev : (expectedRev ?? d.rev - 1);
      const req =
        expected === 0 ? storage.getKey(d.id) : storage.index('revision').getKey([d.id, expected]);
      req.onsuccess = () => {
        if (conflict) return;
        if (expected === 0 ? req.result !== undefined : req.result !== d.id) {
          conflict = new RevisionConflict(undefined, d.id);
          tx.abort();
          return;
        }
        if (drop) storage.delete(d.id);
        else storage.put(compact(d));
      };
    }
    if (sheet || save.length || remove.length) {
      updateImport(tx, save, remove, sheet, () => {
        conflict = new PreferenceConflict(
          'The last spreadsheet import changed. Reload the workspace.'
        );
        tx.abort();
      });
    }
    save.forEach((d) => edit(d, false));
    remove.forEach((d) => edit(d, true));
  });
}

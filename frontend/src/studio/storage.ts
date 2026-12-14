import type { Draft, Preferences } from './types';

const name = 'idta-supplier-studio';
const drafts = 'drafts';
const settings = 'preferences';
let session: Promise<IDBDatabase> | undefined;
export const defaults: Preferences = { buyers: [], mappings: [], locale: 'en' };

function open() {
  if (!session)
    session = new Promise<IDBDatabase>((resolve, reject) => {
      const req = indexedDB.open(name, 2);
      req.onupgradeneeded = (event) => {
        if (event.oldVersion === 0) {
          req.result.createObjectStore(drafts, { keyPath: 'id' });
          req.result.createObjectStore(settings);
        }
        // Check a catalogue without reading each product's attachments into memory.
        req.transaction!.objectStore(drafts).createIndex('revision', ['id', 'rev']);
      };
      req.onblocked = () => reject(new Error('Close other Supplier Studio tabs and reload.'));
      req.onerror = () => reject(req.error);
      req.onsuccess = () => {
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

export async function recover(): Promise<[Draft[], Preferences]> {
  const db = await open();
  const tx = db.transaction([drafts, settings], 'readonly');
  const [list, prefs] = await Promise.all([
    read<Draft[]>(tx.objectStore(drafts).getAll()),
    read<Preferences>(tx.objectStore(settings).get('current')),
  ]);
  return [list.sort((a, b) => b.updated - a.updated), prefs ?? defaults];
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
  constructor(message = 'Another tab changed this product. Download your work before reloading.') {
    super(message);
  }
}

type Write = {
  save: Draft[];
  remove?: Draft[];
  prefs?: Preferences;
  previous?: Preferences;
  expectedRev?: number;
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
        throw new RevisionConflict(
          'Another tab saved different settings under this name. Reload before trying again.'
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
      const single = change.save.length === 1 && !change.remove && !change.prefs;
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
        if (affected.some((id) => conflicts.has(id))) throw new RevisionConflict();
        return write(next);
      });
      // Keep later edits to a conflicted draft quarantined even if its local
      // revision eventually equals the revision that the other tab committed.
      tail = previousResult.catch((error) => {
        if (!(error instanceof RevisionConflict)) throw error;
        for (const id of affected) conflicts.add(id);
      });
      // A storage failure stops the queue. Each caller handles its own result.
      void tail.catch(() => {});
      return previousResult;
    },
  };
}

async function persist({ save, remove = [], prefs, previous, expectedRev }: Write) {
  const db = await open();
  return new Promise<void>((resolve, reject) => {
    const tx = db.transaction([drafts, settings], 'readwrite');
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
          conflict = new RevisionConflict();
          tx.abort();
          return;
        }
        if (drop) storage.delete(d.id);
        else storage.put(d);
      };
    }
    save.forEach((d) => edit(d, false));
    remove.forEach((d) => edit(d, true));
  });
}

import type { Draft, Preferences } from './types';

const name = 'idta-supplier-studio';
const drafts = 'drafts';
const settings = 'preferences';
let session: Promise<IDBDatabase> | undefined;
export const defaults: Preferences = { buyers: [], mappings: [], locale: 'en' };

function open() {
  if (!session)
    session = new Promise<IDBDatabase>((resolve, reject) => {
      const req = indexedDB.open(name, 1);
      req.onupgradeneeded = () => {
        req.result.createObjectStore(drafts, { keyPath: 'id' });
        req.result.createObjectStore(settings);
      };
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

type Write = { save: Draft[]; remove?: Draft[]; prefs?: Preferences };
export async function persist({ save, remove = [], prefs }: Write) {
  const db = await open();
  return new Promise<void>((resolve, reject) => {
    const tx = db.transaction([drafts, settings], 'readwrite');
    const storage = tx.objectStore(drafts);
    let stale = false;
    tx.oncomplete = () => resolve();
    tx.onabort = () =>
      reject(
        new Error(
          stale
            ? 'Another tab changed this product. Download your work before reloading.'
            : 'Could not save on this device. Check browser storage and download your work before leaving.'
        )
      );
    if (prefs) tx.objectStore(settings).put(prefs, 'current');
    function edit(d: Draft, drop: boolean) {
      const req = storage.get(d.id);
      req.onsuccess = () => {
        if (stale) return;
        const expected = drop ? d.rev : d.rev - 1;
        if ((req.result?.rev ?? 0) !== expected) {
          stale = true;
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

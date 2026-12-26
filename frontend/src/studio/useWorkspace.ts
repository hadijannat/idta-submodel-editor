import { useCallback, useEffect, useRef, useState } from 'react';
import {
  affectsImport,
  planUndo,
  recordImport,
  restoreImports,
  type ImportChange,
  type ImportSnapshot,
} from './importUndo';
import { getCatalogue } from './api';
import { persistenceStatus } from './desktop';
import { assertSupported, BuyerProblem } from './buyerRequest';
import {
  assertCurrent,
  compareSavedDrafts,
  createWriteQueue,
  defaults,
  mergePreferences,
  recover,
  RevisionConflict,
  PreferenceConflict,
  UpgradeBlocked,
} from './storage';
import type { Catalogue, Draft, Preferences } from './types';

type SaveState = 'saved' | 'saving' | 'error';

function failureMessage(error: unknown, fallback: string) {
  return error instanceof Error && error.message?.trim() ? error.message : fallback;
}

// A failed storage read still permits a temporary workspace. Return the failure
// as data so a superseded request cannot disable writes for the active attempt.
async function restoreWorkspace() {
  try {
    const [drafts, prefs, imported] = await recover();
    return { drafts, prefs, imported, warning: '' };
  } catch (error) {
    const warning =
      error instanceof UpgradeBlocked
        ? error.message + ' This workspace is temporary. Back up any changes before leaving.'
        : 'Browser storage is unavailable. Work is temporary. Download before leaving.';
    return { drafts: [], prefs: defaults, imported: undefined, warning };
  }
}

export function useWorkspace(active: string, setError: (message: string) => void) {
  const [catalogue, setCatalogue] = useState<Catalogue>();
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [lastImport, setLastImport] = useState<ImportSnapshot>();
  const [prefs, setPrefs] = useState<Preferences>(defaults);
  const [startup, setStartup] = useState('');
  const [attempt, setAttempt] = useState(0);
  const [writeStatus, setStatus] = useState<SaveState>('saved');
  const [failure, setFailed] = useState('');
  const [conflicts, setConflicts] = useState<Record<string, string>>({});
  const [writes] = useState(() => createWriteQueue());
  const queued = useRef(0);
  const storageFailed = useRef(false);
  const current = useRef(drafts);
  const draft = drafts.find((d) => d.id === active);
  const failed = failure || (draft ? conflicts[draft.id] : Object.values(conflicts)[0]) || '';
  const status = failed ? 'error' : writeStatus;

  // Make new revisions visible immediately, even to callbacks from an earlier render.
  const replaceDrafts = useCallback((products: Draft[]) => {
    current.current = products;
    setDrafts(products);
  }, []);

  useEffect(() => {
    if (!window.isSecureContext || !globalThis.crypto?.randomUUID || !globalThis.crypto?.subtle) {
      setStartup(
        'Open Supplier Studio over HTTPS or on localhost to create product IDs and verify downloads.'
      );
      return;
    }
    const controller = new AbortController();
    const { signal } = controller;
    void Promise.all([getCatalogue(signal), restoreWorkspace()])
      .then(([templates, restored]) => {
        if (signal.aborted) return;
        // Unknown pins in saved work must block editing. A v2 request
        // always includes its guide and field requirements.
        try {
          for (const draft of restored.drafts) assertSupported(draft.buyer);
          for (const buyer of restored.prefs.buyers) assertSupported(buyer);
        } catch (problem) {
          if (problem instanceof BuyerProblem && restored.prefs.locale === 'de') {
            setStartup(problem.german);
            return;
          }
          throw problem;
        }
        const state = restored.warning ? 'error' : 'saved';
        storageFailed.current = !!restored.warning;
        setFailed(restored.warning);
        setStatus(state);
        persistenceStatus(state);
        setCatalogue(templates);
        replaceDrafts(restored.drafts);
        setPrefs(restored.prefs);
        setLastImport(restored.imported);
      })
      .catch((error: unknown) => {
        if (!signal.aborted) {
          setStartup(
            failureMessage(error, 'Could not open the workspace. Check the connection and retry.')
          );
        }
      });
    return () => controller.abort();
  }, [attempt, replaceDrafts]);

  function retry() {
    setStartup('');
    setAttempt((previous) => previous + 1);
  }
  useEffect(() => {
    const guard = (e: BeforeUnloadEvent) => {
      if (queued.current > 0 || storageFailed.current || writes.hasConflict()) {
        e.preventDefault();
        e.returnValue = true;
      }
    };
    window.addEventListener('beforeunload', guard);
    return () => window.removeEventListener('beforeunload', guard);
  }, [writes]);
  const save = useCallback(
    async (
      products: Draft[],
      remove?: Draft[],
      preferences?: Preferences,
      sheet?: ImportChange,
      requireEmpty?: boolean
    ): Promise<'saved' | 'conflict' | 'settings' | 'unavailable'> => {
      if (storageFailed.current) return 'unavailable';
      if (!queued.current) persistenceStatus('saving');
      setStatus('saving');
      queued.current++;
      try {
        await writes.enqueue({
          save: products,
          remove,
          prefs: preferences,
          previous: prefs,
          sheet,
          ...(requireEmpty ? { requireEmpty } : {}),
        });
        setLastImport((prior) => {
          if (sheet) return 'record' in sheet ? sheet.record : undefined;
          return prior && affectsImport(prior, [...products, ...(remove ?? [])])
            ? undefined
            : prior;
        });
        return 'saved';
      } catch (e) {
        if (e instanceof PreferenceConflict) return 'settings';
        if (e instanceof RevisionConflict) {
          const affected = [...products, ...(remove ?? [])].filter(
            (d) => !e.productId || d.id === e.productId
          );
          setConflicts((old) => ({
            ...old,
            ...Object.fromEntries(affected.map((d) => [d.id, e.message])),
          }));
          if (!affected.length) setError(e.message);
          return 'conflict';
        }
        storageFailed.current = true;
        persistenceStatus('error');
        setStatus('error');
        setFailed(
          failureMessage(e, 'Could not save on this device. Back up your work before leaving.')
        );
        return 'unavailable';
      } finally {
        queued.current--;
        if (!queued.current && !storageFailed.current) {
          persistenceStatus(writes.hasConflict() ? 'error' : 'saved');
          setStatus('saved');
        }
      }
    },
    [writes, prefs, setError]
  );
  const verifyCatalogue = useCallback(
    async (products: Draft[]) => {
      await writes.settled();
      if (storageFailed.current || writes.hasConflict())
        throw new Error('Cannot verify the local catalogue. Back up your work before reloading.');
      await assertCurrent(products);
    },
    [writes]
  );
  function settings(next: Preferences) {
    setPrefs(next);
    void save([], undefined, next);
  }

  function updateDraft(next: Draft) {
    replaceDrafts(current.current.map((d) => (d.id === next.id ? next : d)));
    void save([next]);
  }
  function publish(saved: Draft[]) {
    const ids = new Set(saved.map((item) => item.id));
    replaceDrafts([...saved, ...current.current.filter((item) => !ids.has(item.id))]);
  }
  function addDrafts(products: Draft[]) {
    publish(products);
    void save(products);
  }

  // Imports, saved buyer profiles and deletions become visible only after a
  // successful transaction. A rejected mapping leaves the preview retryable.
  async function commit(products: Draft[], preferences?: Preferences, sheet?: ImportChange) {
    const result = await save(products, undefined, preferences, sheet);
    if (result === 'saved') {
      if (products.length) publish(products);
      if (preferences) setPrefs((latest) => mergePreferences(latest, prefs, preferences));
    }
    return result;
  }

  async function restoreProducts(products: Draft[]) {
    if (!products.length || current.current.length || queued.current || writes.hasConflict())
      return false;
    const result = await save(products, undefined, undefined, undefined, true);
    if (result !== 'saved') return false;
    publish(products);
    return true;
  }

  async function importDrafts(products: Draft[], preferences?: Preferences) {
    const record = recordImport(products, current.current);
    if (!record) return 'conflict' as const;
    return commit(products, preferences, { record });
  }

  async function finishImport(snapshot: ImportSnapshot, action?: string) {
    if (snapshot.token !== lastImport?.token || queued.current || writes.hasConflict())
      return 'conflict' as const;
    const plan = planUndo(snapshot, current.current);
    if (!plan) return 'conflict' as const;
    const sheet = { consume: snapshot.token };
    // Omitting the action releases the recovery data and keeps the imported rows.
    if (!action) return save([], undefined, undefined, sheet);
    const restored = restoreImports(plan, action, Date.now());
    const result = await save(restored, plan.remove, undefined, sheet);
    if (result === 'saved') {
      const ids = new Set(snapshot.rows.map((row) => row.id));
      replaceDrafts(
        [...restored, ...current.current.filter((item) => !ids.has(item.id))].sort(
          compareSavedDrafts
        )
      );
    }
    return result;
  }

  async function removeDraft(item: Draft) {
    const result = await save([], [item]);
    if (result === 'saved') replaceDrafts(current.current.filter((d) => d.id !== item.id));
    return result;
  }
  function latest(id: string) {
    return current.current.find((d) => d.id === id);
  }

  return {
    catalogue,
    setCatalogue,
    startup,
    retry,
    draft,
    drafts,
    latest,
    updateDraft,
    addDrafts,
    removeDraft,
    commit,
    importDrafts,
    restoreProducts,
    lastImport,
    finishImport,
    status,
    failed,
    verifyCatalogue,
    prefs,
    settings,
  };
}

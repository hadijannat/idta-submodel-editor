import { useEffect, useMemo, useState, type Dispatch, type SetStateAction } from 'react';
import { getPlan } from './api';
import type { Catalogue, Draft, Guide, PublishedGuide } from './types';
import { codeOf } from './model';

// A late response can never provide the fields for a different selection.
// Failed downloads are retryable and never cached in the product or in IndexedDB.
export function useGuide(entry?: Guide, search = '') {
  const [result, setResult] = useState<{
    requested: PublishedGuide;
    ready?: PublishedGuide;
    error?: string;
  }>();
  const pending = entry && 'key' in entry && !entry.plan ? entry : undefined;
  const current = result?.requested === pending ? result : undefined;
  useEffect(() => {
    if (!pending || current) return;
    const controller = new AbortController();
    const timer = setTimeout(
      () => {
        void getPlan(pending, controller.signal)
          .then((plan) => {
            if (!controller.signal.aborted)
              setResult({ requested: pending, ready: { ...pending, plan } });
          })
          .catch((e: unknown) => {
            if (!controller.signal.aborted)
              setResult({ requested: pending, error: (e as Error).message });
          });
      },
      search ? 250 : 0
    );
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [pending, current, search]);
  return {
    ready: pending ? current?.ready : entry,
    error: current?.error,
    retry: () => setResult(undefined),
  };
}

// Opening a multi-part product must validate every required guide before
// enabling edits. Limit downloads to four at once and publish them atomically.
export function useProductGuides(
  draft: Draft | undefined,
  catalogue: Catalogue | undefined,
  setCatalogue: Dispatch<SetStateAction<Catalogue | undefined>>
) {
  const submodels = draft?.environment.submodels;
  const pending = useMemo(() => {
    const guides = new Set<PublishedGuide>();
    if (catalogue) {
      for (const sm of submodels ?? []) {
        const key = codeOf(catalogue, sm);
        const entry = key && catalogue[key];
        if (entry && 'key' in entry && !entry.plan) guides.add(entry);
      }
    }
    return [...guides];
  }, [submodels, catalogue]);
  const [failure, setFailure] = useState<{ requested: PublishedGuide[]; message: string }>();
  const error = failure?.requested === pending ? failure.message : undefined;
  useEffect(() => {
    if (!pending.length || error) return;
    const controller = new AbortController();
    const waiting = pending.values();
    const fetched: Record<string, PublishedGuide> = {};
    async function worker() {
      for (const entry of waiting) {
        if (controller.signal.aborted) return;
        const plan = await getPlan(entry, controller.signal);
        fetched[entry.key] = { ...entry, plan };
      }
    }
    void Promise.all(Array.from({ length: Math.min(4, pending.length) }, worker))
      .then(() => {
        if (!controller.signal.aborted)
          setCatalogue((old) => (old === catalogue && old ? { ...old, ...fetched } : old));
      })
      .catch((e: unknown) => {
        if (controller.signal.aborted) return;
        controller.abort();
        setFailure({ requested: pending, message: (e as Error).message });
      });
    return () => controller.abort();
  }, [catalogue, pending, error, setCatalogue]);
  return { needed: pending.length !== 0, error, retry: () => setFailure(undefined) };
}

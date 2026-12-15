import { useEffect, useState } from 'react';
import { getPlan } from './api';
import type { Guide, PublishedGuide } from './types';

// A late response can never provide the fields for a different selection.
// Failed downloads are retryable and never cached in the product or in IndexedDB.
export function useGuide(entry?: Guide, settleMs = 0) {
  const [attempt, retry] = useState(0);
  const [result, setResult] = useState<{
    requested: PublishedGuide;
    ready?: PublishedGuide;
    error?: string;
  }>();
  const pending = entry && 'key' in entry && !entry.plan ? entry : undefined;
  useEffect(() => {
    if (!pending) return;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      void getPlan(pending, controller.signal)
        .then((plan) => {
          if (!controller.signal.aborted)
            setResult({ requested: pending, ready: { ...pending, plan } });
        })
        .catch((e: unknown) => {
          if (!controller.signal.aborted)
            setResult({ requested: pending, error: (e as Error).message });
        });
    }, settleMs);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [pending, attempt, settleMs]);
  const current = result?.requested === pending ? result : undefined;
  return {
    ready: pending ? current?.ready : entry,
    error: current?.error,
    retry: () => {
      setResult(undefined);
      retry((n) => n + 1);
    },
  };
}

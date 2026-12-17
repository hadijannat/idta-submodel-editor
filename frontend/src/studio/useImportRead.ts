import { useEffect, useRef, useState } from 'react';

// Only file reads are replaceable. Saving the reviewed rows is a separate,
// non-cancellable transaction owned by the import dialog.
export function useImportRead() {
  const active = useRef<AbortController | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(
    () => () => {
      active.current?.abort();
      active.current = null;
    },
    []
  );

  function cancel() {
    active.current?.abort();
    active.current = null;
    setBusy(false);
  }

  async function read(action: (signal: AbortSignal) => Promise<void>, onError?: () => void) {
    active.current?.abort();
    const controller = new AbortController();
    active.current = controller;
    setError('');
    setBusy(true);
    try {
      await action(controller.signal);
    } catch (e) {
      if (!controller.signal.aborted) {
        // A failed example can still have other file requests in flight.
        controller.abort();
        onError?.();
        setError((e as Error).message);
      }
    } finally {
      if (active.current === controller) {
        active.current = null;
        setBusy(false);
      }
    }
  }
  return { busy, error, setError, read, cancel };
}

// SPDX-License-Identifier: MPL-2.0
/**
 * The sign-in for licensed dictionaries, shared by both editors.
 *
 * The token lives in the memory of this page only and is dropped once it ends.
 */
import { useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { signIn, type Login } from '../shared/signIn';
import { useText } from '../shared/locale';
import { findLogin } from './api';
import { current, ended, keep, subscribe } from './held';

export { keep };

export interface Access {
  /** Undefined while asking, null if no licensed dictionary is set up or `failed`. */
  login: Login | null | undefined;
  /** Nobody can tell where to sign in, because the server did not answer. */
  failed: boolean;
  token: string | null;
  /** The last sign-in ended without the person asking for it. */
  ended: boolean;
  busy: boolean;
  error: string;
  /** Call this directly from a click. */
  enter: () => void;
  leave: () => void;
  /** The browser does not tell when the sign-in window was closed. */
  cancel: () => void;
}

export function useAccess(): Access {
  const t = useText();
  const session = useSyncExternalStore(subscribe, current);
  const over = useSyncExternalStore(subscribe, ended);
  const [login, setLogin] = useState<Login | null>();
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const running = useRef<AbortController | null>(null);

  useEffect(() => {
    const stop = new AbortController();
    findLogin(stop.signal)
      .catch(() => {
        if (!stop.signal.aborted) setFailed(true);
        return null;
      })
      .then((found) => {
        if (!stop.signal.aborted) setLogin(found);
      });
    return () => {
      stop.abort();
      running.current?.abort();
    };
  }, []);

  return {
    login,
    failed,
    token: session?.token ?? null,
    ended: over,
    busy,
    error,
    enter: () => {
      if (!login || busy) return;
      const stop = (running.current = new AbortController());
      setBusy(true);
      setError('');
      signIn(login, t, stop.signal)
        .then(keep)
        .catch((problem: Error) => {
          if (!stop.signal.aborted) setError(problem.message);
        })
        .finally(() => {
          if (running.current === stop) setBusy(false);
        });
    },
    leave: () => keep(null),
    cancel: () => running.current?.abort(),
  };
}

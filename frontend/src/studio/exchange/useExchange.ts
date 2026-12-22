// SPDX-License-Identifier: MPL-2.0
import { useCallback, useEffect, useRef, useState } from 'react';
import { ask, ExchangeError, findLogin } from './api';
import { signIn, type Login, type Session } from '../../shared/signIn';
import type { Overview, Text } from './types';

const POLL = 5000;
/** Another person may decide something meanwhile. */
const IDLE = 30_000;
/** A request without an answer must not stop the next one. */
const PATIENCE = 60_000;
/** Longer, since an action may send a product of 20 MB. */
const ACTION = 5 * 60_000;

/** Whether an exchange is set up, and this person's sign-in. Kept while Studio is open. */
export function useLogin() {
  const [login, setLogin] = useState<Login | null>(null);
  const [session, setSession] = useState<Session | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    void findLogin(controller.signal).then((found) => {
      if (!controller.signal.aborted) setLogin(found);
    });
    return () => controller.abort();
  }, []);
  return { login, session, setSession };
}
export type Access = ReturnType<typeof useLogin>;

const silent = () => new ExchangeError('The exchange service is unavailable.', 0);
const busy = (o: Overview) =>
  o.revisions.some((r) => r.stages.some((s) => s.state === 'waiting' || s.state === 'reconciling'));

/** The state of the exchange, asked again more often while a step is under way. */
export function useOverview({ login, session, setSession }: Access, t: Text) {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [error, setError] = useState('');
  // Why the shown state may be old. The next answer clears it.
  const [stale, setStale] = useState('');
  const [working, setWorking] = useState(false);
  const [skip, setSkip] = useState(0);
  const [beat, setBeat] = useState(0);
  const life = useRef(new AbortController());
  // Only the newest request may change the screen, and only for the person who made it.
  const newest = useRef(0);
  const leaving = useRef<AbortController | null>(null);
  const acting = useRef<AbortController | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    life.current = controller;
    return () => {
      controller.abort();
      leaving.current?.abort();
    };
  }, []);
  // Another person may sign in here. Nothing of the former one stays on screen.
  const [owner, setOwner] = useState(session);
  if (owner !== session) {
    setOwner(session);
    setOverview(null);
    setSkip(0);
  }
  const holder = useRef(session);
  useEffect(() => {
    holder.current = session;
    return () => acting.current?.abort();
  }, [session]);

  const failed = useCallback(
    (e: unknown, show: (message: string) => void) => {
      if (life.current.signal.aborted) return;
      const status = e instanceof ExchangeError ? e.status : -1;
      if (status === 401) setSession(null);
      if (status === 401 || status === 403) setOverview(null);
      show(
        status === 401
          ? t(
              'Your sign-in has ended. Sign in again.',
              'Ihre Anmeldung ist abgelaufen. Bitte neu anmelden.'
            )
          : status === 403
            ? t(
                'Your account may not use this exchange, or a permission was removed.',
                'Ihr Konto darf diesen Austausch nicht nutzen, oder eine Berechtigung wurde entzogen.'
              )
            : (e as Error).message
      );
    },
    [setSession, t]
  );

  const refresh = useCallback(async () => {
    if (!session || holder.current !== session) return;
    const current = () => mine === newest.current && holder.current === session;
    const mine = ++newest.current;
    const waiting = new AbortController();
    const stop = () => waiting.abort();
    life.current.signal.addEventListener('abort', stop);
    const timer = setTimeout(stop, PATIENCE);
    try {
      const path = '/overview' + (skip ? '/' + skip : '');
      const found = await ask<Overview>(path, session.token, waiting.signal);
      if (life.current.signal.aborted || !current()) return;
      setOverview(found);
      setStale('');
    } catch (e) {
      if (current()) failed(waiting.signal.aborted ? silent() : e, setStale);
    } finally {
      clearTimeout(timer);
      life.current.signal.removeEventListener('abort', stop);
      if (!life.current.signal.aborted && current()) setBeat((n) => n + 1);
    }
  }, [session, skip, failed]);

  useEffect(() => {
    void refresh();
  }, [refresh]);
  useEffect(() => {
    if (!overview) return;
    // Counted from the last answer, so that a slow server is not asked twice.
    const timer = setTimeout(
      () => {
        if (document.hidden) setBeat((n) => n + 1);
        else void refresh();
      },
      busy(overview) ? POLL : IDLE
    );
    return () => clearTimeout(timer);
  }, [overview, beat, refresh]);

  /** Do one thing at a time, then show what the server recorded. */
  async function act(work: (token: string, signal: AbortSignal) => Promise<unknown>) {
    if (!session || working) return false;
    const controller = (acting.current = new AbortController());
    const timer = setTimeout(() => controller.abort(), ACTION);
    setWorking(true);
    setError('');
    try {
      await work(session.token, controller.signal);
      await refresh();
      return true;
    } catch (e) {
      // The server may have recorded a decision and still refuse to carry it out.
      await refresh();
      if (holder.current === session) failed(controller.signal.aborted ? silent() : e, setError);
      return false;
    } finally {
      clearTimeout(timer);
      if (!life.current.signal.aborted) setWorking(false);
    }
  }

  async function enter() {
    if (!login || working) return;
    const controller = (leaving.current = new AbortController());
    setWorking(true);
    setError('');
    try {
      setSession(await signIn(login, t, controller.signal));
      setStale('');
      setError('');
    } catch (e) {
      if (!controller.signal.aborted) failed(e, setError);
    } finally {
      if (!life.current.signal.aborted) setWorking(false);
    }
  }
  function leave() {
    setSession(null);
    setError('');
    setStale('');
  }
  /** The browser does not tell when the sign-in window was closed. */
  const giveUp = () => leaving.current?.abort();
  return { overview, error, stale, working, act, enter, leave, giveUp, refresh, setSkip };
}

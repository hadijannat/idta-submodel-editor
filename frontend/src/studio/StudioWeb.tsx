// SPDX-License-Identifier: MPL-2.0
import { useEffect, useRef, useState } from 'react';
import { signIn, type Login } from '../shared/signIn';
import { authorizeWorkspace, lockWorkspace, type Workspace } from './webSession';
import Studio from './Studio';
import './studioWeb.css';

function Access({ resume, unlock }: { resume: boolean; unlock: (until: number) => void }) {
  const [german, setGerman] = useState(
    document.documentElement.lang === 'de' || (!resume && navigator.language.startsWith('de'))
  );
  const t = (en: string, de: string) => (german ? de : en);
  const [config, setConfig] = useState<Login>();
  const [attempt, setAttempt] = useState(0);
  const [error, setError] = useState<'service' | 'refused' | 'changed' | 'cancelled'>();
  const [busy, setBusy] = useState(false);
  const pending = useRef<AbortController | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const element = dialog.current!;
    const controller = new AbortController();
    element.showModal();
    const timeout = setTimeout(() => controller.abort(new Error('Timeout')), 10000);
    fetch('/api/session/config', {
      signal: controller.signal,
      credentials: 'omit',
      redirect: 'error',
    })
      .then(async (response) => {
        if (!response.ok) throw new Error();
        const value: Login = await response.json();
        if (!controller.signal.aborted) setConfig(value);
      })
      .catch(() => {
        if (element.open && controller.signal.reason?.name !== 'AbortError') setError('service');
      })
      .finally(() => clearTimeout(timeout));
    return () => {
      clearTimeout(timeout);
      controller.abort();
      pending.current?.abort();
      element.close();
    };
  }, [attempt]);

  async function enter() {
    if (!config || busy) return;
    const controller = new AbortController();
    pending.current = controller;
    setError(undefined);
    setBusy(true);
    try {
      const session = await signIn(config, t, controller.signal, {
        keycloak: true,
      });
      const response = await fetch('/api/session', {
        headers: { Authorization: 'Bearer ' + session.token },
        signal: controller.signal,
        credentials: 'omit',
        redirect: 'error',
      });
      if (response.status === 403) {
        setError('refused');
        return;
      }
      if (!response.ok) throw new Error();
      const identity: Workspace = await response.json();
      controller.signal.throwIfAborted();
      if (!authorizeWorkspace(identity, session, () => unlock(0), german ? 'de' : 'en')) {
        setError('changed');
        return;
      }
      unlock(Math.min(identity.expires * 1000, session.until));
    } catch {
      if (!controller.signal.aborted) setError('cancelled');
    } finally {
      if (pending.current === controller) {
        pending.current = null;
        setBusy(false);
      }
    }
  }

  return (
    <dialog
      className="studioAccess"
      ref={dialog}
      aria-labelledby="access-heading"
      lang={german ? 'de' : 'en'}
      onCancel={(event) => event.preventDefault()}
    >
      <div className="accessBrand">
        <img src="/studio-assets/mark.svg" height="32" width="32" alt="" />
        <strong>Supplier Studio</strong>
        <button type="button" className="button light" onClick={() => setGerman(!german)}>
          {german ? 'English' : 'Deutsch'}
        </button>
      </div>
      <h1 id="access-heading">
        {resume
          ? t('Workspace locked', 'Arbeitsbereich gesperrt')
          : t('Sign in to your workspace', 'Im Arbeitsbereich anmelden')}
      </h1>
      <p>
        {resume
          ? t(
              'Sign in with the same account to continue your work.',
              'Mit demselben Konto anmelden, um weiterzuarbeiten.'
            )
          : t(
              'Use your organisation’s account. Drafts stay in this browser. Use your own browser profile on a trusted device.',
              'Verwenden Sie Ihr Organisationskonto. Entwürfe bleiben in diesem Browser. Nutzen Sie ein eigenes Browserprofil auf einem vertrauenswürdigen Gerät.'
            )}
      </p>
      {error && (
        <p role="alert">
          {error === 'refused'
            ? t(
                'This account has no Studio role. Contact your administrator.',
                'Dieses Konto hat keine Studio-Rolle. Bitte die Administration kontaktieren.'
              )
            : error === 'changed'
              ? t(
                  'The account or permissions changed. Use the original account or reload to open a different workspace. Unsaved changes may be lost on reload.',
                  'Konto oder Berechtigungen wurden geändert. Das ursprüngliche Konto nutzen oder für einen anderen Arbeitsbereich neu laden. Ungespeicherte Änderungen können dabei verloren gehen.'
                )
              : error === 'service'
                ? t(
                    'Sign-in is unavailable. Your work is still here. Try again shortly.',
                    'Die Anmeldung ist nicht verfügbar. Ihre Arbeit bleibt erhalten. Versuchen Sie es gleich erneut.'
                  )
                : t(
                    'Could not complete sign-in. Allow the sign-in window and try again.',
                    'Anmeldung fehlgeschlagen. Das Anmeldefenster zulassen und erneut versuchen.'
                  )}
        </p>
      )}
      <div className="row gap-sm wrap">
        <button type="button" className="button primary" disabled={!config || busy} onClick={enter}>
          {busy ? t('Waiting for sign-in…', 'Warte auf Anmeldung…') : t('Sign in', 'Anmelden')}
        </button>
        {busy && (
          <button type="button" className="button light" onClick={() => pending.current?.abort()}>
            {t('Cancel', 'Abbrechen')}
          </button>
        )}
        {error === 'service' && (
          <button
            type="button"
            className="button light"
            onClick={() => {
              setError(undefined);
              setAttempt(attempt + 1);
            }}
          >
            {t('Try again', 'Erneut versuchen')}
          </button>
        )}
        {error === 'changed' && (
          <button type="button" className="button light" onClick={() => location.reload()}>
            {t('Reload', 'Neu laden')}
          </button>
        )}
      </div>
    </dialog>
  );
}

export default function StudioWeb() {
  const [opened, setOpened] = useState(false);
  const [until, setUntil] = useState(0);
  useEffect(() => {
    if (!until) return;
    const timer = setTimeout(lockWorkspace, Math.max(0, until - Date.now()));
    const check = () => {
      if (Date.now() >= until) lockWorkspace();
    };
    document.addEventListener('visibilitychange', check);
    window.addEventListener('pageshow', check);
    return () => {
      clearTimeout(timer);
      document.removeEventListener('visibilitychange', check);
      window.removeEventListener('pageshow', check);
    };
  }, [until]);

  return (
    <>
      {opened && (
        <div hidden={!until}>
          <Studio locked={!until} />
        </div>
      )}
      {!until && (
        <Access
          resume={opened}
          unlock={(expires) => {
            setUntil(expires);
            if (expires) setOpened(true);
          }}
        />
      )}
    </>
  );
}

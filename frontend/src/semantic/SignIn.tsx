// SPDX-License-Identifier: MPL-2.0
import { useText } from '../shared/locale';
import { useOpener } from './focus';
import type { Access } from './session';

/** The way into the licensed dictionaries. Nothing if none is set up or someone is signed in. */
export default function SignIn({ access }: { access: Access }) {
  const t = useText();
  const opener = useOpener(access.busy);
  if (!access.login || access.token) return null;
  return (
    <>
      <button ref={opener} type="button" disabled={access.busy} onClick={access.enter}>
        {access.busy
          ? t('Signing in…', 'Anmeldung läuft…')
          : t('Sign in for licensed dictionaries', 'Für lizenzierte Wörterbücher anmelden')}
      </button>
      {access.busy && (
        <button type="button" onClick={access.cancel}>
          {t('Cancel', 'Abbrechen')}
        </button>
      )}
      {access.error && <span role="alert">{access.error}</span>}
    </>
  );
}

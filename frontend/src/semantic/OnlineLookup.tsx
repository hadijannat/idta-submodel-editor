// SPDX-License-Identifier: MPL-2.0
/** One exact identifier from the dictionary's web service. It may cost money, so a person asks. */
import { useEffect, useState, type ComponentProps } from 'react';
import { useText } from '../shared/locale';
import {
  ask,
  onlineConcept,
  orderable,
  SemanticError,
  type Field,
  type Match,
  type OnlineAnswer,
  type OnlineState,
} from './api';
import { Apply, Entry } from './Entry';
import { dictionaryName } from './useSources';

export default function OnlineLookup({
  token,
  identifier,
  lang,
  field,
  apply,
}: {
  token: string;
  identifier: string;
  lang: string;
  field?: Field;
  /** Absent if concepts can only be read here. */
  apply?: Omit<ComponentProps<typeof Apply>, 'id' | 'iri'>;
}) {
  const t = useText();
  const [online, setOnline] = useState<OnlineState[]>([]);
  const [sure, setSure] = useState('');
  const [busy, setBusy] = useState(false);
  const [answer, setAnswer] = useState<{
    id: string;
    given?: OnlineAnswer;
    label?: string;
    text: string;
  } | null>(null);
  useEffect(() => {
    const stop = new AbortController();
    // Reading the state asks our own server only. It is refused without the permission.
    ask<{ providers: OnlineState[] }>('/online/status', token, stop.signal)
      .then((found) => setOnline(found.providers.filter((p) => p.health === 'ready')))
      .catch(() => {});
    return () => stop.abort();
  }, [token, answer]);
  const provider = orderable(identifier);
  const service = online.find((p) => p.provider === provider);
  const shown = answer?.id === identifier ? answer : null;
  // What was paid for stays readable, also if the service has stopped since.
  if (!provider || (!service && !shown)) return null;
  const key = provider + identifier;
  const match: Match | null = shown?.given
    ? { concept: onlineConcept(shown.given.entry, lang), preview: shown.given.preview ?? null }
    : null;

  async function request() {
    setBusy(true);
    try {
      const out = await ask<OnlineAnswer>(
        '/online',
        token,
        // Not tied to this view: a request that was sent has been paid for.
        new AbortController().signal,
        {
          provider: service!.provider,
          identifier,
          release: service!.release,
          confirm: true,
          // For the comparison on our own server. The web service does not get them.
          elementType: field?.elementType || undefined,
          valueType: field?.valueType || undefined,
        }
      );
      setAnswer({
        id: identifier,
        given: out,
        label: `${dictionaryName(service!.provider)} ${out.release}`,
        text: out.cached
          ? t('from the store, no request was made', 'aus dem Speicher, ohne Anfrage')
          : t('requested now', 'gerade abgefragt'),
      });
    } catch (error) {
      setAnswer({
        id: identifier,
        text:
          error instanceof SemanticError && error.status === 429
            ? t('The request budget is used up.', 'Das Anfragebudget ist aufgebraucht.')
            : t(
                'The web service gave no usable answer.',
                'Der Webdienst gab keine brauchbare Antwort.'
              ),
      });
    } finally {
      setSure('');
      setBusy(false);
    }
  }
  return (
    <section className="conceptOnline" aria-label={t('Web service', 'Webdienst')}>
      <h3>
        {t('Web service of ', 'Webdienst von ')}
        {dictionaryName(provider)}
      </h3>
      {service && (
        <>
          <p>
            {t(
              'A request may be charged. Left today: ',
              'Eine Anfrage kann Kosten verursachen. Heute übrig: '
            )}
            {service.remainingDaily}
          </p>
          <label>
            <input
              type="checkbox"
              checked={sure === key}
              disabled={busy}
              onChange={(e) => setSure(e.target.checked ? key : '')}
            />
            {t('Ask for exactly ', 'Genau abfragen: ')}
            <code>{identifier}</code>
          </label>
          <button type="button" disabled={busy || sure !== key} onClick={() => void request()}>
            {busy ? t('Asking…', 'Abfrage läuft…') : t('Send request', 'Anfrage senden')}
          </button>
        </>
      )}
      {shown && <p role="status">{[shown.label, shown.text].filter(Boolean).join(' · ')}</p>}
      {match && (
        <Entry source={{ id: 'online', label: shown!.label! }} match={match} t={t} lang={lang} />
      )}
      {match &&
        apply &&
        (match.preview ? (
          <Apply key={identifier} id={identifier} {...apply} />
        ) : (
          <p>
            {t(
              'The server did not compare this with the field, so it cannot be used from here.',
              'Der Server hat dies nicht mit dem Feld verglichen. Es kann hier daher nicht verwendet werden.'
            )}
          </p>
        ))}
    </section>
  );
}

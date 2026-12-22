// SPDX-License-Identifier: MPL-2.0
/**
 * Find and read a concept, and use its identifier for a field.
 *
 * Shared by Supplier Studio and the Classic Editor. Only the identifier is ever handed
 * on: licensed names and definitions are shown here and stay out of the product.
 */
import { lazy, Suspense, useContext, useEffect, useId, useMemo, useRef, useState } from 'react';
import { Language, useText, type Text } from '../shared/locale';
import { Icon } from '../shared/Icon';
import {
  DICTIONARIES,
  orderable,
  type Concept,
  type Field,
  type Match,
  type Project,
  type Source,
  type SourceState,
} from './api';
import { Apply, Entry, type Key } from './Entry';
import { useHeading } from './focus';
import { useAccess } from './session';
import SignIn from './SignIn';
import { useSources } from './useSources';
import OnlineLookup from './OnlineLookup';
import './semantic.css';

const Administration = lazy(() => import('./Administration'));

const reasons = (state: SourceState, t: Text) =>
  ({
    ready: t('Ready', 'Bereit'),
    'signed-out': t('Sign in to search it', 'Zum Suchen anmelden'),
    forbidden: t('Your account may not read it', 'Ihr Konto darf darin nicht lesen'),
    missing: t('Nothing available here', 'Nichts vorhanden'),
    expired: t(
      'The licence period of the release has ended',
      'Die Lizenz der Ausgabe ist abgelaufen'
    ),
    invalid: t(
      'The release is damaged and is not used',
      'Die Ausgabe ist beschädigt und wird nicht verwendet'
    ),
    refused: t('Its release cannot be used now', 'Die Ausgabe ist derzeit nicht nutzbar'),
    unavailable: t('Did not answer', 'Keine Antwort'),
    disabled: t('Not set up', 'Nicht eingerichtet'),
  })[state];

interface Hit {
  source: Source;
  concept: Concept;
}
interface Outcome {
  key: string;
  /** Who was asked. A change of the sign-in or a release makes other sources. */
  ready: Source[];
  hits: Hit[];
  /** Ready sources that did not answer this search. */
  failed: string[];
  asked: string[];
  more: number;
}

export interface Props {
  project?: Project;
  /** The identifier the field has now. */
  current?: string | null;
  /** The identifier its template or file gave it. Replacing it takes a second step. */
  given?: string | null;
  /** The whole reference the field has now, where nobody can tell who gave it. */
  present?: Key[];
  field?: Field;
  /** Absent if concepts can only be read here. */
  onApply?: (identifier: string) => void;
}

export default function ConceptLookup({ project, current, given, present, field, onApply }: Props) {
  const t = useText();
  const locale = useContext(Language);
  const id = useId();
  const access = useAccess();
  const { sources, incomplete, refused, again } = useSources(project, access);
  const [managing, setManaging] = useState(false);
  const [query, setQuery] = useState('');
  const [kind, setKind] = useState('property');
  const [lang, setLang] = useState<string>(locale);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [picked, setPicked] = useState<{
    source: string;
    id: string;
    /** Opened from another concept, whose button is gone now. */
    moved?: boolean;
  } | null>(null);
  // Another person may sign in here. Nothing the former one opened stays.
  const [owner, setOwner] = useState(access.token);
  if (owner !== access.token) {
    setOwner(access.token);
    setManaging(false);
    if (DICTIONARIES.some((d) => d === picked?.source)) setPicked(null);
  }
  const heading = useHeading(managing ? null : access.token ? 'in' : 'out', true);
  const ready = useMemo(() => sources.filter((s) => s.state === 'ready'), [sources]);
  const wanted = query.trim();
  const key = [wanted, kind, lang].join('|');
  // Stays the same array while typing, or each key would ask for the open concept again.
  const holders = useMemo(
    () => (picked ? ready.filter((s) => s.id === picked.source) : ready),
    [ready, picked]
  );

  useEffect(() => {
    if (wanted.length < 2 || !ready.length) return;
    const stop = new AbortController();
    const timer = setTimeout(async () => {
      const answers = await Promise.allSettled(
        ready.map(async (source) => {
          const found = await source.search({ query: wanted, kind, lang }, stop.signal);
          // An identifier is looked up as it is written, whatever kind it has.
          const exact = /[#:/]/.test(wanted)
            ? await source.find(wanted, {}, lang, stop.signal)
            : null;
          const rest = found.concepts.filter((c) => c.canonicalId !== exact?.concept.canonicalId);
          return {
            hits: [...(exact ? [exact.concept] : []), ...rest].map((concept) => ({
              source,
              concept,
            })),
            more: Math.max(0, found.total - found.concepts.length),
          };
        })
      );
      if (stop.signal.aborted) return;
      const next: Outcome = { key, ready, hits: [], failed: [], asked: [], more: 0 };
      answers.forEach((answer, i) => {
        if (answer.status === 'fulfilled') {
          next.asked.push(ready[i].label);
          next.hits.push(...answer.value.hits);
          next.more += answer.value.more;
        } else next.failed.push(ready[i].label);
      });
      setOutcome(next);
    }, 300);
    return () => {
      clearTimeout(timer);
      stop.abort();
    };
  }, [wanted, kind, lang, ready, key]);

  const shown =
    wanted.length >= 2 && outcome?.key === key && outcome.ready === ready ? outcome : null;
  const searching = wanted.length >= 2 && ready.length > 0 && !shown;
  const chosen = picked ?? (current ? { source: '', id: current } : null);
  const status = searching
    ? t('Searching…', 'Suche läuft…')
    : !ready.length
      ? t(
          'No dictionary can be searched at the moment.',
          'Derzeit kann kein Wörterbuch durchsucht werden.'
        )
      : wanted.length < 2
        ? t(
            'Enter at least two characters or an exact identifier.',
            'Mindestens zwei Zeichen oder eine genaue Kennung eingeben.'
          )
        : shown && !shown.hits.length && shown.asked.length
          ? t('Nothing found in: ', 'Nichts gefunden in: ') + shown.asked.join(', ')
          : shown?.hits.length
            ? shown.hits.length +
              t(' found', ' gefunden') +
              (shown.more
                ? t(
                    '. More exist, so narrow the search.',
                    '. Es gibt weitere, bitte Suche eingrenzen.'
                  )
                : '')
            : '';

  if (managing && access.token)
    return (
      <div className="concepts">
        <button type="button" onClick={() => setManaging(false)}>
          {t('Back to the search', 'Zurück zur Suche')}
        </button>
        <Suspense fallback={<p role="status">{t('Loading…', 'Wird geladen…')}</p>}>
          <Administration token={access.token} changed={again} />
        </Suspense>
      </div>
    );
  return (
    <div className="concepts">
      <h3 ref={heading} tabIndex={-1}>
        {t('Search the dictionaries', 'Wörterbücher durchsuchen')}
      </h3>
      <ul className="conceptSources" aria-label={t('Sources', 'Quellen')}>
        {sources.map((s) => (
          <li key={s.id} className={s.state}>
            <Icon
              name={s.state === 'ready' ? 'check' : s.state === 'disabled' ? 'more' : 'alert'}
              size={14}
            />
            <strong>{s.label}</strong>
            <span>{reasons(s.state, t)}</span>
          </li>
        ))}
        {incomplete && (
          <li className="unavailable">
            <Icon name="alert" size={14} />
            <strong>{t('Public dictionaries', 'Öffentliche Wörterbücher')}</strong>
            <span>{reasons('unavailable', t)}</span>
          </li>
        )}
      </ul>
      {(access.login || access.token) && (
        <p className="conceptAccount">
          {access.token && (
            <>
              <button type="button" onClick={() => setManaging(true)}>
                {t('Releases and mappings', 'Ausgaben und Zuordnungen')}
              </button>
              <button
                type="button"
                onClick={() => {
                  access.leave();
                  setQuery('');
                }}
              >
                {t('Forget sign-in', 'Anmeldung vergessen')}
              </button>
            </>
          )}
          <SignIn access={access} />
        </p>
      )}
      {access.ended && (
        <p role="alert">
          {t(
            'Your sign-in has ended. Sign in again.',
            'Ihre Anmeldung ist abgelaufen. Bitte neu anmelden.'
          )}
        </p>
      )}
      {refused.length > 0 && (
        <p role="alert">
          {t(
            'Not asked, because its release cannot be used now: ',
            'Nicht gefragt, da die Ausgabe derzeit nicht nutzbar ist: '
          )}
          {refused.join(', ')}
        </p>
      )}
      <div className="conceptSearch">
        <label htmlFor={id + '-query'}>
          {t('Name or exact identifier', 'Name oder genaue Kennung')}
        </label>
        <input
          id={id + '-query'}
          type="search"
          maxLength={256}
          autoComplete="off"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <label htmlFor={id + '-kind'}>{t('Kind', 'Art')}</label>
        <select id={id + '-kind'} value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="property">{t('Property', 'Merkmal')}</option>
          <option value="class">{t('Class', 'Klasse')}</option>
          <option value="unit">{t('Unit', 'Einheit')}</option>
          <option value="value">{t('Value', 'Wert')}</option>
        </select>
        <label htmlFor={id + '-lang'}>{t('Language', 'Sprache')}</label>
        <select id={id + '-lang'} value={lang} onChange={(e) => setLang(e.target.value)}>
          {['en', 'de', 'fr', 'es', 'it', 'nl', 'pl', 'zh', 'ja'].map((code) => (
            <option key={code} value={code}>
              {new Intl.DisplayNames([locale], { type: 'language' }).of(code)}
            </option>
          ))}
        </select>
      </div>
      <p role="status" className="conceptStatus">
        {status}
      </p>
      {!!shown?.failed.length && (
        <p role="alert">
          {t(
            'Did not answer, so the result is incomplete: ',
            'Keine Antwort, das Ergebnis ist daher unvollständig: '
          )}
          {shown.failed.join(', ')}
        </p>
      )}
      <div className="conceptColumns">
        {!!shown?.hits.length && (
          <ul className="conceptHits" aria-label={t('Results', 'Ergebnisse')}>
            {shown.hits.map(({ source, concept }) => (
              <li key={source.id + concept.canonicalId}>
                <button
                  type="button"
                  aria-pressed={picked?.source === source.id && picked.id === concept.canonicalId}
                  onClick={() => setPicked({ source: source.id, id: concept.canonicalId })}
                >
                  <strong>{concept.preferredName || concept.canonicalId}</strong>
                  <code>{concept.canonicalId}</code>
                  <span>
                    {source.label}
                    {source.demo && ' · ' + t('fictional', 'fiktiv')}
                    {concept.datatypeHint && ' · ' + concept.datatypeHint}
                    {concept.unitHint && ' · ' + concept.unitHint}
                    {concept.deprecated && ' · ' + t('withdrawn', 'zurückgezogen')}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
        {chosen && (
          <ConceptDetails
            key={chosen.source + '|' + chosen.id}
            id={chosen.id}
            sources={holders}
            incomplete={refused.length > 0}
            waiting={access.login === undefined}
            lang={lang}
            current={current}
            given={given}
            present={present}
            field={field}
            moved={picked?.moved}
            open={(source, other) => setPicked({ source, id: other, moved: true })}
            onApply={onApply}
          />
        )}
      </div>
      {access.token && (
        <OnlineLookup
          // Another person starts anew, without the answer and the confirmation of the former.
          key={access.token}
          token={access.token}
          // A complete identifier that was typed counts, not the one the field has.
          identifier={orderable(wanted) ? wanted : (chosen?.id ?? wanted)}
          lang={lang}
          field={field}
          apply={onApply && { current, given, present, use: onApply }}
        />
      )}
    </div>
  );
}

function ConceptDetails({
  id,
  sources,
  incomplete,
  waiting,
  lang,
  current,
  given,
  present,
  field,
  moved,
  open,
  onApply,
}: {
  id: string;
  sources: Source[];
  /** A dictionary could not be asked, so it may well have the identifier. */
  incomplete: boolean;
  waiting: boolean;
  lang: string;
  current?: string | null;
  given?: string | null;
  present?: Key[];
  field?: Field;
  moved?: boolean;
  open: (source: string, id: string) => void;
  onApply?: (identifier: string) => void;
}) {
  const t = useText();
  const [answer, setAnswer] = useState<{
    sources: Source[];
    found: { source: Source; match: Match }[];
    failed: string[];
  } | null>(null);
  const area = useRef<HTMLElement>(null);
  useEffect(() => {
    if (moved) area.current?.focus();
  }, [moved]);
  const elementType = field?.elementType;
  const valueType = field?.valueType;

  useEffect(() => {
    if (waiting) return;
    const stop = new AbortController();
    void Promise.allSettled(
      sources.map((s) => s.find(id, { elementType, valueType }, lang, stop.signal))
    ).then((answers) => {
      if (stop.signal.aborted) return;
      setAnswer({
        sources,
        found: answers.flatMap((a, i) =>
          a.status === 'fulfilled' && a.value ? [{ source: sources[i], match: a.value }] : []
        ),
        failed: answers.flatMap((a, i) => (a.status === 'rejected' ? [sources[i].label] : [])),
      });
    });
    return () => stop.abort();
  }, [id, sources, waiting, lang, elementType, valueType]);

  // Other sources, so perhaps another person: what the former ones said must go at once.
  if (answer?.sources !== sources)
    return (
      <section
        ref={area}
        tabIndex={-1}
        className="conceptDetails"
        aria-label={t('Concept', 'Konzept')}
      >
        <p role="status">{t('Loading…', 'Wird geladen…')}</p>
      </section>
    );
  const { found, failed } = answer;
  const iri = found.find((f) => f.match.concept.canonicalIri)?.match.concept.canonicalIri;
  return (
    <section
      ref={area}
      tabIndex={-1}
      className="conceptDetails"
      aria-label={t('Concept', 'Konzept')}
    >
      {failed.length > 0 && (
        <p role="alert">
          {t('Did not answer: ', 'Keine Antwort: ')}
          {failed.join(', ')}
        </p>
      )}
      {!found.length && (
        <>
          <h3>
            <code>{id}</code>
          </h3>
          <p>
            {!sources.length
              ? t('No source can be asked.', 'Es kann keine Quelle gefragt werden.')
              : incomplete
                ? t(
                    'The other sources do not have this identifier exactly as written.',
                    'Die anderen Quellen enthalten diese Kennung nicht genau so.'
                  )
                : t(
                    'No available source has this identifier exactly as written. That does not make it wrong.',
                    'Keine verfügbare Quelle enthält diese Kennung genau so. Sie ist deshalb nicht falsch.'
                  )}
          </p>
        </>
      )}
      {found.map(({ source, match }) => (
        <Entry key={source.id} source={source} match={match} open={open} t={t} lang={lang} />
      ))}
      {onApply && found.length > 0 && (
        <Apply id={id} iri={iri} current={current} given={given} present={present} use={onApply} />
      )}
    </section>
  );
}

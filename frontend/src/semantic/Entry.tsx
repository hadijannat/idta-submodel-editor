// SPDX-License-Identifier: MPL-2.0
/** One concept: what a source says about it, and the step that makes a field cite it. */
import { useEffect, useId, useState } from 'react';
import { useText, type Text } from '../shared/locale';
import type { Concept, Dictionary, Match, Related, Source } from './api';
import { dictionaryName } from './useSources';

/** One key of the reference a field has. */
export interface Key {
  type: string;
  value: string;
}

/** What one source says about a concept. */
export function Entry({
  source,
  match,
  open,
  t,
  lang,
}: {
  source: Pick<Source, 'id' | 'label' | 'demo' | 'related'>;
  match: Match;
  open?: (source: string, id: string) => void;
  t: Text;
  lang: string;
}) {
  const c = match.concept;
  const warnings = [...new Set([...(match.preview?.warnings ?? []), ...c.notes])];
  const others = Object.entries(c.labels ?? {}).filter(([, text]) => text !== c.preferredName);
  const licensed = source.id === 'eclass' || source.id === 'iec_cdd';
  return (
    <article>
      <h3>{c.preferredName || c.canonicalId}</h3>
      {c.deprecated && (
        <p role="note" className="conceptWarning">
          {t(
            'This release has withdrawn the concept.',
            'Diese Ausgabe hat das Konzept zurückgezogen.'
          )}{' '}
          {open && c.replacement && (
            <button type="button" onClick={() => open(source.id, c.replacement!)}>
              {t('Open its successor ', 'Nachfolger öffnen ')}
              <code>{c.replacement}</code>
            </button>
          )}
        </p>
      )}
      {c.definition && <p>{c.definition}</p>}
      <dl>
        <Fact name={t('Identifier', 'Kennung')} value={c.canonicalId} mono />
        <Fact name="IRI" value={c.canonicalIri} mono />
        <Fact name={t('Type', 'Datentyp')} value={c.datatypeHint} />
        <Fact
          name={t('Unit', 'Einheit')}
          value={[c.unitHint, c.unit].filter(Boolean).join(' · ')}
        />
        <Fact
          name={t('Other languages', 'Andere Sprachen')}
          value={others.map(([l, x]) => `${x} (${l})`).join(', ')}
        />
        <Fact name={t('Also called', 'Synonyme')} value={c.synonyms?.join(', ')} />
        <Fact
          name={t('Source', 'Quelle')}
          value={
            source.id === 'project'
              ? source.label +
                ' · ' +
                t('not checked against a dictionary', 'nicht mit einem Wörterbuch abgeglichen')
              : source.demo
                ? source.label
                : licensed && match.release
                  ? `${dictionaryName(source.id as Dictionary)} · ${match.release.version} · ${t('valid until ', 'gültig bis ')}${match.release.expiresAt.slice(0, 10)}`
                  : source.label
          }
        />
        <Fact name={t('Release', 'Ausgabe')} value={match.release?.releaseId} mono />
      </dl>
      {c.values.length > 0 && (
        <details>
          <summary>
            {t('Allowed values', 'Zulässige Werte')} ({c.values.length})
          </summary>
          <ul className="conceptValues">
            {/* ponytail: the first 200, search inside a list when someone needs it */}
            {c.values.slice(0, 200).map((v, i) => (
              <li key={i}>
                {v.label && v.label !== v.value ? v.label + ' · ' : ''}
                {v.value} {v.id && <code>{v.id}</code>}
              </li>
            ))}
          </ul>
        </details>
      )}
      {warnings.length > 0 && (
        <ul className="conceptWarning">
          {warnings.map((w) => (
            <li key={w}>{w}</li>
          ))}
        </ul>
      )}
      {match.preview?.notes.map((n) => (
        <p key={n}>{n}</p>
      ))}
      {open && source.related && ['property', 'class'].includes(c.kind) && !c.deprecated && (
        <RelatedList source={source} concept={c} open={open} t={t} lang={lang} />
      )}
    </article>
  );
}

const Fact = ({ name, value, mono }: { name: string; value?: string | null; mono?: boolean }) =>
  value ? (
    <div>
      <dt>{name}</dt>
      <dd className={mono ? 'mono' : undefined}>{value}</dd>
    </div>
  ) : null;

/** The classes a property belongs to, or the properties of a class. Asked for on demand. */
function RelatedList({
  source,
  concept,
  open,
  t,
  lang,
}: {
  source: Pick<Source, 'id' | 'related'>;
  concept: Concept;
  open: (source: string, id: string) => void;
  t: Text;
  lang: string;
}) {
  const [items, setItems] = useState<Related[] | string | null>(null);
  const [asked, setAsked] = useState(false);
  useEffect(() => {
    if (!asked) return;
    const stop = new AbortController();
    source.related!(concept, lang, stop.signal)
      .then(setItems)
      .catch(() => {
        if (!stop.signal.aborted) setItems(t('Did not answer.', 'Keine Antwort.'));
      });
    return () => stop.abort();
  }, [asked, source, concept, lang, t]);
  return (
    <details onToggle={(e) => e.currentTarget.open && setAsked(true)}>
      <summary>
        {concept.kind === 'class'
          ? t('Properties of this class', 'Merkmale dieser Klasse')
          : t('Classes with this property', 'Klassen mit diesem Merkmal')}
      </summary>
      {typeof items === 'string' ? (
        <p role="alert">{items}</p>
      ) : !items ? (
        <p role="status">{t('Loading…', 'Wird geladen…')}</p>
      ) : !items.length ? (
        <p>{t('The release names none.', 'Die Ausgabe nennt keine.')}</p>
      ) : (
        <ul className="conceptValues">
          {items.map((item) => (
            <li key={item.id}>
              <button type="button" onClick={() => open(source.id, item.id)}>
                {item.name} <code>{item.id}</code>
              </button>
            </li>
          ))}
        </ul>
      )}
    </details>
  );
}

/** The last step: the exact identifier the field will cite, and what it replaces. */
export function Apply({
  id,
  iri,
  current,
  given,
  present,
  use: onApply,
}: {
  id: string;
  iri?: string | null;
  current?: string | null;
  given?: string | null;
  present?: Key[];
  use: (identifier: string) => void;
}) {
  const t = useText();
  const name = useId();
  const [form, setForm] = useState<'id' | 'iri'>('id');
  const [sure, setSure] = useState(false);
  const written = form === 'iri' && iri ? iri : id;
  // A reference with several keys cites something else than its first key alone.
  const several = !!present && present.length > 1;
  const same = written === current && !several;
  const replaces = given ? written !== given : !!present?.length && !same;
  return (
    <div className="conceptApply">
      {iri && iri !== id && (
        <fieldset>
          <legend>{t('Written as', 'Schreibweise')}</legend>
          {(['id', 'iri'] as const).map((value) => (
            <label key={value}>
              <input
                type="radio"
                name={name}
                checked={form === value}
                onChange={() => setForm(value)}
              />
              {value === 'id' ? 'ID' : 'IRI'}
            </label>
          ))}
        </fieldset>
      )}
      <p>
        {t('The field will cite exactly ', 'Das Feld verweist dann genau auf ')}
        <code>{written}</code>
        {'. '}
        {t(
          'Names and definitions are not copied.',
          'Namen und Definitionen werden nicht übernommen.'
        )}
      </p>
      {replaces && (
        <label className="conceptReplace">
          <input type="checkbox" checked={sure} onChange={(e) => setSure(e.target.checked)} />
          <span>
            {given
              ? t(
                  'Replace the identifier given by the template or file: ',
                  'Kennung aus der Vorlage oder Datei ersetzen: '
                )
              : several
                ? t(
                    'Replace the whole present reference of this field: ',
                    'Den ganzen bisherigen Verweis dieses Feldes ersetzen: '
                  )
                : t(
                    'Replace the identifier this field has now: ',
                    'Kennung ersetzen, die dieses Feld jetzt hat: '
                  )}
            <code>
              {given ||
                (several
                  ? present.map((k) => `(${k.type})${k.value}`).join(', ')
                  : present![0].value)}
            </code>
            <small>
              {t(
                'Receivers may no longer recognise this field.',
                'Empfänger erkennen dieses Feld dann möglicherweise nicht mehr.'
              )}
            </small>
          </span>
        </label>
      )}
      <button
        type="button"
        className="conceptPrimary"
        disabled={same || (replaces && !sure)}
        onClick={() => onApply(written)}
      >
        {same
          ? t('The field already cites this', 'Das Feld verweist bereits darauf')
          : t('Use this identifier', 'Diese Kennung verwenden')}
      </button>
    </div>
  );
}

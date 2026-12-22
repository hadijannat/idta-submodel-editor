// SPDX-License-Identifier: MPL-2.0
/**
 * What the dictionaries say about a finished product.
 *
 * A finding could be decided. An unknown could not, and is never shown as an error.
 */
import { useEffect, useRef, useState } from 'react';
import { Icon } from '../shared/Icon';
import { useText, type Text } from '../shared/locale';
import { checkMeaning, SemanticError, type Finding, type MeaningReport } from './api';
import { useHeading } from './focus';
import { useAccess } from './session';
import SignIn from './SignIn';
import { dictionaryName } from './useSources';
import './semantic.css';

const said = (t: Text): Record<string, string> => ({
  'SEM-DEPRECATED': t(
    'The dictionary has withdrawn this concept',
    'Das Wörterbuch hat dieses Konzept zurückgezogen'
  ),
  'SEM-TYPE-INCOMPATIBLE': t(
    'The value type cannot hold what the concept describes',
    'Der Datentyp passt nicht zu dem Konzept'
  ),
  'SEM-ELEMENT-KIND': t(
    'The kind of field does not fit the concept',
    'Die Art des Feldes passt nicht zu dem Konzept'
  ),
  'SEM-VALUE-NOT-ALLOWED': t(
    'The value is not in the list of allowed values',
    'Der Wert steht nicht in der Liste der zulässigen Werte'
  ),
  'SEM-VALUEID-MISMATCH': t(
    'The identifier of the value names another value',
    'Die Kennung des Wertes gehört zu einem anderen Wert'
  ),
  'SEM-DATA-TYPE-MISMATCH': t(
    'The definition in the product has another data type than the dictionary',
    'Die Definition im Produkt hat einen anderen Datentyp als das Wörterbuch'
  ),
  'SEM-UNIT-MISMATCH': t(
    'The definition in the product has another unit than the dictionary',
    'Die Definition im Produkt hat eine andere Einheit als das Wörterbuch'
  ),
  'SEM-CONCEPT-CONFLICT': t(
    'The product defines this concept in contradicting ways',
    'Das Produkt definiert dieses Konzept widersprüchlich'
  ),
  'SEM-CONCEPT-AMBIGUOUS': t(
    'The product defines this concept more than once',
    'Das Produkt definiert dieses Konzept mehrfach'
  ),
  'SEM-CONCEPT-DUPLICATE': t(
    'The product repeats this definition',
    'Das Produkt wiederholt diese Definition'
  ),
  'SEM-LANG-DUP-CONFLICT': t(
    'One language has two different texts',
    'Eine Sprache hat zwei verschiedene Texte'
  ),
  'SEM-LANG-TAG-INVALID': t('The language code is not valid', 'Der Sprachcode ist ungültig'),
  'SEM-RANGE-ORDER': t(
    'The lower bound is above the upper bound',
    'Die untere Grenze liegt über der oberen'
  ),
  'SEM-RANGE-TYPE': t(
    'A bound does not fit the value type',
    'Eine Grenze passt nicht zum Datentyp'
  ),
  'SEM-LIST-SEMID-MISMATCH': t(
    'An entry cites another concept than its list',
    'Ein Eintrag verweist auf ein anderes Konzept als seine Liste'
  ),
  'SEM-LIST-TYPE-MISMATCH': t(
    'An entry is of another kind than its list says',
    'Ein Eintrag ist von anderer Art als die Liste angibt'
  ),
  'SEM-LIST-VALUETYPE-MISMATCH': t(
    'An entry has another value type than its list says',
    'Ein Eintrag hat einen anderen Datentyp als die Liste angibt'
  ),
  'SEM-LIST-VALUETYPE-MISSING': t(
    'The list does not name the value type of its entries',
    'Die Liste nennt den Datentyp ihrer Einträge nicht'
  ),
  'UNK-CONCEPT-NOT-FOUND': t(
    'No available source defines this concept',
    'Keine verfügbare Quelle definiert dieses Konzept'
  ),
  'UNK-NOT-IN-RELEASE': t(
    'Only the product itself defines this concept',
    'Nur das Produkt selbst definiert dieses Konzept'
  ),
  'UNK-CONCEPT-AMBIGUOUS': t(
    'The concept has several definitions, so nothing was compared',
    'Das Konzept hat mehrere Definitionen, daher wurde nichts verglichen'
  ),
  'UNK-EXTERNAL-REF': t(
    'The reference has several parts and names no single concept',
    'Der Verweis hat mehrere Teile und nennt kein einzelnes Konzept'
  ),
  'UNK-LIST-NOT-IN-RELEASE': t(
    'The dictionary does not have the value list the product states',
    'Das Wörterbuch enthält die Werteliste des Produkts nicht'
  ),
  'UNK-UNIT-NOT-IN-RELEASE': t(
    'The dictionary does not have the unit the product states',
    'Das Wörterbuch enthält die Einheit des Produkts nicht'
  ),
  'UNK-NO-VALUE-ID': t(
    'Nothing confirms the identifier of the value',
    'Nichts bestätigt die Kennung des Wertes'
  ),
  'UNK-NO-DATA-TYPE': t(
    'The definition names no data type',
    'Die Definition nennt keinen Datentyp'
  ),
});
const other = (t: Text) =>
  t('No rule exists to compare this', 'Für diesen Vergleich gibt es keine Regel');
const SHOWN = 20;

function Group({ code, items, t }: { code: string; items: Finding[]; t: Text }) {
  return (
    <details>
      <summary>
        {said(t)[code] ?? other(t)} ({items.length})
      </summary>
      <ul className="conceptValues">
        {items.slice(0, SHOWN).map((item, i) => {
          const actual =
            typeof item.actual === 'string' ? item.actual : item.actual?.keys[0]?.value;
          const cited = item.semanticId?.keys.map((k) => k.value).join(' / ') ?? item.conceptId;
          return (
            <li key={i}>
              {item.path || item.submodelId || item.shellId || ''} {cited && <code>{cited}</code>}
              {actual && actual !== cited && t(' · given: ', ' · angegeben: ') + actual}
            </li>
          );
        })}
        {items.length > SHOWN && (
          <li>{t('and more: ', 'und weitere: ') + (items.length - SHOWN)}</li>
        )}
      </ul>
      <small>{code}</small>
    </details>
  );
}

const grouped = (items: Finding[]) => {
  const found = new Map<string, Finding[]>();
  for (const item of items) found.set(item.code, [...(found.get(item.code) ?? []), item]);
  return [...found];
};

export default function Meaning({ environment }: { environment: object }) {
  const t = useText();
  const access = useAccess();
  const { token } = access;
  const [answer, setAnswer] = useState<{
    environment: object;
    token: string | null;
    report?: MeaningReport;
    error?: string;
  }>();
  const [busy, setBusy] = useState(false);
  const running = useRef<AbortController | null>(null);
  const heading = useHeading(token ? 'in' : null);
  useEffect(() => () => running.current?.abort(), []);
  // An answer holds for the product and the person it was given for.
  const mine = answer?.environment === environment && answer.token === token ? answer : undefined;
  const report = mine?.report;

  async function run() {
    running.current?.abort();
    const stop = (running.current = new AbortController());
    setBusy(true);
    try {
      const found = await checkMeaning(environment, token, stop.signal);
      if (!stop.signal.aborted) setAnswer({ environment, token, report: found });
    } catch (problem) {
      if (stop.signal.aborted) return;
      const status = problem instanceof SemanticError ? problem.status : 0;
      setAnswer({
        environment,
        // A refused sign-in has ended, and this is still the answer to the question.
        token: status === 401 ? null : token,
        error:
          status === 413
            ? t(
                'The product is too large for this check.',
                'Das Produkt ist für diese Prüfung zu groß.'
              )
            : status === 401
              ? t(
                  'Your sign-in has ended. Sign in again.',
                  'Ihre Anmeldung ist abgelaufen. Bitte neu anmelden.'
                )
              : status === 403
                ? t(
                    'Your sign-in does not allow this check.',
                    'Ihre Anmeldung erlaubt diese Prüfung nicht.'
                  )
                : t('The check could not be made.', 'Die Prüfung war nicht möglich.'),
      });
    } finally {
      if (running.current === stop) setBusy(false);
    }
  }
  const open = report ? report.unknowns.length + report.stats.omitted : 0;
  return (
    <section className="concepts conceptMeaning" aria-label={t('Meaning', 'Bedeutung')}>
      <h3 ref={heading} tabIndex={-1}>
        {t('Meaning of the fields', 'Bedeutung der Felder')}
      </h3>
      <p>
        {token
          ? t(
              'Compares identifiers, types, units and values with the active licensed releases. The result stays here and is not written into the product.',
              'Vergleicht Kennungen, Datentypen, Einheiten und Werte mit den aktiven lizenzierten Ausgaben. Das Ergebnis bleibt hier und wird nicht in das Produkt geschrieben.'
            )
          : t(
              'Compares identifiers, types, units and values with the definitions inside the product. No dictionary is asked.',
              'Vergleicht Kennungen, Datentypen, Einheiten und Werte mit den Definitionen im Produkt. Es wird kein Wörterbuch gefragt.'
            )}
      </p>
      <p className="conceptAccount">
        <button type="button" disabled={busy} onClick={() => void run()}>
          {busy ? t('Checking…', 'Prüfung läuft…') : t('Check the meaning', 'Bedeutung prüfen')}
        </button>
        <SignIn access={access} />
      </p>
      {mine?.error && <p role="alert">{mine.error}</p>}
      {report && (
        <>
          <p role="status">
            <Icon
              name={report.findings.length ? 'alert' : report.verified ? 'check' : 'info'}
              size={16}
            />{' '}
            <strong>
              {report.verified && !report.findings.length
                ? t(
                    'The licensed releases confirm every reference.',
                    'Die lizenzierten Ausgaben bestätigen jeden Verweis.'
                  )
                : report.findings.length +
                  t(' to look at, ', ' zu prüfen, ') +
                  open +
                  t(' could not be decided', ' nicht entscheidbar')}
            </strong>
          </p>
          {report.releases?.map((r) => (
            <p key={r.releaseId}>
              {dictionaryName(r.provider)} {r.version} <code>{r.releaseId.slice(0, 12)}</code>
            </p>
          ))}
          {!!report.unavailable?.length && (
            <p role="alert">
              {t(
                'Not used, because the release is unusable: ',
                'Nicht verwendet, da unbrauchbar: '
              )}
              {report.unavailable.map(dictionaryName).join(', ')}
            </p>
          )}
          {!!report.mappings?.used.length && (
            <p>
              {t('Approved mappings used: ', 'Verwendete freigegebene Zuordnungen: ')}
              {report.mappings.used.length}
            </p>
          )}
          {report.findings.length > 0 && (
            <div>
              <h4>{t('To look at', 'Zu prüfen')}</h4>
              {grouped(report.findings).map(([code, items]) => (
                <Group key={code} code={code} items={items} t={t} />
              ))}
            </div>
          )}
          {open > 0 && (
            <div>
              <h4>{t('Could not be decided', 'Nicht entscheidbar')}</h4>
              <p>
                {t(
                  'This is no error. The available sources do not say enough.',
                  'Das ist kein Fehler. Die verfügbaren Quellen sagen dazu nicht genug.'
                )}
              </p>
              {grouped(report.unknowns).map(([code, items]) => (
                <Group key={code} code={code} items={items} t={t} />
              ))}
              {report.stats.omitted > 0 && (
                <p>
                  {t('Not listed, because there are too many: ', 'Nicht aufgeführt, da zu viele: ')}
                  {report.stats.omitted}
                </p>
              )}
            </div>
          )}
        </>
      )}
    </section>
  );
}

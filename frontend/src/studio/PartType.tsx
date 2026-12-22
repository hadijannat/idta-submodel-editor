// SPDX-License-Identifier: MPL-2.0
import { useEffect, useState } from 'react';
import { partType } from './api';
import { buyerFeedback } from './buyerRequest';
import { saveJson } from './downloads';
import { useText } from './locale';
import type { Text } from '../shared/locale';
import { Feedback, Icon, Loading } from './ui';
import type { PartType as Result, PartTypeField, Target } from './types';

interface Props {
  /** The checked file, exactly as it would be downloaded. */
  file: File;
  sha256: string;
  target: Target;
  /** Name for the downloads, without an ending. */
  name: string;
}

const fields: PartTypeField[] = ['globalAssetId', 'manufacturerPartId', 'nameAtManufacturer'];

const titles = (t: Text): Record<PartTypeField, string> => ({
  globalAssetId: t('Product type ID', 'Produkttyp-ID'),
  manufacturerPartId: t('Part number', 'Teilenummer'),
  nameAtManufacturer: t('Name', 'Bezeichnung'),
});

function why(reason: string, t: Text) {
  const known: Record<string, string> = {
    'assetType is missing': t(
      'Missing. Add it under Identifiers.',
      'Fehlt. Unter Kennungen ergänzen.'
    ),
    'globalAssetId is missing': t(
      'Missing. Add the global asset ID under Identifiers.',
      'Fehlt. Die globale Asset-ID unter Kennungen ergänzen.'
    ),
    'assetType is no UUID': t(
      'The product type ID is not a UUID.',
      'Die Produkttyp-ID ist keine UUID.'
    ),
    'globalAssetId is no UUID': t(
      'The global asset ID is not a UUID.',
      'Die globale Asset-ID ist keine UUID.'
    ),
    'assetType is the globalAssetId of the unit': t(
      'The product type ID is the global asset ID of this unit. A type needs its own ID.',
      'Die Produkttyp-ID ist die globale Asset-ID dieser Einheit. Ein Typ braucht eine eigene ID.'
    ),
    'globalAssetId and assetType differ': t(
      'This asset is a type, but its global asset ID and its product type ID differ. Make them equal or empty the product type ID under Identifiers.',
      'Dieses Asset ist ein Typ, aber globale Asset-ID und Produkttyp-ID sind verschieden. Unter Kennungen angleichen oder die Produkttyp-ID leeren.'
    ),
    'wrong kind of field': t(
      'The field in the product cannot hold plain text.',
      'Das Feld im Produkt kann keinen einfachen Text enthalten.'
    ),
    'not stated': t(
      'Missing in the general information of Technical Data 2.0.',
      'Fehlt in den allgemeinen Angaben der Technischen Daten 2.0.'
    ),
    empty: t('The field is empty.', 'Das Feld ist leer.'),
    'stated more than once': t(
      'Stated more than once, so none was chosen.',
      'Mehrfach angegeben, daher wurde keine Angabe gewählt.'
    ),
    'stated more than once in one language': t(
      'Stated more than once in one language.',
      'In einer Sprache mehrfach angegeben.'
    ),
    'more than one general section': t(
      'The product has more than one section with general information.',
      'Das Produkt hat mehrere Abschnitte mit allgemeinen Angaben.'
    ),
  };
  if (reason.startsWith('choose a language')) return t('Choose a language.', 'Sprache wählen.');
  if (reason.startsWith('not stated in '))
    return t('Not stated in this language.', 'In dieser Sprache nicht angegeben.');
  return known[reason] ?? reason;
}

const assetInfo = 'assetAdministrationShells[0].assetInformation.';
/** Elements have names of their own. The identifiers of the asset get those of the editor. */
function called({ path, name }: Result['notCarried'][number], t: Text) {
  if (!path.startsWith(assetInfo)) return name;
  const known: Record<string, string> = {
    globalAssetId: t('Global asset ID', 'Globale Asset-ID'),
    assetType: t('Product type ID', 'Produkttyp-ID'),
    defaultThumbnail: t('Product picture', 'Produktbild'),
  };
  const place = /^specificAssetIds\[(\d+)\]$/.exec(name);
  return place
    ? t('Specific asset ID ', 'Spezifische Asset-ID ') + (Number(place[1]) + 1)
    : (known[name] ?? name);
}

/** The part type of CX-0126 that a checked product yields, and what it leaves out. */
export function PartType({ file, sha256, target, name }: Props) {
  const t = useText();
  const [open, setOpen] = useState(false);
  const [language, setLanguage] = useState('');
  const [run, setRun] = useState(0);
  const [answer, setAnswer] = useState<{ language: string; result: Result }>();
  const [error, setError] = useState('');
  const [saveError, setSaveError] = useState('');
  const result = answer?.result;
  // Until the answer for the chosen language is there, nothing can be saved.
  const busy = !error && answer?.language !== language;

  useEffect(() => {
    if (!open) return;
    const ctrl = new AbortController();
    setError('');
    setSaveError('');
    partType(file, sha256, target, language, ctrl.signal)
      .then((found) => {
        if (!ctrl.signal.aborted) setAnswer({ language, result: found });
      })
      .catch((e) => {
        if (ctrl.signal.aborted) return;
        setAnswer(undefined);
        setError(buyerFeedback(e, t));
      });
    return () => ctrl.abort();
  }, [open, file, sha256, target, language, run, t]);

  const save = (ending: string, data: unknown) => {
    setSaveError('');
    return saveJson(name + ending, data).catch((e: Error) => setSaveError(e.message));
  };
  const title = titles(t);
  return (
    <details className="changes" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>
        <Icon name="right" size={15} />
        {t('Catena-X part type', 'Catena-X-Part-Type')}
      </summary>
      <p>
        {t(
          'A separate small file that says what kind of part this is, after CX-0126. It is no evidence of Catena-X compliance.',
          'Eine eigene kleine Datei nach CX-0126, die sagt, um welche Art Teil es geht. Sie ist kein Nachweis der Catena-X-Konformität.'
        )}
      </p>
      {error && (
        <>
          <Feedback message={error} />
          <button className="button light" onClick={() => setRun(run + 1)}>
            <Icon name="refresh" />
            {t('Try again', 'Erneut versuchen')}
          </button>
        </>
      )}
      {result && result.languages.length > 1 && (
        <label className="field">
          <span>{t('Language of the name', 'Sprache der Bezeichnung')}</span>
          <select value={language} onChange={(e) => setLanguage(e.target.value)}>
            <option value="">{t('Choose', 'Wählen')}</option>
            {result.languages.map((code) => (
              <option key={code}>{code}</option>
            ))}
          </select>
        </label>
      )}
      {/* Always there, so that a screen reader announces the first answer too. */}
      <div aria-live="polite">
        {open && busy && (
          <Loading label={t('Reading the checked file…', 'Geprüfte Datei lesen…')} />
        )}
        {result && !busy && (
          <dl className="facts">
            {fields.map((key) => {
              const missing = result.unresolved.find((u) => u.target === key);
              return (
                <div key={key}>
                  <dt>{title[key]}</dt>
                  <dd>
                    {missing ? (
                      <span className="errorText">{why(missing.reason, t)}</span>
                    ) : (
                      result.values[key]
                    )}
                  </dd>
                </div>
              );
            })}
          </dl>
        )}
      </div>
      {result && (
        <>
          {!busy && (
            <details>
              <summary>
                <Icon name="right" size={15} />
                {result.notCarried.length}{' '}
                {result.notCarried.length === 1
                  ? t('value of the product is left out', 'Angabe des Produkts entfällt')
                  : t('values of the product are left out', 'Angaben des Produkts entfallen')}
              </summary>
              <ul
                className="scrollList leftOut"
                tabIndex={0}
                aria-label={t('Values left out', 'Entfallende Angaben')}
              >
                {result.notCarried.map((item) => (
                  <li key={item.path + (item.language ?? '')}>
                    <span title={item.path}>{called(item, t)}</span>
                    {item.language && ' · ' + item.language}
                  </li>
                ))}
              </ul>
            </details>
          )}
          <div className="actions wrap">
            <button
              className="button light"
              disabled={busy}
              onClick={() => void save('-part-type-mapping.json', result)}
            >
              <Icon name="file" />
              {t('Save mapping', 'Zuordnung speichern')}
            </button>
            <button
              className="button light"
              disabled={busy || !result.payload}
              onClick={() => void save('-part-type.json', result.payload)}
            >
              <Icon name="download" />
              {t('Download part type', 'Part-Type herunterladen')}
            </button>
          </div>
          <Feedback message={saveError} />
        </>
      )}
    </details>
  );
}

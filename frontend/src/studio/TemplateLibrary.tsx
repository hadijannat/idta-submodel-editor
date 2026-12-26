import { useEffect, useMemo, useRef, useState } from 'react';
import { download } from './downloads';
import { size } from './fileData';
import { studioOnly } from './runtime';
import { titles } from './language';
import { useText } from './locale';
import { CheckOriginal, FileMatches } from './OriginalFiles';
import { useFileLookup } from './useFileLookup';
import { operators as operatorLabels } from './buyerRequest';
import { Feedback, FilePicker, Icon } from './ui';
import {
  classicPassed,
  classicUrl,
  compareHub,
  csv,
  findRows,
  identifier,
  indexLibrary,
  findHubRows,
  limited,
  releaseCsv,
  sourceUrl,
  upstream,
  type Coverage,
  type Library,
  type LibraryRow,
  type Status,
} from './libraryIndex';
import type { Catalogue, Code } from './types';
import hub from './idta-hub.json';
import './templateLibrary.css';

export interface LibraryProps {
  catalogue: Catalogue;
  choices: Code[];
  initialQuery: string;
  onBack: () => void;
  onChoose: (code: Code) => void;
}

export default function Browse({
  library,
  catalogue,
  choices,
  initialQuery,
  onBack,
  onChoose,
}: LibraryProps & { library: Library }) {
  const t = useText();
  const index = useMemo(() => indexLibrary(library, catalogue), [library, catalogue]);
  const comparison = useMemo(() => compareHub(hub.rows, index), [index]);
  const lookup = useFileLookup(index);
  const [query, setQuery] = useState(initialQuery);
  const [status, setStatus] = useState<Status>('published');
  const [coverage, setCoverage] = useState<Coverage>('any');
  const [history, setHistory] = useState(false);
  const [website, setWebsite] = useState(false);
  const [relation, setRelation] = useState('');
  const [hubStatus, setHubStatus] = useState('');
  const [details, setDetails] = useState<LibraryRow>();
  const [saveError, setSaveError] = useState(false);
  const search = useRef<HTMLInputElement>(null);
  const returnTo = useRef({ id: '', top: 0 });
  const rows = findRows(index, query, status, coverage, history);
  const webRows = findHubRows(comparison, query).filter(
    (r) => (!hubStatus || r.item.status === hubStatus) && (!relation || r.relation === relation)
  );
  const count = website ? webRows.length : rows.length;
  const resultLabel = website
    ? count === 1
      ? t('website entry', 'Website-Eintrag')
      : t('website entries', 'Website-Einträge')
    : count === 1
      ? t('release', 'Version')
      : t('releases', 'Versionen');
  const guideHints: Partial<Record<Code, string>> = {
    '02006': t('Identity, address and markings', 'Identität, Adresse und Kennzeichnungen'),
    '02003': t('Technical properties', 'Technische Eigenschaften'),
    '02004': t('Documents and versions', 'Dokumente und Versionen'),
    '02034': t('8 material fields', '8 Materialfelder'),
    '02066': t('19 process variables', '19 Prozessvariablen'),
  };
  const relations: Record<string, string> = {
    matched: t('Same release line', 'Gleiche Versionsreihe'),
    identifier: t('Different identifier', 'Abweichende Kennung'),
    status: t('Different status', 'Abweichender Status'),
    unmatched: t('No exact match', 'Keine genaue Entsprechung'),
  };
  const labels: Record<string, string> = {
    Published: t('Published', 'Veröffentlicht'),
    Deprecated: t('Deprecated', 'Abgekündigt'),
    'In Development': t('In development', 'In Entwicklung'),
    'In Review': t('In review', 'In Prüfung'),
    'Proposal submitted': t('Proposal submitted', 'Vorschlag eingereicht'),
    'No status shown': t('Unspecified', 'Keine Angabe'),
  };
  function reset() {
    lookup.clear();
    setQuery('');
    setStatus('published');
    setCoverage('any');
    setHistory(false);
    setRelation('');
    setHubStatus('');
    setSaveError(false);
    search.current?.focus();
  }
  useEffect(() => {
    if (details) return;
    const { id, top } = returnTo.current;
    const node = (id ? document.getElementById(id) : null) || search.current;
    const modal = node?.closest('dialog');
    if (modal) modal.scrollTop = top;
    node?.focus({ preventScroll: true });
  }, [details]);
  function show(row: LibraryRow, button: HTMLButtonElement) {
    returnTo.current = { id: button.id, top: button.closest('dialog')?.scrollTop ?? 0 };
    setDetails(row);
  }
  async function save() {
    const content = website
      ? csv([
          [
            'Identifier',
            'Website title',
            'Website version',
            'Website status',
            'Comparison',
            'Repository release',
          ],
          ...webRows.map(({ item, row, relation }) => [
            identifier(item.number),
            item.title,
            'v' + item.version,
            item.status,
            relation,
            row ? sourceUrl(library.commit, row.release.path, 'tree') : '',
          ]),
        ])
      : releaseCsv(rows, library.commit);
    const ok = await download(
      website ? 'IDTA-comparison.csv' : 'IDTA-catalogue.csv',
      content,
      'text/csv;charset=utf-8'
    ).catch(() => false);
    setSaveError(!ok);
  }
  if (details)
    return (
      <Details
        row={details}
        catalogue={catalogue}
        choices={choices}
        onChoose={onChoose}
        versions={index.find((group) => group.includes(details))!}
        commit={library.commit}
        onSelect={setDetails}
        onBack={() => setDetails(undefined)}
      />
    );

  return (
    <div className="libraryBrowse">
      <div className="librarySwitch">
        <button type="button" className="textButton" onClick={onBack}>
          <Icon name="back" size={16} />
          {t('Guided templates', 'Geführte Vorlagen')}
        </button>
        <div className="libraryModes">
          <button type="button" aria-pressed={!website} onClick={() => setWebsite(false)}>
            {t('Releases', 'Versionen')}
          </button>
          <button type="button" aria-pressed={website} onClick={() => setWebsite(true)}>
            {t('Compare IDTA website', 'IDTA-Website vergleichen')}
          </button>
        </div>
      </div>
      <div className="libraryFilters">
        <label className="field">
          <span>{t('Search templates', 'Vorlagen suchen')}</span>
          <span className="search">
            <Icon name="search" size={17} />
            <input
              ref={search}
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={
                website
                  ? t('Number, title or version', 'Nummer, Titel oder Version')
                  : t('02017@1.2.2, title, field or file', '02017@1.2.2, Titel, Feld oder Datei')
              }
            />
          </span>
        </label>
        <label className="field">
          <span>{t('Status', 'Status')}</span>
          {website ? (
            <select value={hubStatus} onChange={(e) => setHubStatus(e.target.value)}>
              <option value="">{t('All statuses', 'Alle Status')}</option>
              {Array.from(new Set(hub.rows.map((x) => x.status))).map((s) => (
                <option value={s} key={s}>
                  {labels[s] || s}
                </option>
              ))}
            </select>
          ) : (
            <select value={status} onChange={(e) => setStatus(e.target.value as Status)}>
              <option value="all">{t('All statuses', 'Alle Status')}</option>
              <option value="published">{labels.Published}</option>
              <option value="deprecated">{labels.Deprecated}</option>
            </select>
          )}
        </label>
        <label className="field">
          <span>{website ? t('Comparison', 'Vergleich') : t('Coverage', 'Unterstützung')}</span>
          {website ? (
            <select value={relation} onChange={(e) => setRelation(e.target.value)}>
              <option value="">{t('All results', 'Alle Ergebnisse')}</option>
              {Object.entries(relations).map(([v, label]) => (
                <option key={v} value={v}>
                  {label}
                </option>
              ))}
            </select>
          ) : (
            <select value={coverage} onChange={(e) => setCoverage(e.target.value as Coverage)}>
              <option value="any">{t('All results', 'Alle Ergebnisse')}</option>
              <option value="guided">{t('Guided in Studio', 'Geführt in Studio')}</option>
              <option value="limits">
                {t('Buyer fields with limits', 'Kundenfelder mit Einschränkungen')}
              </option>
              <option value="inspect">{t('Opens in Studio', 'In Studio lesbar')}</option>
              <option value="blocked">
                {t('Cannot open in Studio', 'In Studio nicht lesbar')}
              </option>
              <option value="classic">
                {t('Classic checks passed', 'Editor-Prüfungen bestanden')}
              </option>
              <option value="attention">{t('Classic needs review', 'Editor prüfen')}</option>
              <option value="zip">{t('Buyer ZIP reopened', 'Kunden-ZIP gelesen')}</option>
              <option value="both">
                {t('Classic and ZIP passed', 'Editor und ZIP bestanden')}
              </option>
            </select>
          )}
        </label>
      </div>
      <div className="libraryToolbar">
        <strong role="status">
          {count} {resultLabel}
        </strong>
        {!website && coverage !== 'guided' && coverage !== 'limits' && (
          <label className="check">
            <input
              type="checkbox"
              checked={history}
              onChange={(e) => setHistory(e.target.checked)}
            />
            {t('Include older patches', 'Frühere Patches anzeigen')}
          </label>
        )}
        <button type="button" className="textButton" onClick={reset}>
          {t('Reset', 'Zurücksetzen')}
        </button>
        {!website && (
          <FilePicker
            id="identify-template"
            label={t('Find by local file', 'Mit lokaler Datei suchen')}
            accept=".json,.aasx"
            icon="search"
            className="textButton"
            disabled={lookup.busy}
            onFiles={lookup.identify}
          />
        )}
        <button type="button" className="textButton libraryCsv" disabled={!count} onClick={save}>
          <Icon name="download" size={15} />
          {t('Save CSV', 'CSV speichern')}
        </button>
      </div>
      {!website && <FileMatches lookup={lookup} onOpen={show} />}
      {saveError && <Feedback message={t('CSV was not saved.', 'CSV wurde nicht gespeichert.')} />}
      {website ? (
        <p className="libraryNote">
          <a href={hub.url} target="_blank" rel="noreferrer">
            IDTA Content Hub
          </a>{' '}
          · {hub.retrieved} ·{' '}
          {t(
            'Compared by number and major/minor version. Website status may differ from GitHub.',
            'Nach Kennung und Haupt-/Nebenversion verglichen. Der Status kann von GitHub abweichen.'
          )}
        </p>
      ) : (
        <details className="libraryNote">
          <summary>{t('How to read these checks', 'Was die Prüfungen bedeuten')}</summary>
          <p>
            {t(
              'Find by local file checks all releases on this device without uploading anything. Guided templates use the exact bundled source. Buyer fields with limits lists guided releases where a position cannot be required in a buyer request, or where the figures cannot be shown. Inspection means Studio opened at least one original file without sample data. Each classic test uses synthetic inputs. The buyer ZIP test starts from that classic export and requires an independent read. Check your own product before delivery.',
              'Die Dateisuche prüft alle Versionen auf diesem Gerät ohne Upload. Geführte Vorlagen verwenden die mitgelieferte Originaldatei. Kundenfelder mit Einschränkungen zeigt geführte Versionen, in denen eine Position nicht in einer Kundenanfrage gefordert werden kann oder für die keine Zahlen vorliegen. Lesbar bedeutet, dass Studio mindestens eine Vorlage ohne Beispieldateien öffnen konnte. Der Editor-Test nutzt synthetische Eingaben. Der ZIP-Test verwendet den Editor-Export und erfordert unabhängiges Einlesen. Prüfen Sie vor der Übergabe Ihr eigenes Produkt.'
            )}
          </p>
          <a href={upstream + '/tree/' + library.commit} target="_blank" rel="noreferrer">
            admin-shell-io/submodel-templates · {library.commit.slice(0, 9)}
          </a>{' '}
          ·{' '}
          <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noreferrer">
            CC BY 4.0
          </a>
        </details>
      )}
      {!count && (
        <div className="libraryEmpty">
          <Icon name="search" size={24} />
          <strong>{t('No matching templates', 'Keine passenden Vorlagen')}</strong>
          <span>
            {t(
              'Try a different number or include older releases.',
              'Andere Nummer oder frühere Versionen suchen.'
            )}
          </span>
          <button type="button" className="button light" onClick={reset}>
            {t('Clear filters', 'Filter löschen')}
          </button>
        </div>
      )}
      {count > 0 && (
        <div
          className="libraryResults"
          role="list"
          aria-label={t('Matching templates', 'Passende Vorlagen')}
        >
          {website
            ? webRows.map(({ item, row, relation }, i) => (
                <div role="listitem" key={i} className="libraryWebRow">
                  <div>
                    <small>
                      {identifier(item.number)} · v{item.version} · {labels[item.status]}
                    </small>
                    <strong>{item.title}</strong>
                  </div>
                  <div>
                    <span>{relations[relation]}</span>
                    {row && (
                      <button
                        type="button"
                        className="textButton"
                        id={'hub-' + i}
                        onClick={(e) => show(row, e.currentTarget)}
                      >
                        {identifier(row.entry.number)} · v{row.release.version}{' '}
                        <Icon name="right" size={14} />
                      </button>
                    )}
                  </div>
                </div>
              ))
            : rows.map((row, i) => {
                const { entry, release, guided, formats, current } = row;
                const unavailable = row.requestFields.reduce(
                  (sum, { support }) => sum + (support?.excluded.length ?? 0),
                  0
                );
                return (
                  <div role="listitem" key={release.path}>
                    <button
                      type="button"
                      className="libraryRow"
                      id={'release-' + i}
                      onClick={(e) => show(row, e.currentTarget)}
                    >
                      <span className="libraryName">
                        <small>
                          {identifier(entry.number)} · v{release.version}
                          {!current && ' · ' + t('Earlier patch', 'Früherer Patch')}
                          {entry.status === 'deprecated' && ' · ' + labels.Deprecated}
                        </small>
                        <strong>{entry.title}</strong>
                      </span>
                      <span className="libraryMode">
                        <span
                          className={
                            'libraryTag ' + (guided ? 'guided' : formats.length ? '' : 'caution')
                          }
                        >
                          {guided ? (
                            <>
                              <Icon name="layers" size={14} />
                              {t('Guided in Studio', 'Geführt in Studio')}
                            </>
                          ) : formats.length ? (
                            t('Inspect', 'Öffnen') + ' · ' + formats.join(' + ')
                          ) : (
                            t('Source only', 'Nur Quelle')
                          )}
                        </span>
                        {limited(row) && (
                          <span className="libraryTag caution">
                            {row.requestFields.some(({ support }) => !support)
                              ? t(
                                  'Buyer field figures unavailable',
                                  'Zahlen zu Kundenfeldern nicht verfügbar'
                                )
                              : unavailable === 1
                                ? t('1 buyer field unavailable', '1 Kundenfeld nicht verfügbar')
                                : t(
                                    unavailable + ' buyer fields unavailable',
                                    unavailable + ' Kundenfelder nicht verfügbar'
                                  )}
                          </span>
                        )}
                        {guided && !['classic', 'attention', 'zip', 'both'].includes(coverage) ? (
                          <small>
                            {guideHints[guided] ??
                              t(titles(catalogue[guided])[0], titles(catalogue[guided])[1])}
                          </small>
                        ) : (
                          <small>
                            {classicPassed(release)
                              ? t('Classic sample passed', 'Editor-Beispiel bestanden')
                              : t('Check classic sample', 'Editor-Beispiel prüfen')}{' '}
                            ·{' '}
                            {release.checks.transfer === 'reopened'
                              ? t('ZIP reopened', 'ZIP gelesen')
                              : release.checks.transfer === 'blocked'
                                ? t('ZIP blocked', 'ZIP blockiert')
                                : t('ZIP not tested', 'ZIP ungeprüft')}
                          </small>
                        )}
                      </span>
                      <Icon name="right" size={17} />
                    </button>
                  </div>
                );
              })}
        </div>
      )}
    </div>
  );
}

function Details({
  row,
  versions,
  commit,
  catalogue,
  choices,
  onBack,
  onChoose,
  onSelect,
}: {
  row: LibraryRow;
  versions: LibraryRow[];
  commit: string;
  catalogue: Catalogue;
  choices: Code[];
  onBack: () => void;
  onChoose: (code: Code) => void;
  onSelect: (row: LibraryRow) => void;
}) {
  const t = useText();
  const { entry, release, guided, formats, secondary, requestFields } = row;
  // A map, so that a reason named like something every object has is not taken for a known one.
  const reasons = new Map([
    [
      'conflictingType',
      t(
        'The published template gives this position two conflicting types, so no rule can be written for it.',
        'Die veröffentlichte Vorlage gibt dieser Position zwei widersprüchliche Typen. Dafür kann keine Regel geschrieben werden.'
      ),
    ],
  ]);
  const c = release.checks;
  const guide = guided && catalogue[guided];
  const notes = guide && 'key' in guide && guide.notes;
  const blockers: Record<string, string> = {
    identity: t('Product identifiers', 'Produktkennungen'),
    template: t('Template requirements', 'Vorlagenanforderungen'),
    buyer: t('Independent reader agreement', 'Übereinstimmung beim unabhängigen Einlesen'),
    model: t('AAS model', 'AAS-Modell'),
    files: t('Attachments', 'Dateianhänge'),
    package: t('Packaging or reopening', 'Verpacken oder erneutes Öffnen'),
  };
  const pin = versions.find((v) => v.guided);
  const back = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const modal = back.current?.closest('dialog');
    if (modal) modal.scrollTop = 0;
    back.current?.focus({ preventScroll: true });
  }, []);
  const checks: [string, boolean | undefined][] = [
    [t('Template read', 'Vorlage eingelesen'), c.schema],
    [t('Template round trip', 'Vorlagenvergleich'), c.schema ? c.preserved : undefined],
    [t('Classic export', 'Editor-Export'), c.schema ? c.exported : undefined],
    [
      t('Same idShort on upload', 'Gleicher idShort beim Upload'),
      c.exported ? c.reopened : undefined,
    ],
    [t('Strict BaSyx read', 'Strenges BaSyx-Einlesen'), c.exported ? c.reader : undefined],
    [t('Instance checks', 'Instanzprüfungen'), c.reader ? c.instance : undefined],
    [t('AAS 3.1 model', 'AAS-3.1-Modell'), c.exported ? c.model : undefined],
    [
      t('Buyer ZIP reopened', 'Kunden-ZIP gelesen'),
      c.transfer === 'ineligible' ? undefined : c.transfer === 'reopened',
    ],
  ];
  return (
    <div className="libraryDetails">
      <div className="librarySwitch">
        <button type="button" ref={back} className="textButton" onClick={onBack}>
          <Icon name="back" size={16} />
          {t('Back to results', 'Zurück zu den Ergebnissen')}
        </button>
        <label className="versionPicker">
          {t('Release', 'Version')}
          <select
            value={release.version}
            onChange={(e) => onSelect(versions.find((v) => v.release.version === e.target.value)!)}
          >
            {versions.map((v) => (
              <option key={v.release.version} value={v.release.version}>
                v{v.release.version}
                {v.guided ? ' · ' + t('Guided', 'Geführt') : ''}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div>
        <div className="overline">
          {identifier(entry.number)} ·{' '}
          {entry.status === 'published'
            ? t('Published', 'Veröffentlicht')
            : t('Deprecated', 'Abgekündigt')}{' '}
          · v{release.version}
        </div>
        <h3>{entry.title}</h3>
        {c.idShort && <div className="libraryId">{c.idShort}</div>}
        {c.semanticId && (
          <div className="libraryId">
            {t('Semantic ID', 'Semantische ID')} · {c.semanticId}
          </div>
        )}
      </div>
      <div className="libraryStart">
        <div className="row gap-sm wrap">
          {[guided, secondary].map(
            (code) =>
              code && (
                <button
                  key={code}
                  className="button teal"
                  type="button"
                  disabled={!choices.includes(code)}
                  onClick={() => onChoose(code)}
                >
                  <Icon name="layers" size={17} />
                  {secondary && t(titles(catalogue[code])[0], titles(catalogue[code])[1])}
                  {choices.includes(code)
                    ? !secondary && t('Use guided template', 'Geführte Vorlage verwenden')
                    : (secondary ? ' · ' : '') + t('Already in product', 'Bereits im Produkt')}
                </button>
              )
          )}
          {!guided && pin && (
            <button type="button" className="button teal" onClick={() => onSelect(pin)}>
              {t('View guided v', 'Geführte Version anzeigen · v') + pin.release.version}
            </button>
          )}
          {!studioOnly && c.schema && (
            <a
              className="button light"
              href={classicUrl(entry, release)}
              target="_blank"
              rel="noreferrer"
            >
              {t('Open in classic editor', 'Im klassischen Editor öffnen')}
              <Icon name="external" size={15} />
            </a>
          )}
          {release.pdf && (
            <a
              className="textButton"
              href={sourceUrl(commit, release.pdf)}
              target="_blank"
              rel="noreferrer"
            >
              {t('Specification PDF', 'Spezifikation (PDF)')}
              <Icon name="external" size={14} />
            </a>
          )}
        </div>
        <p>
          {guided
            ? t(
                'Creates a new instance from the bundled release. Your product values stay blank until you enter them.',
                'Erstellt eine Instanz aus der mitgelieferten Version. Produktwerte bleiben bis zur Eingabe leer.'
              )
            : formats.length
              ? t(
                  'Download an original listed below and use Open file in Studio to inspect it.',
                  'Eine unten aufgeführte Originaldatei herunterladen und in Studio über „Datei öffnen“ prüfen.'
                )
              : t(
                  'Studio could not read an original template for this release. Review the upstream source.',
                  'Studio konnte für diese Version keine Originalvorlage lesen. Bitte die Quelle prüfen.'
                )}
        </p>
        {notes && <Feedback kind="hint" message={t(...notes)} />}
      </div>
      {requestFields.length > 0 && (
        <section aria-labelledby="request-fields">
          <h4 id="request-fields">{t('Fields for buyer requests', 'Felder für Kundenanfragen')}</h4>
          <p>
            {t(
              'This counts the positions of this exact release and how many of them a buyer request can require. The figures are built into this version of Studio and need no connection.',
              'Gezählt werden die Positionen genau dieser Version und wie viele davon eine Kundenanfrage fordern kann. Die Zahlen sind in dieser Studio-Version enthalten und benötigen keine Verbindung.'
            )}
          </p>
          {requestFields.map(({ code, support }) => (
            <div
              key={code}
              className="librarySupport"
              role="group"
              aria-label={t(titles(catalogue[code])[0], titles(catalogue[code])[1])}
            >
              {requestFields.length > 1 && (
                <strong>{t(titles(catalogue[code])[0], titles(catalogue[code])[1])}</strong>
              )}
              {support ? (
                <>
                  <dl className="libraryChecks">
                    <div>
                      <dt>{t('Positions in this release', 'Positionen in dieser Version')}</dt>
                      <dd>{support.fields}</dd>
                    </div>
                    <div>
                      <dt>{t('Can be required', 'Können gefordert werden')}</dt>
                      <dd>{support.usable}</dd>
                    </div>
                    <div>
                      <dt>{t('Cannot be required', 'Können nicht gefordert werden')}</dt>
                      <dd className={support.excluded.length ? 'needsCheck' : ''}>
                        {support.excluded.length}
                      </dd>
                    </div>
                  </dl>
                  {support.operators.length > 0 && (
                    <>
                      <h5>
                        {t(
                          'Checks a request can ask for',
                          'Prüfungen, die eine Anfrage verlangen kann'
                        )}
                      </h5>
                      <ul className="libraryOperators">
                        {support.operators.map(([name, n]) => (
                          <li key={name}>
                            {t(operatorLabels[name][0], operatorLabels[name][1])} ·{' '}
                            {n === 1
                              ? t('1 position', '1 Position')
                              : n + ' ' + t('positions', 'Positionen')}
                          </li>
                        ))}
                      </ul>
                    </>
                  )}
                  {support.excluded.length > 0 && (
                    <>
                      <h5>
                        {t(
                          'Positions that cannot be required',
                          'Positionen, die nicht gefordert werden können'
                        )}
                      </h5>
                      <ul className="libraryExcluded">
                        {support.excluded.map(({ field, reason }) => (
                          <li key={field}>
                            <code>{field}</code>
                            <span>
                              {reasons.get(reason) ??
                                t('Reason code', 'Grund-Code') + ' · ' + reason}
                            </span>
                          </li>
                        ))}
                      </ul>
                    </>
                  )}
                </>
              ) : (
                <p className="needsCheck">
                  {t(
                    'The figures for this release do not match this version of Studio and are not shown. The buyer request designer lists the fields the server offers.',
                    'Die Zahlen für diese Version passen nicht zu dieser Studio-Version und werden nicht angezeigt. Die Felder des Servers stehen unter „Anforderungen gestalten“.'
                  )}
                </p>
              )}
            </div>
          ))}
          <dl className="libraryNote libraryMeaning">
            <div>
              <dt>{t('Guided', 'Geführt')}</dt>
              <dd>
                {t(
                  'Studio has a form for this exact release.',
                  'Studio hat ein Formular für genau diese Version.'
                )}
              </dd>
            </div>
            <div>
              <dt>{t('Field support', 'Feldunterstützung')}</dt>
              <dd>
                {t(
                  'The positions counted above and the checks a buyer request can ask for.',
                  'Die oben gezählten Positionen und die Prüfungen, die eine Kundenanfrage verlangen kann.'
                )}
              </dd>
            </div>
            <div>
              <dt>{t('Conformance', 'Konformität')}</dt>
              <dd>
                {t(
                  'Whether one product meets the template and a request. Studio checks each product, and the check on the server decides.',
                  'Ob ein Produkt die Vorlage und eine Anfrage erfüllt. Studio prüft jedes Produkt; maßgeblich ist die Prüfung auf dem Server.'
                )}
              </dd>
            </div>
            <div>
              <dt>{t('Acceptance by a receiver', 'Annahme beim Empfänger')}</dt>
              <dd>
                {t(
                  'Whether another system takes the package. Only that system can show it. Nothing on this page tests it.',
                  'Ob ein anderes System das Paket annimmt. Das kann nur dieses System zeigen. Diese Seite prüft es nicht.'
                )}
              </dd>
            </div>
          </dl>
        </section>
      )}
      <section>
        <h4>{t('Synthetic example checks', 'Prüfungen mit Beispieldaten')}</h4>
        <p>
          {t(
            'This test uses the unchanged classic export, including any inherited identifiers. Studio creates new identifiers for a guided product and checks it separately.',
            'Dieser Test nutzt den unveränderten Editor-Export mit übernommenen Kennungen. Studio erzeugt neue Kennungen für geführte Produkte und prüft sie separat.'
          )}
        </p>
        <div className="libraryChecks">
          {checks.map(([name, ok]) => (
            <div key={name}>
              <span>{name}</span>
              <strong className={ok === false ? 'needsCheck' : ''}>
                {ok === undefined
                  ? t('Not run', 'Nicht geprüft')
                  : ok
                    ? t('Passed', 'Bestanden')
                    : t('Check', 'Prüfen')}
              </strong>
            </div>
          ))}
        </div>
        {!!c.readWarnings && (
          <p className="needsCheck">
            {t('Template read warnings', 'Warnungen beim Einlesen der Vorlage')} · {c.readWarnings}
          </p>
        )}
        {!!c.blockers?.length && (
          <p className="needsCheck">
            {t('Classic sample ZIP blocked by', 'Beispiel-ZIP blockiert durch')} ·{' '}
            {c.blockers.map((key) => blockers[key] || key).join(' · ')}
          </p>
        )}
      </section>
      {!!c.fields?.length && (
        <details className="libraryFields">
          <summary>
            {t('Top-level fields', 'Felder der obersten Ebene')} · {c.fields.length}
          </summary>
          <div className="row wrap gap-xs">
            {c.fields.map((field, i) => (
              <code key={i}>{field}</code>
            ))}
          </div>
        </details>
      )}
      <section>
        <h4>{t('Original files', 'Originaldateien')}</h4>
        <p>
          {t(
            'Opening a file checks readability. The file may still contain model or template issues.',
            'Eine lesbare Datei kann weiterhin Modell- oder Vorlagenfehler enthalten.'
          )}
        </p>
        <CheckOriginal key={release.path} files={release.files} />
        {release.files.map((f) => (
          <div className="libraryFile" key={f.name}>
            <a
              href={sourceUrl(commit, release.path + '/' + f.name)}
              target="_blank"
              rel="noreferrer"
            >
              {f.name} <Icon name="external" size={13} />
            </a>
            <small>
              {size(f.bytes)} ·{' '}
              {f.opens
                ? t('Opens in Studio', 'In Studio lesbar')
                : t('Cannot open in Studio', 'In Studio nicht lesbar')}
              {f.sample && ' · ' + t('Sample', 'Beispiel')}
              {f.name === release.primary && ' · ' + t('Classic source', 'Editor-Quelle')}
              {guided &&
                catalogue[guided].sha256 === f.sha256 &&
                ' · ' + t('Guided source bytes', 'Geführte Quelldaten')}
            </small>
            <div className="libraryId">SHA-256 · {f.sha256}</div>
          </div>
        ))}
        <a
          className="textButton"
          href={sourceUrl(commit, release.path, 'tree')}
          target="_blank"
          rel="noreferrer"
        >
          GitHub · {commit.slice(0, 9)} <Icon name="external" size={14} />
        </a>
      </section>
    </div>
  );
}

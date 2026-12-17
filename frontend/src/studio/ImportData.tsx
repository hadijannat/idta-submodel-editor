import BuyerSummary from './BuyerSummary';
import { useContext, useMemo, useRef, useState } from 'react';
import { attachment, upload, type Separator } from './api';
import { download, saveJson } from './downloads';
import { exampleFile } from './http';
import { columns, guess, proposeUpdate, toDrafts } from './catalogue';
import { indexIdentities, quickIssues } from './productChecks';
import { label } from './language';
import { Language, useText } from './locale';
import { assureField, diff, examples, lookup, nameplate, setText, snapshot, textOf } from './model';
import { ChangeList } from './ChangeList';
import { Drop, Feedback, FilePicker, Icon, Loading, Modal } from './ui';
import type {
  Buyer,
  Catalogue,
  Draft,
  FilePart,
  Mapping,
  Mutate,
  Preferences,
  Sheet,
  TextSource,
} from './types';

// At most 60 headings of 4,000 code points. A JSON escape takes up to
// six bytes, with room for the name, mapping keys and indentation.
const mappingByteLimit = 60 * 4000 * 6 + 16 * 1024;

interface Props {
  catalogue: Catalogue;
  drafts: Draft[];
  prefs: Preferences;
  close: () => void;
  apply: (rows: Draft[], mapping?: Preferences['mappings'][number]) => Promise<void>;
}

export default function ImportData({ catalogue, drafts, prefs, close, apply }: Props) {
  const t = useText();
  const [sheet, setSheet] = useState<Sheet>();
  const latest = useRef(0);
  const [csv, setCsv] = useState<File>();
  const [separatorChoice, setSeparatorChoice] = useState<Separator>();
  const [committing, setCommitting] = useState(false);
  const [sourceName, setSourceName] = useState('');
  const [mapping, setMapping] = useState<Mapping>({});
  const [mapName, setMapName] = useState('');
  const [buyer, setBuyer] = useState<Buyer | null>(null);
  const [files, setFiles] = useState<FilePart[]>([]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState(false);
  const [examplesOnly, setExamplesOnly] = useState(false);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [keep, setKeep] = useState(false);
  const buyers = [...examples, ...prefs.buyers];
  const incoming = useMemo(
    () =>
      !preview || !sheet
        ? []
        : toDrafts(catalogue, sheet, mapping, files, sourceName, buyer).map((d) => ({
            ...d,
            example: examplesOnly,
          })),
    [preview, sheet, buyer, mapping, files, sourceName, catalogue, examplesOnly]
  );
  const proposals = useMemo(() => {
    if (!incoming.length || examplesOnly) return [];
    const existing = indexIdentities(drafts);
    const imported = indexIdentities(incoming);
    const byId = new Map(drafts.map((draft) => [draft.id, draft]));
    return incoming.map((d) => {
      const update = proposeUpdate(catalogue, d, existing, imported, mapping);
      if (!update) return;
      const original = byId.get(update.id)!;
      const changes = diff(snapshot(original), snapshot(update));
      if (original.label !== update.label)
        changes.unshift({
          key: t('Draft label', 'Entwurfsname'),
          from: original.label,
          to: update.label,
        });
      return { update, original, changes };
    });
  }, [incoming, drafts, catalogue, mapping, examplesOnly, t]);
  const products = useMemo(
    () =>
      incoming.map((item, i) =>
        selected.has(item.id) && proposals[i] ? proposals[i].update : item
      ),
    [incoming, proposals, selected]
  );
  const scan = useMemo(() => {
    if (!products.length) return [];
    const replacing = new Set(products.map((d) => d.id));
    const all = [...products, ...drafts.filter((d) => !replacing.has(d.id))];
    const owners = indexIdentities(all);
    return products.map((d) => quickIssues(d, owners, catalogue));
  }, [products, drafts, catalogue]);
  const ready = scan.filter((issues) => !issues.length).length;
  async function load(input?: File, separator?: Separator) {
    const generation = ++latest.current;
    const example = !input;
    setBusy(true);
    setError('');
    if (!separator) setFiles([]);
    setCsv(input && /\.csv$/i.test(input.name) ? input : undefined);
    setSeparatorChoice(separator);
    try {
      const file = input ?? (await exampleFile('example-catalogue.csv'));
      if (generation !== latest.current) return;
      if (!/\.(csv|xlsx)$/i.test(file.name))
        throw new Error(
          t('Choose a CSV or XLSX spreadsheet.', 'CSV- oder XLSX-Tabelle auswählen.')
        );
      const data = await upload(file, 'source', separator);
      if (generation !== latest.current) return;
      if (!('columns' in data) || !Array.isArray(data.columns) || !Array.isArray(data.rows))
        throw new Error('Choose a CSV or XLSX spreadsheet.');
      setExamplesOnly(example);
      const saved = prefs.mappings.find(
        (m) => JSON.stringify(m.columns) === JSON.stringify(data.columns)
      );
      setSheet(data);
      setMapping(saved?.mapping ?? guess(data.columns));
      setSourceName(file.name);
      setMapName(saved?.name ?? file.name.replace(/\.[^.]+$/, '').slice(0, 100));
      setKeep(false);
      if (example) {
        const samples = await Promise.all(
          ['company-logo.svg', 'test-marking.svg'].map(async (name) =>
            attachment(await exampleFile(name))
          )
        );
        if (generation === latest.current) setFiles(samples);
      }
    } catch (e) {
      if (generation !== latest.current) return;
      setSheet(undefined);
      setError((e as Error).message);
    } finally {
      if (generation === latest.current) setBusy(false);
    }
  }
  async function addParts(items: File[]) {
    if (items.length > 30) {
      setError(t('Choose up to 30 files at once.', 'Höchstens 30 Dateien auf einmal.'));
      return;
    }
    // Keep the staging area within the same encoded-file budget as a
    // review. A file shared by many products is staged and saved only once.
    const encoded =
      files.reduce((total, f) => total + f.data.length, 0) +
      items.reduce((total, f) => total + 4 * Math.ceil(f.size / 3), 0);
    if (encoded > 36 * 1024 * 1024) {
      setError(
        t(
          'These files exceed the 36 MiB import limit. Import smaller groups of files.',
          'Diese Dateien überschreiten das Importlimit von 36 MiB. Kleinere Dateigruppen importieren.'
        )
      );
      return;
    }
    setBusy(true);
    setError('');
    try {
      const buffer: FilePart[] = [];
      for (const file of items) buffer.push(await attachment(file));
      const combined = [...files, ...buffer];
      if (new Set(combined.map((item) => item.path.toLowerCase())).size !== combined.length)
        throw new Error(
          t(
            'Two files share a name. Remove the previous file first.',
            'Doppelter Dateiname. Vorherige Datei entfernen.'
          )
        );
      setFiles(combined);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  function showPreview() {
    const assigned = Object.values(mapping);
    if (!assigned.length) {
      setError(t('Map at least one source column.', 'Mindestens eine Spalte zuordnen.'));
      return;
    }
    if (new Set(assigned).size !== assigned.length) {
      setError(t('Use each source column only once.', 'Jede Spalte nur einmal verwenden.'));
      return;
    }
    if (keep && (!mapName.trim() || prefs.mappings.some((m) => m.name === mapName.trim()))) {
      setError(t('Choose an unused mapping name.', 'Freien Namen für die Zuordnung wählen.'));
      return;
    }
    setSelected(new Set());
    setError('');
    setPreview(true);
  }
  async function loadMapping(file: File) {
    if (busy) return;
    const generation = latest.current;
    setBusy(true);
    try {
      if (!sheet || file.size > mappingByteLimit) throw new Error();
      const m = JSON.parse(await file.text());
      if (generation !== latest.current) return;
      if (
        !m ||
        typeof m.name !== 'string' ||
        !m.mapping ||
        typeof m.mapping !== 'object' ||
        Array.isArray(m.mapping) ||
        !m.columns ||
        JSON.stringify(m.columns) !== JSON.stringify(sheet.columns) ||
        !Object.entries(m.mapping).every(
          ([key, v]) =>
            columns.some((col) => col[0] === key) &&
            typeof v === 'number' &&
            Number.isInteger(v) &&
            v >= 0 &&
            v < sheet.columns.length
        )
      )
        throw new Error();
      setMapping(m.mapping);
      setMapName(m.name.slice(0, 100));
      setError('');
    } catch {
      if (generation !== latest.current) return;
      setError(
        t(
          'This mapping does not match the sheet headings.',
          'Zuordnung passt nicht zu den Spaltenüberschriften.'
        )
      );
    } finally {
      if (generation === latest.current) setBusy(false);
    }
  }
  const separators = csv && (
    <div className="row wrap">
      <strong>{t('CSV separator', 'CSV-Trennzeichen')}</strong>
      {(['comma', 'semicolon', 'tab'] as const).map((sep) => (
        <button
          key={sep}
          className={separatorChoice === sep ? 'button teal' : 'button light'}
          disabled={busy}
          aria-pressed={separatorChoice === sep}
          onClick={() => void load(csv, sep)}
        >
          {sep === 'comma'
            ? t('Comma', 'Komma')
            : sep === 'semicolon'
              ? t('Semicolon', 'Semikolon')
              : t('Tab', 'Tabulator')}
        </button>
      ))}
    </div>
  );
  async function commit() {
    if (committing || !sheet) return;
    setCommitting(true);
    setError('');
    try {
      await apply(
        products,
        keep ? { name: mapName.trim(), mapping, columns: sheet.columns } : undefined
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setCommitting(false);
    }
  }
  return (
    <Modal
      title={
        preview
          ? t('Review imported products', 'Importierte Produkte prüfen')
          : sheet
            ? t('Map your columns', 'Spalten zuordnen')
            : t('Import a catalogue', 'Katalog importieren')
      }
      eyebrow={sheet ? sourceName : 'IDTA 02006 · v4.0'}
      onClose={() => {
        if (!committing) close();
      }}
      wide={!!sheet}
    >
      {!sheet ? (
        <>
          <p className="intro">
            {t(
              'Create one Digital Nameplate per row. Review the column mapping and product IDs before saving any drafts.',
              'Pro Zeile ein digitales Typenschild. Vor dem Speichern Spalten und IDs prüfen.'
            )}
          </p>
          <Drop onFiles={(files) => void load(files[0])}>
            <div className="uploadZone">
              <Icon name="table" size={32} />
              <h3>{t('Drop your spreadsheet here', 'Tabelle hier ablegen')}</h3>
              <p>CSV · XLSX · {t('up to 100 rows', 'bis zu 100 Zeilen')}</p>
              <FilePicker
                disabled={busy}
                label={t('Choose spreadsheet', 'Tabelle auswählen')}
                accept=".csv,.xlsx"
                onFiles={(files) => void load(files[0])}
              />
            </div>
          </Drop>
          {separators}
          <div className="row wrap spread">
            <button className="textButton" disabled={busy} onClick={() => void load()}>
              {t('Try two example rows', 'Zwei Beispielzeilen testen')}
              <Icon name="arrow" size={15} />
            </button>
            <button
              className="textButton"
              onClick={() =>
                void exampleFile('example-catalogue.csv')
                  .then((file) => download(file.name, file, 'text/csv'))
                  .catch((e) => setError(e.message))
              }
            >
              <Icon name="download" size={15} />
              {t('Example CSV', 'Beispiel-CSV')}
            </button>
          </div>
        </>
      ) : !preview ? (
        <>
          <div className="row spread wrap">
            <div>
              <strong>
                {sheet.rows.length}{' '}
                {sheet.rows.length === 1 ? t('product', 'Produkt') : t('products', 'Produkte')} ·{' '}
                {sheet.columns.length}{' '}
                {sheet.columns.length === 1 ? t('column', 'Spalte') : t('columns', 'Spalten')}
              </strong>
              <small>
                {t(
                  'Unused columns stay in the local source row.',
                  'Nicht zugeordnete Spalten bleiben in der lokalen Quellzeile.'
                )}
              </small>
            </div>
            <button
              className="textButton"
              disabled={busy}
              onClick={() => {
                latest.current++;
                setSheet(undefined);
                setCsv(undefined);
                setFiles([]);
                setError('');
              }}
            >
              {t('Change sheet', 'Tabelle wechseln')}
            </button>
          </div>
          {separators}
          <div className="row wrap gap-sm">
            <label className="field flex">
              <span>{t('Column mapping', 'Spaltenzuordnung')}</span>
              <select
                disabled={busy}
                aria-label={t('Saved mapping', 'Gespeicherte Zuordnung')}
                value={prefs.mappings.findIndex(
                  (m) =>
                    JSON.stringify(m.columns) === JSON.stringify(sheet.columns) &&
                    JSON.stringify(m.mapping) === JSON.stringify(mapping)
                )}
                onChange={(e) => {
                  const item = prefs.mappings[Number(e.target.value)];
                  setMapping(item?.mapping ?? guess(sheet.columns));
                  if (item) setMapName(item.name);
                }}
              >
                <option value="-1">
                  {t('Suggested or edited', 'Vorgeschlagen oder bearbeitet')}
                </option>
                {prefs.mappings.map((m, i) => (
                  <option
                    value={i}
                    key={i}
                    disabled={JSON.stringify(m.columns) !== JSON.stringify(sheet.columns)}
                  >
                    {m.name}
                  </option>
                ))}
              </select>
            </label>
            <FilePicker
              disabled={busy}
              label={t('Load mapping', 'Zuordnung laden')}
              accept=".json"
              onFiles={(f) => void loadMapping(f[0])}
            />
            <button
              className="button light"
              disabled={busy}
              onClick={() =>
                saveJson('nameplate-mapping.json', {
                  name: mapName,
                  columns: sheet.columns,
                  mapping,
                })
              }
            >
              <Icon name="download" size={16} />
              {t('Save JSON', 'JSON speichern')}
            </button>
          </div>
          <div
            className="scrollList bordered mappingTable"
            role="region"
            aria-label={t('Column mapping', 'Spaltenzuordnung')}
            tabIndex={0}
          >
            <div className="mappingHeading">
              <span>{t('Nameplate field', 'Zielfeld')}</span>
              <span>{t('Source column', 'Quellspalte')}</span>
              <span>{t('First row', 'Erste Zeile')}</span>
            </div>
            {columns.map(([key, title]) => (
              <div key={key} className="mappingRow">
                <label htmlFor={'mapping-' + key}>{title}</label>
                <select
                  disabled={busy}
                  id={'mapping-' + key}
                  value={mapping[key] ?? ''}
                  onChange={(e) => {
                    const next = { ...mapping };
                    if (e.target.value === '') delete next[key];
                    else next[key] = Number(e.target.value);
                    setMapping(next);
                  }}
                >
                  <option value="">{t('Skip', 'Auslassen')}</option>
                  {sheet.columns.map((h, i) => (
                    <option key={i} value={i}>
                      {h}
                    </option>
                  ))}
                </select>
                <small>{sheet.rows[0][mapping[key]] || '—'}</small>
              </div>
            ))}
          </div>
          <label className="check">
            <input
              type="checkbox"
              disabled={busy}
              checked={keep}
              onChange={(e) => setKeep(e.target.checked)}
            />
            {t('Save this mapping for repeat orders', 'Zuordnung für weitere Aufträge speichern')}
          </label>
          {keep && (
            <label className="field">
              <span>{t('Mapping name', 'Name der Zuordnung')}</span>
              <input
                disabled={busy}
                value={mapName}
                maxLength={100}
                onChange={(e) => setMapName(e.target.value)}
              />
            </label>
          )}
          <div className="row wrap spread">
            <div className="flex">
              <strong>
                {t('Files referenced in the sheet', 'In der Tabelle genannte Dateien')}
              </strong>
              <small>
                {t(
                  'Match by exact filename. External links are never fetched.',
                  'Zuordnung über genauen Dateinamen. Externe Links werden nicht abgerufen.'
                )}
              </small>
            </div>
            <FilePicker
              label={t('Add files', 'Dateien hinzufügen')}
              disabled={busy}
              accept=".png,.jpeg,.jpg,.pdf,.svg"
              multiple
              onFiles={(f) => void addParts(f)}
            />
          </div>
          {!!files.length && (
            <div className="row wrap gap-xs">
              {files.map((f) => (
                <button
                  className="chip"
                  key={f.path}
                  disabled={busy}
                  onClick={() => setFiles(files.filter((other) => other !== f))}
                >
                  {f.path.split('/').pop()}
                  <Icon name="close" size={13} />
                </button>
              ))}
            </div>
          )}
          <label className="field">
            <span>{t('Buyer request', 'Kundenanfrage')}</span>
            <select
              disabled={busy}
              value={buyers.findIndex((b) => b === buyer)}
              onChange={(e) => setBuyer(buyers[Number(e.target.value)] ?? null)}
            >
              <option value="-1">{t('No buyer request', 'Keine Kundenanfrage')}</option>
              {buyers.map((b, i) => (
                <option key={i} value={i}>
                  {b.name} · v{b.version}
                </option>
              ))}
            </select>
          </label>
          {buyer?.schemaVersion === 2 && <BuyerSummary buyer={buyer} catalogue={catalogue} />}
          <div className="actions">
            <button className="button primary" disabled={busy} onClick={showPreview}>
              {t('Preview rows', 'Zeilen prüfen')}
              <Icon name="arrow" />
            </button>
          </div>
        </>
      ) : (
        <>
          <Feedback
            kind="hint"
            message={
              proposals.some(Boolean)
                ? t(
                    'Matching shell and asset IDs found. Review each change and select the drafts to update. Empty cells keep existing values. Unselected rows become separate drafts.',
                    'Passende Shell- und Asset-IDs gefunden. Änderungen prüfen und die zu aktualisierenden Entwürfe auswählen. Leere Zellen behalten bisherige Werte. Nicht ausgewählte Zeilen werden eigene Entwürfe.'
                  )
                : t(
                    'Every row becomes a separate draft, including exceptions. Existing products are kept. Unmapped IDs are generated for new units.',
                    'Jede Zeile wird ein eigener Entwurf, auch bei Fehlern. Vorhandene Produkte bleiben bestehen. Fehlende IDs werden erstellt.'
                  )
            }
          />
          <div className="row spread">
            <strong>
              {ready} {t('ready for checks', 'prüfbereit')} · {products.length - ready}{' '}
              {t('need attention', 'zu bearbeiten')}
            </strong>
            <button
              className="textButton"
              disabled={committing}
              onClick={() => {
                setError('');
                setPreview(false);
              }}
            >
              {t('Edit mapping', 'Zuordnung bearbeiten')}
            </button>
          </div>
          <div
            className="scrollList bordered"
            role="region"
            aria-label={t('Product preview', 'Produktvorschau')}
            tabIndex={0}
          >
            {products.map((draft, i) => (
              <div key={incoming[i].id} className="batchLine">
                <div className="row spread">
                  <strong>
                    {i + 2} · {draft.label}
                  </strong>
                  <span className={'badge ' + (scan[i].length ? 'amber' : '')}>
                    {scan[i].length
                      ? scan[i].length + t(' to fix', ' offen')
                      : t('Mapped', 'Zugeordnet')}
                  </span>
                </div>
                <small>
                  {[
                    textOf(lookup(nameplate(draft), 'ManufacturerName')),
                    textOf(lookup(nameplate(draft), 'SerialNumber')),
                  ]
                    .filter(Boolean)
                    .join(' · ')}
                </small>
                {proposals[i] && (
                  <div className="updateReview">
                    <ChangeList name={proposals[i].original.label} changes={proposals[i].changes} />
                    <label className="check">
                      <input
                        type="checkbox"
                        disabled={committing}
                        checked={selected.has(incoming[i].id)}
                        onChange={(event) => {
                          const next = new Set(selected);
                          if (event.target.checked) next.add(incoming[i].id);
                          else next.delete(incoming[i].id);
                          setSelected(next);
                        }}
                      />
                      {t('Update existing draft · ', 'Bestehenden Entwurf aktualisieren · ') +
                        proposals[i].original.label}
                    </label>
                  </div>
                )}
                {scan[i].map((e, j) => (
                  <small key={j} className="errorText">
                    {e.message}
                  </small>
                ))}
              </div>
            ))}
          </div>
          <div className="actions">
            <button className="button light" disabled={committing} onClick={close}>
              {t('Cancel', 'Abbrechen')}
            </button>
            <button className="button primary" disabled={committing} onClick={() => void commit()}>
              {selected.size
                ? t('Update ', 'Aktualisieren ') +
                  selected.size +
                  (products.length > selected.size
                    ? ' · ' + t('Create ', 'Anlegen ') + (products.length - selected.size)
                    : '')
                : t('Create drafts', 'Entwürfe erstellen') + ' (' + products.length + ')'}
              <Icon name="arrow" />
            </button>
          </div>
        </>
      )}
      {committing && <Loading label={t('Saving drafts…', 'Entwürfe speichern…')} />}
      {busy && <Loading label={t('Reading files…', 'Dateien lesen…')} />}
      <Feedback message={error} />
    </Modal>
  );
}

export function Datasheet({
  d,
  catalogue,
  close,
  mutate,
}: {
  d: Draft;
  catalogue: Catalogue;
  close: () => void;
  mutate: Mutate;
}) {
  const t = useText();
  const locale = useContext(Language);
  const [source, setSource] = useState<TextSource>();
  const [fileName, setFileName] = useState('');
  const [page, setPage] = useState(0);
  const [search, setSearch] = useState('');
  const [choice, setChoice] = useState('ManufacturerName');
  const [value, setValue] = useState('');
  const [evidence, setEvidence] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const keys = [
    'ManufacturerName',
    'CityName',
    'PostalCode',
    'CountryCode',
    'TypeNameOfProduct',
    'SerialNumber',
    'UniqueProductIdentifier',
    'ArticleNumber',
    'ModelNameOfProduct',
    'ProductTypeId',
    'DateOfManufacture',
    'OrderCodeOfProduct',
  ];
  async function load(file: File) {
    if (busy) return;
    setError('');
    setBusy(true);
    try {
      if (!/\.pdf$/i.test(file.name))
        throw new Error(t('Choose a text PDF.', 'Text-PDF auswählen.'));
      const result = await upload(file, 'source');
      if (!('pages' in result) || !Array.isArray(result.pages))
        throw new Error('Choose a text PDF.');
      setSource(result);
      setFileName(file.name);
      setPage(0);
      setValue('');
      setEvidence('');
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const current = source?.pages[page];
  const lines =
    current?.text
      .split('\n')
      .filter((line) => line.trim() && line.toLowerCase().includes(search.toLowerCase()))
      .slice(0, 350) ?? [];
  const existing = textOf(lookup(nameplate(d), choice));
  function chooseLine(line: string) {
    setEvidence(line);
    setValue(line.replace(/^[^:]{1,60}:\s*/, '').trim());
    const hints: Record<string, string> = {
      manufacturer: 'ManufacturerName',
      hersteller: 'ManufacturerName',
      serial: 'SerialNumber',
      seriennummer: 'SerialNumber',
      city: 'CityName',
      stadt: 'CityName',
      country: 'CountryCode',
      postal: 'PostalCode',
      plz: 'PostalCode',
      article: 'ArticleNumber',
      product: 'TypeNameOfProduct',
    };
    const matched = Object.keys(hints).find((k) => line.toLowerCase().startsWith(k));
    if (matched) setChoice(hints[matched]);
  }
  return (
    <Modal
      title={t('Use a datasheet', 'Datenblatt nutzen')}
      onClose={close}
      wide={!!source}
      eyebrow={fileName || t('Text PDF', 'Text-PDF')}
    >
      {!source ? (
        <Drop onFiles={(f) => void load(f[0])}>
          <div className="uploadZone">
            <Icon name="file" size={32} />
            <h3>{t('Choose a PDF with selectable text', 'PDF mit auswählbarem Text wählen')}</h3>
            <p>
              {t(
                'Up to 40 pages. No external AI service is used.',
                'Bis zu 40 Seiten. Keine externen KI-Dienste.'
              )}
            </p>
            <FilePicker
              label={t('Choose PDF', 'PDF auswählen')}
              accept=".pdf"
              disabled={busy}
              onFiles={(f) => void load(f[0])}
            />
          </div>
        </Drop>
      ) : (
        <>
          <div className="row wrap">
            <select
              className="compact"
              aria-label={t('Source page', 'Quellseite')}
              value={page}
              onChange={(e) => {
                setPage(Number(e.target.value));
                setValue('');
                setEvidence('');
              }}
            >
              {source.pages.map((item, i) => (
                <option key={i} value={i}>
                  {t('Page ', 'Seite ') + item.page}
                </option>
              ))}
            </select>
            <label className="search flex">
              <Icon name="search" />
              <input
                type="search"
                aria-label={t('Search page', 'Seite durchsuchen')}
                placeholder={t('Find a value on this page', 'Wert auf dieser Seite finden')}
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </label>
          </div>
          <div className="scrollList bordered pdfLines">
            {lines.map((line, i) => (
              <button
                key={i}
                className={line === evidence ? 'selected' : ''}
                onClick={() => chooseLine(line)}
              >
                {line}
              </button>
            ))}
            {!lines.length && <p>{t('No matching lines.', 'Keine passenden Zeilen.')}</p>}
          </div>
          <div className="cols2">
            <label className="field">
              <span>{t('Destination field', 'Zielfeld')}</span>
              <select value={choice} onChange={(e) => setChoice(e.target.value)}>
                {keys.map((key) => (
                  <option key={key} value={key}>
                    {label(key, locale)}
                    {[
                      'ManufacturerName',
                      'CityName',
                      'TypeNameOfProduct',
                      'ModelNameOfProduct',
                    ].includes(key)
                      ? ' · EN'
                      : ''}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>{t('Value to confirm', 'Wert bestätigen')}</span>
              <input
                placeholder={t('Select a line above', 'Oben eine Zeile wählen')}
                disabled={!evidence}
                maxLength={250000}
                value={value}
                onChange={(e) => setValue(e.target.value)}
              />
            </label>
          </div>
          {existing && (
            <Feedback
              kind="hint"
              message={
                t('Replaces the current value “', 'Ersetzt den aktuellen Wert „') + existing + '”'
              }
            />
          )}
          <div className="actions">
            <button className="button light" onClick={close}>
              {t('Cancel', 'Abbrechen')}
            </button>
            <button
              className="button primary"
              disabled={!evidence || !value.trim() || value.length > 250000}
              onClick={() => {
                const accepted = mutate(
                  (next) => {
                    setText(assureField(next, catalogue, choice), value.trim());
                    next.citations = next.citations.filter((c) => c.key !== choice + '.en');
                    next.citations.push({
                      key: choice + '.en',
                      value: value.trim(),
                      text: evidence,
                      file: fileName,
                      page: current!.page,
                      sha256: source.sha256,
                    });
                  },
                  t('Accepted PDF value · ', 'PDF-Wert übernommen · ') + label(choice, locale)
                );
                if (accepted) close();
                else
                  setError(
                    t(
                      'The draft did not accept the value. Check the field type and try again.',
                      'Wert nicht übernommen. Feldtyp prüfen und erneut versuchen.'
                    )
                  );
              }}
            >
              <Icon name="check" />
              {t('Confirm value', 'Wert übernehmen')}
            </button>
          </div>
        </>
      )}
      {busy && <Loading label={t('Reading text…', 'Text lesen…')} />}
      <Feedback message={error} />
    </Modal>
  );
}

import BuyerSummary from './BuyerSummary';
import { useMemo, useState } from 'react';
import type { Separator } from './api';
import { useImportRead } from './useImportRead';
import { ColumnMapping } from './ColumnMapping';
import { readMapping } from './readMapping';
import { exampleParts, readSheet, stageAttachments } from './importFiles';
import { download } from './downloads';
import { exampleFile } from './http';
import { guess, proposeUpdate, toDrafts } from './catalogue';
import { indexIdentities, quickIssues } from './productChecks';
import { useText } from './locale';
import { diff, examples, lookup, nameplate, snapshot, textOf } from './model';
import { ChangeList } from './ChangeList';
import { Drop, Feedback, FilePicker, Icon, Loading, Modal } from './ui';
import type { Buyer, Catalogue, Draft, FilePart, Mapping, Preferences, Sheet } from './types';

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
  const { busy, error, setError, read, cancel } = useImportRead();
  const [csv, setCsv] = useState<File>();
  const [separatorChoice, setSeparatorChoice] = useState<Separator>();
  const [committing, setCommitting] = useState(false);
  const [sourceName, setSourceName] = useState('');
  const [mapping, setMapping] = useState<Mapping>({});
  const [mapName, setMapName] = useState('');
  const [buyer, setBuyer] = useState<Buyer | null>(null);
  const [files, setFiles] = useState<FilePart[]>([]);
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
  function load(input?: File, separator?: Separator) {
    if (!separator) setFiles([]);
    setCsv(input && /\.csv$/i.test(input.name) ? input : undefined);
    if (!separator) setSeparatorChoice(undefined);
    void read(
      async (signal) => {
        const file = input ?? (await exampleFile('example-catalogue.csv', signal));
        if (!/\.(csv|xlsx)$/i.test(file.name))
          throw new Error(
            t('Choose a CSV or XLSX spreadsheet.', 'CSV- oder XLSX-Tabelle auswählen.')
          );
        const data = await readSheet(file, separator, signal);
        const samples = input ? undefined : await exampleParts(signal);
        signal.throwIfAborted();
        const saved = prefs.mappings.find(
          (m) => JSON.stringify(m.columns) === JSON.stringify(data.columns)
        );
        setExamplesOnly(!input);
        setSheet(data);
        setSeparatorChoice(separator);
        setMapping(saved?.mapping ?? guess(data.columns));
        setSourceName(file.name);
        setMapName(saved?.name ?? file.name.replace(/\.[^.]+$/, '').slice(0, 100));
        setKeep(false);
        if (samples) setFiles(samples);
      },
      () => setSheet(undefined)
    );
  }
  function addParts(items: File[]) {
    void read(async (signal) => {
      const next = await stageAttachments(files, items, signal, t);
      if (!signal.aborted) setFiles(next);
    });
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
  function loadMapping(file: File) {
    if (busy || !sheet) return;
    void read(async (signal) => {
      try {
        const saved = await readMapping(file, sheet, signal);
        if (signal.aborted) return;
        setMapping(saved.mapping);
        setMapName(saved.name);
      } catch {
        throw new Error(
          t(
            'This mapping does not match the sheet headings.',
            'Zuordnung passt nicht zu den Spaltenüberschriften.'
          )
        );
      }
    });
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
                cancel();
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
          <ColumnMapping
            sheet={sheet}
            mappings={prefs.mappings}
            busy={busy}
            mapping={mapping}
            setMapping={setMapping}
            mapName={mapName}
            setMapName={setMapName}
            keep={keep}
            setKeep={setKeep}
            loadMapping={loadMapping}
          />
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
          <p className="muted">
            {t(
              'You can undo the latest import on this device until another import or a change to an imported draft. Earlier versions and files are kept locally until then.',
              'Der letzte Import kann auf diesem Gerät bis zum nächsten Import oder zur Änderung eines importierten Entwurfs rückgängig gemacht werden. Frühere Versionen und Dateien bleiben bis dahin lokal gespeichert.'
            )}
          </p>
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
      {busy && (
        <div className="row wrap spread">
          <Loading label={t('Reading files…', 'Dateien lesen…')} />
          <button type="button" className="button light" onClick={cancel}>
            {t('Cancel read', 'Einlesen abbrechen')}
          </button>
        </div>
      )}
      <Feedback message={error} />
    </Modal>
  );
}

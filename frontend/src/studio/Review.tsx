import { useEffect, useMemo, useRef, useState } from 'react';
import {
  buyerArchive,
  bytes,
  check,
  checkBatch,
  download,
  filename,
  printReport,
  saveJson,
  size,
} from './api';
import { MaterialIdentifiers } from './MaterialIdentifiers';
import { formats } from './language';
import { useText } from './locale';
import { diff, lookup, nameplate, shellOf, snapshot, textOf } from './model';
import { Control, DelayedDetails, Feedback, Icon, Loading, Modal } from './ui';
import { buyerFeedback } from './buyerRequest';
import BuyerSummary, { BatchChecklist } from './BuyerSummary';
import type { Catalogue, BatchReport, Draft, Format, Issue, Mutate, Report, Target } from './types';

type VerifyCatalogue = (products: Draft[]) => Promise<void>;

interface Props {
  catalogue?: Catalogue;
  verifyCatalogue: VerifyCatalogue;
  draft: Draft;
  drafts: Draft[];
  close: () => void;
  fix: (issue: Issue) => void;
  mutate: Mutate;
  buyer: () => void;
  definitions: () => void;
}
function Heading({ ready, title, sub }: { ready: boolean; title: string; sub: string }) {
  return (
    <div className={'reviewBanner ' + (ready ? '' : 'attention')}>
      <span>
        <Icon name={ready ? 'shield' : 'alert'} size={24} />
      </span>
      <div>
        <h3>{title}</h3>
        <p>{sub}</p>
      </div>
    </div>
  );
}
function Problems({ items, fix }: { items: Issue[]; fix?: (issue: Issue) => void }) {
  const t = useText();
  const groups: Record<string, string> = {
    identity: t('Product identity', 'Produktidentität'),
    files: t('Files', 'Dateien'),
    buyer: t('Buyer', 'Kunde'),
    model: t('AAS model', 'AAS-Modell'),
    template: t('Template', 'Vorlage'),
    reader: t('Independent reader', 'Unabhängiger Leser'),
    input: t('Source row', 'Quellzeile'),
  };
  return (
    <div className="problems">
      {items.map((issue, i) => (
        <div className="problemRow" key={i}>
          <span className={'badge ' + (issue.severity === 'error' ? 'amber' : 'neutral')}>
            {groups[issue.group] || issue.group}
          </span>
          <div className="flex">
            <strong>{issue.message}</strong>
            {issue.path && <small className="mono">{issue.path}</small>}
          </div>
          {fix && issue.severity === 'error' && issue.path && issue.path !== 'format' && (
            <button className="textButton" onClick={() => fix(issue)}>
              {t('Fix', 'Ändern')}
              <Icon name="arrow" size={15} />
            </button>
          )}
        </div>
      ))}
    </div>
  );
}

function BatchProblems({ items }: { items: Issue[] }) {
  const t = useText();
  const shown = 4;
  const more = items.length - shown;
  return (
    <>
      <Problems items={items.slice(0, shown)} />
      {more > 0 && (
        <DelayedDetails title={t('More findings', 'Weitere Befunde') + ' (' + more + ')'}>
          <Problems items={items.slice(shown)} />
        </DelayedDetails>
      )}
    </>
  );
}

export default function Review({
  catalogue,
  draft,
  drafts,
  verifyCatalogue,
  close,
  fix,
  mutate,
  buyer,
  definitions,
}: Props) {
  const t = useText();
  const reviewRequest = useRef<AbortController | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [bundleError, setBundleError] = useState('');
  const [checked, setChecked] = useState<{
    draft: Draft;
    drafts: Draft[];
    run: number;
    at: string;
    report: Report;
  }>();
  const [error, setError] = useState('');
  const [run, setRun] = useState(0);
  const report =
    checked?.draft === draft && checked.drafts === drafts && checked.run === run
      ? checked.report
      : undefined;
  const target = draft.buyer?.target ?? draft.target;
  const fmt = draft.buyer?.format ?? draft.format;
  const changes = useMemo(
    () => (draft.baseline ? diff(draft.baseline.fields, snapshot(draft)) : []),
    [draft]
  );
  useEffect(() => {
    let active = true;
    const ctrl = new AbortController();
    reviewRequest.current = ctrl;
    setChecked(undefined);
    setLoading(true);
    setError('');
    setBundleError('');
    verifyCatalogue(drafts)
      .then(() => check(draft, drafts, ctrl.signal))
      .then(async (result) => {
        if (!active) return;
        await verifyCatalogue(drafts);
        if (active)
          setChecked({ draft, drafts, run, report: result, at: new Date().toISOString() });
      })
      .catch((e) => {
        if (active) setError(buyerFeedback(e, t));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
      ctrl.abort();
    };
  }, [draft, drafts, run, verifyCatalogue, t]);
  const errors = report?.issues.filter((p) => p.severity === 'error') ?? [];
  const warnings = report?.issues.filter((p) => p.severity === 'warning') ?? [];
  const name = filename(draft.label) + '.' + fmt.split('-')[0];
  const modelError = errors.some((e) => e.group === 'model');
  async function currentReview() {
    const controller = reviewRequest.current;
    if (!controller || controller.signal.aborted) return false;
    try {
      await verifyCatalogue(drafts);
      return controller === reviewRequest.current && !controller.signal.aborted;
    } catch (e) {
      if (controller !== reviewRequest.current || controller.signal.aborted) return false;
      setChecked(undefined);
      setError((e as Error).message);
      return false;
    }
  }
  async function submit(bundle = false) {
    const signal = reviewRequest.current?.signal;
    if (saving || !signal || signal.aborted || !report?.ready || !report.data || !report.sha256)
      return;
    setSaving(true);
    setBundleError('');
    try {
      const targetName = bundle ? filename(draft.label) + '-delivery.zip' : name;
      if (!(await currentReview()) || signal.aborted) return;
      const content = bundle
        ? await buyerArchive(draft, drafts, report.sha256, signal, report.buyerSha256)
        : bytes(report.data);
      if (bundle && !(await currentReview())) return;
      if (signal.aborted) return;
      const saved = await download(
        targetName,
        content,
        bundle
          ? 'application/zip'
          : fmt === 'json'
            ? 'application/json'
            : fmt === 'xml'
              ? 'application/xml'
              : 'application/asset-administration-shell-package'
      );
      if (!saved || signal.aborted) return;
      const baseline = { name, fields: snapshot(draft), sha256: report.sha256, at: Date.now() };
      mutate(
        (d) => {
          d.baseline = baseline;
        },
        t('Downloaded ', 'Heruntergeladen ') + targetName
      );
      close();
    } catch (e) {
      if (!signal.aborted) setBundleError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }
  async function receipt() {
    if (!report || !(await currentReview())) return;
    const record = { ...report };
    delete record.data;
    setBundleError('');
    await saveJson(filename(draft.label) + '-checks.json', {
      checkedAt: checked?.at,
      file: report.ready ? name : null,
      product: draft.label,
      report: record,
      source: draft.origin,
      restoredFrom: draft.restoredFrom,
      acceptedValues: draft.citations.filter((note) => !note.restored),
      restoredNotes: draft.citations.filter((note) => note.restored),
      changes,
      scope: 'Local review. No customer import, certification or regulatory assessment.',
    }).catch((e: Error) => setBundleError(e.message));
  }
  return (
    <Modal
      title={t('Review package', 'Paket prüfen')}
      eyebrow={draft.label}
      onClose={() => {
        if (!saving) close();
      }}
      wide
    >
      <div className="reviewSettings">
        <label className="field">
          <span>{t('Target model', 'Zielmodell')}</span>
          <select
            value={target}
            disabled={saving || !!draft.buyer}
            onChange={(e) =>
              mutate(
                (d) => {
                  d.target = e.target.value as Target;
                },
                t('Changed model version', 'Modellversion geändert')
              )
            }
          >
            <option value="3.1">AAS 3.1</option>
            <option value="3.0">AAS 3.0</option>
          </select>
        </label>
        <label className="field">
          <span>{t('File format', 'Dateiformat')}</span>
          <select
            value={fmt}
            disabled={saving || !!draft.buyer}
            onChange={(e) =>
              mutate(
                (d) => {
                  d.format = e.target.value as Format;
                },
                t('Changed format', 'Format geändert')
              )
            }
          >
            {Object.entries(formats).map(([v, n]) => (
              <option key={v} value={v}>
                {n}
              </option>
            ))}
          </select>
        </label>
        <button className="button light" disabled={saving} onClick={buyer}>
          <Icon name="inbox" size={17} />
          {draft.buyer
            ? draft.buyer.name + ' · v' + draft.buyer.version
            : t('Buyer rules', 'Kundenregeln')}
        </button>
      </div>
      {loading && (
        <Loading
          label={t(
            'Checking the model and reopening the file…',
            'Modell prüfen und Datei erneut öffnen…'
          )}
        />
      )}
      {error && (
        <>
          <Feedback message={error} />
          <button className="button light" onClick={() => setRun(run + 1)}>
            <Icon name="refresh" />
            {t('Try again', 'Erneut versuchen')}
          </button>
        </>
      )}
      {report && (
        <>
          <div className="printOnly">
            <div className="printBrand">
              <img src="/studio-assets/mark.svg" height="30" width="30" alt="" />
              Supplier Studio<span>{t('Delivery review', 'Lieferprüfung')}</span>
            </div>
            <h1>{draft.label}</h1>
            <p>
              {[
                textOf(lookup(nameplate(draft), 'ManufacturerName')),
                textOf(lookup(nameplate(draft), 'TypeNameOfProduct')),
                textOf(lookup(nameplate(draft), 'SerialNumber')),
              ]
                .filter(Boolean)
                .join(' · ')}
            </p>
            <div className="printMeta">
              AAS {target} · {formats[fmt]} ·{' '}
              {checked?.at?.replace('T', ' ').replace(/\.\d+Z$/, ' UTC')}
            </div>
          </div>
          <Heading
            ready={report.ready && !warnings.length}
            title={
              report.ready
                ? warnings.length
                  ? t('Ready with warnings', 'Bereit mit Hinweisen')
                  : t('Ready to download', 'Bereit zum Download')
                : errors.length +
                  ' ' +
                  t(
                    errors.length === 1 ? 'issue to fix' : 'issues to fix',
                    errors.length === 1 ? 'Problem zu beheben' : 'Probleme zu beheben'
                  )
            }
            sub={
              report.ready
                ? t(
                    'The exact file below was reopened and compared with this draft.',
                    'Die Datei wurde erneut geöffnet und mit dem Entwurf verglichen.'
                  )
                : t(
                    'Resolve the items below and run the checks again.',
                    'Einträge korrigieren und Prüfung wiederholen.'
                  )
            }
          />
          {draft.buyer?.schemaVersion === 2 && report.requirements && (
            <BuyerSummary
              buyer={draft.buyer}
              catalogue={catalogue}
              results={report.requirements}
              digest={report.buyerSha256}
              fix={saving ? undefined : fix}
            />
          )}
          {errors.length > 0 && <Problems items={errors} fix={fix} />}
          <dl className="facts reviewFacts">
            <div>
              <dt>{t('Model check', 'Modellprüfung')}</dt>
              <dd>
                {report.engine} ·{' '}
                {modelError ? t('Check failed', 'Fehler') : t('Passed', 'Bestanden')}
              </dd>
            </div>
            <div>
              <dt>{t('Template fields', 'Vorlagenfelder')}</dt>
              <dd>
                {!report.templates?.length
                  ? t('Not tested', 'Nicht geprüft')
                  : report.templates
                      .map((id, i) =>
                        id
                          ? 'IDTA ' +
                            id +
                            ' · v' +
                            report.templateSources?.find(
                              (entry) =>
                                entry.submodel === i ||
                                (entry.submodel === undefined && entry.number === id)
                            )?.version
                          : t('Unpinned submodel ', 'Nicht geprüfter Teil ') + (i + 1)
                      )
                      .join(' · ')}
              </dd>
            </div>
            <div>
              <dt>{t('Buyer rules', 'Kundenregeln')}</dt>
              <dd>
                {draft.buyer
                  ? draft.buyer.name +
                    ' · v' +
                    draft.buyer.version +
                    ' · ' +
                    (!report.templates
                      ? t('Not tested', 'Nicht geprüft')
                      : errors.some((e) => e.group === 'buyer')
                        ? t('Needs input', 'Eingabe fehlt')
                        : t('Requirements checked', 'Anforderungen geprüft'))
                  : t('No buyer request applied', 'Keine Kundenanfrage')}
              </dd>
            </div>
            <div>
              <dt>{t('Model and files', 'Modell und Dateien')}</dt>
              <dd>
                {report.roundtrip
                  ? t('Unchanged after reopening', 'Unverändert nach dem Öffnen')
                  : t('Not tested', 'Nicht geprüft')}
                {report.roundtrip && (
                  <small>
                    {report.definitions}{' '}
                    {report.definitions === 1
                      ? t('concept description', 'Begriffsdefinition')
                      : t('concept descriptions', 'Begriffsdefinitionen')}{' '}
                    · {report.parts.length}{' '}
                    {report.parts.length === 1
                      ? t('file part', 'Dateiteil')
                      : t('file parts', 'Dateiteile')}
                  </small>
                )}
              </dd>
            </div>
            <div>
              <dt>{t('Independent reader', 'Unabhängiger Leser')}</dt>
              <dd>
                {report.reader.engine && report.reader.engine + ' · '}
                {report.reader.status === 'passed'
                  ? t('Passed', 'Bestanden')
                  : report.reader.status === 'not-tested'
                    ? t('Not tested', 'Nicht geprüft')
                    : t('Not confirmed', 'Nicht bestätigt')}
                {report.reader.status === 'passed' && (
                  <small>
                    {t('Model matched', 'Modell stimmt überein')} · {report.reader.identifiables}{' '}
                    {t('IDs', 'IDs')} · {report.reader.attachments}{' '}
                    {report.reader.attachments === 1
                      ? t('attachment hash', 'Anhang-Prüfsumme')
                      : t('attachment hashes', 'Anhang-Prüfsummen')}
                  </small>
                )}
              </dd>
            </div>
            {!!report.legacyIec61360 && (
              <div>
                <dt>{t('Compatibility', 'Kompatibilität')}</dt>
                <dd>
                  {t('Older IEC 61360 references', 'Ältere IEC-61360-Verweise')} ·{' '}
                  {report.legacyIec61360}
                  <button
                    disabled={saving}
                    className="textButton small inspectRefs"
                    onClick={definitions}
                  >
                    {t('Review references', 'Verweise prüfen')} <Icon name="arrow" size={14} />
                  </button>
                </dd>
              </div>
            )}
          </dl>
          <MaterialIdentifiers rows={report.materialIdDifferences} />
          <div className="printOnly printModel">
            <h3>{t('Product identifiers', 'Produktkennungen')}</h3>
            <dl className="facts">
              <div>
                <dt>{t('Shell ID', 'Shell-ID')}</dt>
                <dd className="mono">{shellOf(draft)?.id || '—'}</dd>
              </div>
              <div>
                <dt>{t('Global asset ID', 'Globale Asset-ID')}</dt>
                <dd className="mono">{shellOf(draft)?.assetInformation.globalAssetId || '—'}</dd>
              </div>
              {draft.environment.submodels?.map((sm, index) => (
                <div key={index}>
                  <dt>{sm.idShort || t('Submodel', 'Teilmodell')} · ID</dt>
                  <dd className="mono">{sm.id}</dd>
                </div>
              ))}
            </dl>
            {report.parts.length > 0 && (
              <>
                <h3>{t('Included files', 'Enthaltene Dateien')}</h3>
                {report.parts.map((part) => (
                  <div className="printPart" key={part.path}>
                    <strong>{part.path}</strong> · {size(part.size)} · {part.media}
                    <small className="mono">SHA-256 · {part.sha256}</small>
                  </div>
                ))}
              </>
            )}
          </div>
          {warnings.length > 0 && <Problems items={warnings} />}
          {draft.baseline && <ChangeList changes={changes} name={draft.baseline.name} />}
          {report.ready && (
            <div className="receipt">
              <div className="row spread">
                <strong>{name}</strong>
                <small>{size(report.size!)}</small>
              </div>
              <div className="mono digest">SHA-256 · {report.sha256}</div>
            </div>
          )}
          {draft.example && (
            <span className="printOnly printSample">
              {t('Fictional example with test data.', 'Fiktives Beispiel mit Testdaten.')}
            </span>
          )}
          <p className="caption">
            {t(
              'Checks cover this file and local catalogue IDs. Customer import, certification and regulatory compliance were not tested.',
              'Geprüft wurden die Datei und lokale Katalog-IDs. Keine Prüfung von Kundenimport, Zertifizierung oder Rechtskonformität.'
            )}
          </p>
          <small className="zipInfo">
            {report.ready
              ? t(
                  'Buyer ZIP contains the file, checks and buyer rules. The separate report includes private source notes and changes.',
                  'Das Kunden-ZIP enthält Datei, Prüfung und ggf. Kundenregeln. Der Einzelbericht enthält auch private Quellhinweise und Änderungen.'
                )
              : t(
                  'The saved report includes private source notes and changes.',
                  'Der gespeicherte Bericht enthält private Quellhinweise und Änderungen.'
                )}
          </small>
          {saving && <Loading label={t('Preparing download…', 'Download vorbereiten…')} />}
          <Feedback message={bundleError} />
          <div className="actions wrap">
            <Control
              icon="print"
              title={t('Print report', 'Bericht drucken')}
              disabled={saving}
              onClick={async () => {
                if (await currentReview()) printReport();
              }}
            />
            <button className="button light" disabled={saving} onClick={receipt}>
              <Icon name="file" />
              {t('Save report', 'Bericht speichern')}
            </button>
            {report.ready && (
              <button className="button light" disabled={saving} onClick={() => void submit(true)}>
                <Icon name="inbox" />
                {t('Buyer ZIP', 'Kunden-ZIP')}
              </button>
            )}
            {report.ready ? (
              <button className="button primary" disabled={saving} onClick={() => void submit()}>
                <Icon name="download" />
                {t('Download ', 'Herunterladen ') + fmt.split('-')[0].toUpperCase()}
              </button>
            ) : (
              <button className="button primary" onClick={close}>
                {t('Back to product', 'Zurück zum Produkt')}
              </button>
            )}
          </div>
        </>
      )}
    </Modal>
  );
}

export function ChangeList({ changes, name }: { changes: ReturnType<typeof diff>; name: string }) {
  const t = useText();
  return (
    <details className="changes">
      <summary>
        <Icon name="right" size={15} />
        {changes.length}{' '}
        {changes.length === 1
          ? t('change since ', 'Änderung seit ')
          : t('changes since ', 'Änderungen seit ')}
        {name}
      </summary>
      <div className="scrollList">
        {changes.slice(0, 100).map((row) => (
          <div key={row.key} className="change">
            <small className="mono">{row.key}</small>
            <div className="row wrap gap-xs">
              <del>{row.from?.slice(0, 160) ?? '—'}</del>
              <Icon name="arrow" size={14} />
              <strong>{row.to?.slice(0, 160) ?? '—'}</strong>
            </div>
          </div>
        ))}
        {changes.length > 100 && (
          <p>{t('Showing the first 100 changes.', 'Erste 100 Änderungen.')}</p>
        )}
      </div>
    </details>
  );
}

export function BatchDialog({
  drafts,
  visibleIds,
  verifyCatalogue,
  close,
  open,
}: {
  drafts: Draft[];
  visibleIds?: ReadonlySet<string>;
  verifyCatalogue: VerifyCatalogue;
  close: () => void;
  open: (d: Draft) => void;
}) {
  const t = useText();
  // Limit the selection to the current view. Keep the whole catalogue for
  // duplicate ID detection, revision checks and the final pre-download check.
  const candidates = useMemo(
    () => (visibleIds ? drafts.filter((d) => visibleIds.has(d.id)) : drafts),
    [drafts, visibleIds]
  );
  const [ids, setIds] = useState(() => {
    const examplesOnly = drafts.every((d) => d.example);
    return candidates
      .filter((d) => examplesOnly || !d.example)
      .slice(0, 100)
      .map((d) => d.id);
  });
  const [results, setResults] = useState<BatchReport>();
  const [filter, setFilter] = useState<'all' | 'blocked' | 'ready'>('all');
  const exceptions = results?.products.filter((p) => !p.file) ?? [];
  const available = results?.products.filter((p) => !!p.file) ?? [];
  const visible =
    filter === 'blocked'
      ? exceptions
      : filter === 'ready'
        ? available
        : [...exceptions, ...available];
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const selected = candidates.filter((d) => ids.includes(d.id));
  const operation = useRef<AbortController | null>(null);
  useEffect(() => () => operation.current?.abort(), []);
  async function run() {
    const signal = new AbortController();
    operation.current = signal;
    setBusy(true);
    setError('');
    try {
      await verifyCatalogue(drafts);
      if (signal.signal.aborted) return;
      const report = await checkBatch(selected, drafts, signal.signal);
      await verifyCatalogue(drafts);
      if (!signal.signal.aborted) {
        setFilter(report.count < report.products.length ? 'blocked' : 'all');
        setResults(report);
      }
    } catch (e) {
      if (!signal.signal.aborted) setError(buyerFeedback(e, t));
    } finally {
      setBusy(false);
    }
  }
  async function saveResults(reportOnly: boolean) {
    if (!results || busy) return;
    const signal = new AbortController();
    operation.current = signal;
    setBusy(true);
    setError('');
    let verified = false;
    try {
      await verifyCatalogue(drafts);
      if (signal.signal.aborted) return;
      verified = true;
      if (reportOnly) {
        await saveJson('catalogue-review.json', {
          products: results.products,
          zipSha256: results.sha256,
        });
      } else {
        await download('supplier-catalogue.zip', bytes(results.data), 'application/zip');
      }
    } catch (e) {
      if (signal.signal.aborted) return;
      if (!verified) setResults(undefined);
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  function exit() {
    operation.current?.abort();
    close();
  }
  return (
    <Modal
      title={t('Check catalogue', 'Katalog prüfen')}
      eyebrow={t('Batch delivery', 'Sammellieferung')}
      onClose={exit}
      wide
    >
      {!results ? (
        <>
          <p className="intro">
            {t(
              'Select up to 100 products. The ZIP contains one checked file per successful row and a manifest for every selected row.',
              'Bis zu 100 Produkte auswählen. Das ZIP enthält eine Datei je erfolgreicher Zeile und ein Protokoll für jede Auswahl.'
            )}
          </p>
          {visibleIds && (
            <p className="caption">
              {t(
                'Only matching products are listed. IDs are checked across all products.',
                'Nur passende Produkte werden angezeigt. IDs werden über alle Produkte hinweg geprüft.'
              )}
            </p>
          )}
          <div className="row spread">
            <strong>
              {ids.length} {t('selected', 'ausgewählt')}
            </strong>
            <button
              className="textButton"
              disabled={busy}
              onClick={() => setIds(ids.length ? [] : candidates.slice(0, 100).map((d) => d.id))}
            >
              {ids.length
                ? t('Clear selection', 'Auswahl löschen')
                : t('Select up to 100', 'Bis zu 100 auswählen')}
            </button>
          </div>
          <div className="scrollList bordered">
            {candidates.map((d) => (
              <label key={d.id} className="check listCheck">
                <input
                  type="checkbox"
                  checked={ids.includes(d.id)}
                  disabled={busy || (!ids.includes(d.id) && ids.length >= 100)}
                  onChange={(e) =>
                    setIds(e.target.checked ? [...ids, d.id] : ids.filter((id) => id !== d.id))
                  }
                />
                <b className="flex">
                  {d.label}
                  {d.example && (
                    <span className="badge neutral sampleBadge">{t('Example', 'Beispiel')}</span>
                  )}
                </b>
                <small>
                  {d.sourceRow ? t('Row ', 'Zeile ') + d.sourceRow.row + ' · ' : ''}
                  {d.buyer?.name || formats[d.format]}
                </small>
              </label>
            ))}
          </div>
          <Feedback message={error} />
          {busy && <Loading label={t('Checking package contents…', 'Pakete werden geprüft…')} />}
          <div className="actions">
            <button className="button light" onClick={exit}>
              {t('Cancel', 'Abbrechen')}
            </button>
            <button
              className="button primary"
              disabled={busy || !ids.length}
              onClick={() => void run()}
            >
              {t('Run checks', 'Prüfen')}
              <Icon name="arrow" />
            </button>
          </div>
        </>
      ) : (
        <>
          <Heading
            ready={results.count === results.products.length}
            title={
              results.count +
              ' ' +
              t('ready', 'bereit') +
              ' · ' +
              (results.products.length - results.count) +
              ' ' +
              t(
                results.products.length - results.count === 1 ? 'exception' : 'exceptions',
                results.products.length - results.count === 1 ? 'Ausnahme' : 'Ausnahmen'
              )
            }
            sub={t(
              'Every selected product is accounted for in manifest.json.',
              'Alle ausgewählten Produkte stehen in manifest.json.'
            )}
          />
          <div className="row spread wrap">
            <div className="segmented">
              <button
                aria-pressed={filter === 'blocked'}
                onClick={() => setFilter('blocked')}
                disabled={!exceptions.length}
              >
                {t('Exceptions', 'Ausnahmen')} ({exceptions.length})
              </button>
              <button
                aria-pressed={filter === 'ready'}
                onClick={() => setFilter('ready')}
                disabled={!available.length}
              >
                {t('Ready', 'Bereit')} ({available.length})
              </button>
              <button aria-pressed={filter === 'all'} onClick={() => setFilter('all')}>
                {t('All', 'Alle')} ({results.products.length})
              </button>
            </div>
            <button className="textButton" disabled={busy} onClick={() => void saveResults(true)}>
              <Icon name="download" size={16} />
              {t('Save report', 'Bericht speichern')}
            </button>
          </div>
          <div className="scrollList bordered" key={filter}>
            {visible.map((item) => (
              <div key={item.index} className="batchLine">
                <div className="row spread">
                  <strong>
                    {item.sourceRow ? t('Row ', 'Zeile ') + item.sourceRow + ' · ' : ''}
                    {item.label}
                  </strong>
                  {item.file ? (
                    <span className="badge">{t('Ready', 'Bereit')}</span>
                  ) : (
                    <button className="textButton" onClick={() => open(selected[item.index - 1])}>
                      {t('Open product', 'Produkt öffnen')}
                      <Icon name="arrow" size={15} />
                    </button>
                  )}
                </div>
                {item.file && <small className="mono">{item.file}</small>}
                {item.file && !!item.report.legacyIec61360 && (
                  <small>
                    {t('Older IEC 61360 references', 'Ältere IEC-61360-Verweise')} ·{' '}
                    {item.report.legacyIec61360}
                  </small>
                )}
                {item.report.buyer?.schemaVersion === 2 && (
                  <BatchChecklist
                    buyer={item.report.buyer}
                    results={item.report.requirements}
                    digest={item.report.buyerSha256}
                  />
                )}
                <MaterialIdentifiers rows={item.report.materialIdDifferences} />
                {item.report.issues.length > 0 && <BatchProblems items={item.report.issues} />}
              </div>
            ))}
          </div>
          <div className="mono digest">SHA-256 · {results.sha256}</div>
          <Feedback message={error} />
          <div className="actions">
            <button
              className="button light"
              disabled={busy}
              onClick={() => {
                setError('');
                setResults(undefined);
              }}
            >
              {t('Change selection', 'Auswahl ändern')}
            </button>
            <button
              className="button primary"
              disabled={busy}
              onClick={() => void saveResults(false)}
            >
              <Icon name="download" />
              {results.count
                ? t('Download ZIP', 'ZIP herunterladen')
                : t('Download exceptions', 'Ausnahmen herunterladen')}
            </button>
          </div>
        </>
      )}
    </Modal>
  );
}

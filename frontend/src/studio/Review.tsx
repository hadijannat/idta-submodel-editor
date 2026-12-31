import { lazy, Suspense, useEffect, useMemo, useRef, useState } from 'react';
import { buyerArchive, check } from './api';
import { bytes, filename, size } from './fileData';
import { download, saveJson } from './downloads';
import { printReport } from './desktop';
import { MaterialIdentifiers } from './MaterialIdentifiers';
import { formats } from './language';
import { useText } from './locale';
import { diff, lookup, nameplate, shellOf, snapshot, textOf } from './model';
import { PartType } from './PartType';
import { OmittedFindings, Problems } from './Problems';
import { Control, Feedback, Icon, Loading, Modal } from './ui';
import { buyerFeedback } from './buyerRequest';
import BuyerSummary from './BuyerSummary';
import type {
  Catalogue,
  VerifyCatalogue,
  Draft,
  Format,
  Issue,
  Mutate,
  Report,
  Target,
} from './types';
import { ReviewHeading } from './ReviewHeading';
import { ChangeList } from './ChangeList';
import { studioOnly } from './runtime';

const Meaning = lazy(() => import('../semantic/Meaning'));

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
  /** Hand the checked file to the exchange. Absent if none is set up. */
  exchange?: (file: { name: string; sha256: string; data: Uint8Array<ArrayBuffer> }) => void;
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
  exchange,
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
  const [writer, setWriter] = useState<{
    draft: Draft;
    profile: NonNullable<Report['writerProfile']>;
  }>();
  function chooseWriter(profile: Report['writerProfile']) {
    setWriter(profile ? { draft, profile } : undefined);
    setRun((r) => r + 1);
  }
  const report =
    checked?.draft === draft && checked.drafts === drafts && checked.run === run
      ? checked.report
      : undefined;
  const target = draft.buyer?.target ?? draft.target;
  const fmt = draft.buyer?.format ?? draft.format;
  const canSetKind = target === '3.1' && fmt === 'aasx-json';
  const profile =
    writer?.draft === draft &&
    fmt.startsWith('aasx-') &&
    (writer.profile === 'basyx-java-explicit-order' || canSetKind)
      ? writer.profile
      : undefined;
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
      .then(() =>
        profile ? check(draft, drafts, ctrl.signal, profile) : check(draft, drafts, ctrl.signal)
      )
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
  }, [draft, drafts, run, verifyCatalogue, t, profile]);
  const errors = report?.issues.filter((p) => p.severity === 'error') ?? [];
  const warnings = report?.issues.filter((p) => p.severity === 'warning') ?? [];
  const name = filename(draft.label) + '.' + fmt.split('-')[0];
  const file = useMemo(
    () => (report?.ready && report.data ? new File([bytes(report.data)], name) : undefined),
    [report, name]
  );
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
        ? profile
          ? await buyerArchive(draft, drafts, report.sha256, signal, report.buyerSha256, profile)
          : await buyerArchive(draft, drafts, report.sha256, signal, report.buyerSha256)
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
      {canSetKind && (
        <small className="writerOption">
          {t(
            'Choose at most one export option. Clear the current option to switch.',
            'Wählen Sie höchstens eine Exportoption. Zum Wechseln die aktuelle Auswahl aufheben.'
          )}
        </small>
      )}
      {fmt.startsWith('aasx-') && (
        <label className="check writerOption">
          <input
            type="checkbox"
            checked={profile === 'basyx-java-explicit-order'}
            disabled={saving || profile === 'aasx-json-explicit-instance'}
            onChange={(e) =>
              chooseWriter(e.target.checked ? 'basyx-java-explicit-order' : undefined)
            }
          />
          {t(
            'BaSyx Java · Set omitted list order flags to true',
            'BaSyx Java · Fehlende Angaben zur Listenreihenfolge auf „true“ setzen'
          )}
        </label>
      )}
      {canSetKind && (
        <label className="check writerOption">
          <input
            type="checkbox"
            checked={profile === 'aasx-json-explicit-instance'}
            disabled={saving || profile === 'basyx-java-explicit-order'}
            onChange={(e) =>
              chooseWriter(e.target.checked ? 'aasx-json-explicit-instance' : undefined)
            }
          />
          {t(
            'Write the default instance kind for submodels that omit it',
            'Fehlende Instanzart bei Teilmodellen als „Instance“ ausgeben'
          )}
        </label>
      )}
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
          <ReviewHeading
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
          <OmittedFindings count={report.omittedIssues} />
          {errors.length > 0 && (
            <Problems items={errors} fix={fix} environment={draft.environment} />
          )}
          {/* The desktop app serves the Studio routes only. */}
          {!studioOnly && (
            <Suspense fallback={null}>
              <Meaning environment={draft.environment} />
            </Suspense>
          )}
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
                {report.writerProfile === 'aasx-json-explicit-instance' && (
                  <small>
                    {t('Instance kinds made explicit', 'Explizite Instanzarten')} ·{' '}
                    {report.explicitInstanceDefaults}
                  </small>
                )}
                {report.writerProfile === 'basyx-java-explicit-order' && (
                  <small>
                    BaSyx Java ·{' '}
                    {t('Order flags made explicit', 'Explizit gesetzte Reihenfolge-Flags')} ·{' '}
                    {report.explicitOrderDefaults}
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
          {file && (
            <PartType
              key={report.sha256}
              file={file}
              sha256={report.sha256!}
              target={target}
              name={filename(draft.label)}
            />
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
          {report.ready && exchange && !draft.buyer && (
            <Feedback
              kind="hint"
              message={t(
                'To propose this file for exchange, apply the buyer request first.',
                'Um diese Datei für den Austausch vorzuschlagen, zuerst die Kundenanfrage anwenden.'
              )}
            />
          )}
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
            {report.ready && exchange && (
              <button
                className="button light"
                disabled={saving || !draft.buyer}
                onClick={async () => {
                  const { data, sha256 } = report;
                  if (data && sha256 && (await currentReview()))
                    exchange({ name, sha256, data: bytes(data) });
                }}
              >
                <Icon name="link" />
                {t('Propose for exchange', 'Für Austausch vorschlagen')}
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

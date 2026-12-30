import { useEffect, useMemo, useRef, useState } from 'react';
import { checkBatch } from './api';
import { buyerFeedback } from './buyerRequest';
import { BatchChecklist } from './BuyerSummary';
import { download, saveJson } from './downloads';
import { bytes } from './fileData';
import { formats } from './language';
import { useText } from './locale';
import { MaterialIdentifiers } from './MaterialIdentifiers';
import { Findings, OmittedFindings } from './Problems';
import { ReviewHeading } from './ReviewHeading';
import type { BatchReport, Draft, VerifyCatalogue } from './types';
import { Feedback, Icon, Loading, Modal } from './ui';

interface Props {
  drafts: Draft[];
  visibleIds?: ReadonlySet<string>;
  verifyCatalogue: VerifyCatalogue;
  close: () => void;
  open: (d: Draft) => void;
}

export function BatchDialog(props: Props) {
  const { drafts, visibleIds } = props;
  // A result is positional. Discard the selection and cancel its operations
  // if any revision, catalogue order or visible membership has changed.
  const scope = useMemo(
    () => JSON.stringify(drafts.map((d) => [d.id, d.rev, visibleIds?.has(d.id)])),
    [drafts, visibleIds]
  );
  return <BatchReview key={scope} {...props} />;
}

function BatchReview({ drafts, visibleIds, verifyCatalogue, close, open }: Props) {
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
      if (signal.signal.aborted) return;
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
          <ReviewHeading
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
                <OmittedFindings count={item.report.omittedIssues} />
                {item.report.issues.length > 0 && <Findings items={item.report.issues} />}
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

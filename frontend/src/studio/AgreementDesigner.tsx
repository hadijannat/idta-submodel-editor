// SPDX-License-Identifier: MPL-2.0
import { useEffect, useRef, useState } from 'react';
import {
  bindRequest,
  emptyValue,
  maximumValues,
  prepareValues,
  type AgreementSource,
  type Prepared,
} from './agreedValues';
import { upload, validateBuyer } from './api';
import { buyerContract, requestSize } from './buyerContract';
import { buyerFeedback, BuyerProblem } from './buyerRequest';
import { confirmsFileSave, designPending } from './desktop';
import { download } from './downloads';
import { filename, size } from './fileData';
import { hash } from './integrity';
import { useText } from './locale';
import { Feedback, FilePicker, Modal } from './ui';
import './agreement.css';

type Issue = Extract<Prepared, { problem: unknown }>['problem'];
type Preview = { data: string; bytes: number; digest: string };
const fields = ['submodelId', 'semanticId', 'value', 'unitId'] as const;

export default function AgreementDesigner({ close }: { close: () => void }) {
  const t = useText();
  const [source, setSource] = useState<AgreementSource>();
  const [asset, setAsset] = useState('');
  const [rows, setRows] = useState([emptyValue()]);
  const [preview, setPreview] = useState<Preview>();
  const [problem, setProblem] = useState<Issue>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [requested, setRequested] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const job = useRef<AbortController | null>(null);
  const container = useRef<HTMLDivElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const dirty = !!asset || rows.length > 1 || Object.values(rows[0]).some(Boolean);
  const labels = {
    asset: t('Global asset ID', 'Globale Asset-ID'),
    submodelId: t('Submodel ID', 'Teilmodell-ID'),
    semanticId: t('Property semantic ID', 'Semantische ID der Eigenschaft'),
    value: t('Exact decimal value', 'Exakter Dezimalwert'),
    unitId: t('Unit ID', 'Einheiten-ID'),
  };
  useEffect(
    () => () => {
      job.current?.abort();
    },
    []
  );
  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = true;
    };
    designPending(true);
    window.addEventListener('beforeunload', warn);
    return () => {
      designPending(false);
      window.removeEventListener('beforeunload', warn);
    };
  }, [dirty]);
  useEffect(() => {
    if (source) heading.current?.focus();
  }, [source, preview]);
  function focus(key: string) {
    requestAnimationFrame(() =>
      container.current?.querySelector<HTMLElement>('#agreement-' + key)?.focus()
    );
  }
  function clear() {
    setError('');
    setProblem(undefined);
    setRequested(false);
  }
  function leave() {
    if (requested && confirmsFileSave) {
      close();
      return;
    }
    if (dirty) setConfirm(true);
    else {
      job.current?.abort();
      close();
    }
  }
  async function run(action: (signal: AbortSignal) => Promise<void>) {
    if (job.current) return;
    const pending = new AbortController();
    job.current = pending;
    setBusy(true);
    clear();
    try {
      await action(pending.signal);
    } catch (e) {
      if (!pending.signal.aborted) setError(buyerFeedback(e, t));
    } finally {
      if (job.current === pending) {
        job.current = null;
        if (!pending.signal.aborted) setBusy(false);
      }
    }
  }
  function choose(file: File) {
    if (dirty || job.current) return;
    setSource(undefined);
    void run(async (signal) => {
      if (!/\.json$/i.test(file.name) || file.size < 1 || file.size > buyerContract.requestBytes)
        throw new BuyerProblem(
          'Choose an original JSON request up to ' + requestSize + '.',
          'Eine JSON-Originalanfrage bis ' + requestSize + ' wählen.'
        );
      const bytes = new Uint8Array(await file.arrayBuffer());
      signal.throwIfAborted();
      // Validate a snapshot of the exact selected file. The agreement itself stays local.
      const original = await upload(
        new File([bytes], 'original.json', { type: 'application/json' }),
        'request',
        undefined,
        signal
      );
      signal.throwIfAborted();
      const bound = await bindRequest(bytes, original);
      signal.throwIfAborted();
      await validateBuyer(bound.buyer, signal);
      signal.throwIfAborted();
      setSource(bound);
    });
  }
  function explain(issue: Issue) {
    if (issue.at === 'size')
      return t(
        'Keep the agreement under ' + requestSize + '. Shorten identifiers or remove rows.',
        'Die Vereinbarung darf höchstens ' +
          requestSize +
          ' groß sein. IDs kürzen oder Zeilen entfernen.'
      );
    if (issue.at === 'rows')
      return t('Include 1 to 128 measurements.', '1 bis 128 Messwerte angeben.');
    const prefix =
      issue.index === undefined ? '' : t('Measurement ', 'Messwert ') + (issue.index + 1) + ' · ';
    if (issue.duplicate !== undefined)
      return (
        prefix +
        t(
          'This property already appears in measurement ',
          'Diese Eigenschaft steht bereits in Messwert '
        ) +
        (issue.duplicate + 1) +
        '.'
      );
    if (issue.at === 'value')
      return (
        prefix +
        t(
          'Enter a decimal with a point if needed, up to 128 characters. Do not include a unit.',
          'Dezimalwert mit höchstens 128 Zeichen eingeben. Bei Bedarf einen Punkt verwenden. Keine Einheit angeben.'
        )
      );
    return (
      prefix +
      labels[issue.at] +
      t(
        ' is required. Use up to 2,048 characters without spaces or control characters.',
        ' fehlt oder ist ungültig. Bis zu 2.048 Zeichen ohne Leerzeichen oder Steuerzeichen verwenden.'
      )
    );
  }
  function review() {
    if (!source || job.current) return;
    clear();
    const result = prepareValues(source.requestSha256, asset, rows);
    if ('problem' in result) {
      const issue = result.problem;
      setProblem(issue);
      focus(
        issue.index === undefined
          ? issue.at === 'asset'
            ? 'asset'
            : 'error'
          : issue.index + '-' + issue.at
      );
      return;
    }
    void run(async (signal) => {
      const digest = await hash(new TextEncoder().encode(result.data));
      signal.throwIfAborted();
      setPreview({ ...result, digest });
    });
  }
  function save() {
    if (!source || !preview) return;
    void run(async (signal) => {
      const name =
        filename(source.buyer.name + '-' + source.buyer.version) +
        '-' +
        preview.digest.slice(0, 12) +
        '.quantities.json';
      const ok = await download(name, preview.data, 'application/json');
      if (!signal.aborted) setRequested(ok);
    });
  }
  function input(k: keyof typeof labels, value: string, index?: number) {
    const id = 'agreement-' + (index === undefined ? '' : index + '-') + k;
    const bad = problem?.at === k && index === problem.index;
    return (
      <label className="field" key={k} htmlFor={id}>
        <span>{labels[k]}</span>
        <input
          id={id}
          type="text"
          autoComplete="off"
          autoCapitalize="none"
          spellCheck={false}
          required
          value={value}
          aria-invalid={bad || undefined}
          aria-describedby={bad ? 'agreement-error' : undefined}
          onChange={(event) => {
            clear();
            const next = event.currentTarget.value;
            if (index === undefined) setAsset(next);
            else setRows(rows.map((r, i) => (i === index ? { ...r, [k]: next } : r)));
          }}
        />
      </label>
    );
  }
  return (
    <Modal
      title={t('Agree values and units', 'Werte und Einheiten festlegen')}
      eyebrow={t('Buyer · Separate agreement', 'Einkauf · Separate Vereinbarung')}
      onClose={leave}
      wide
    >
      <div ref={container} className="agreement">
        {confirm && (
          <Modal
            title={t('Close this agreement?', 'Vereinbarung schließen?')}
            onClose={() => setConfirm(false)}
          >
            <p>
              {t(
                'These values are only in this window. Keep your downloaded copy before closing.',
                'Diese Werte stehen nur in diesem Fenster. Die heruntergeladene Kopie vor dem Schließen sichern.'
              )}
            </p>
            <div className="agreementActions">
              <button className="button primary" onClick={() => setConfirm(false)}>
                {t('Keep editing', 'Weiter bearbeiten')}
              </button>
              <button className="button light" onClick={close}>
                {t('Discard and close', 'Verwerfen und schließen')}
              </button>
            </div>
          </Modal>
        )}
        {!source && (
          <>
            <p>
              {t(
                'Choose the exact v2 request file you kept for an AASX delivery. Studio checks the request with the service. Values you enter here stay in this window until you download the agreement.',
                'Die aufbewahrte v2-Originalanfrage für eine AASX-Lieferung wählen. Studio prüft die Anfrage mit dem Dienst. Die eingegebenen Werte bleiben bis zum Download in diesem Fenster.'
              )}
            </p>
            <FilePicker
              accept=".json"
              label={t('Choose original request', 'Originalanfrage auswählen')}
              disabled={busy}
              onFiles={(files) => {
                if (files[0]) choose(files[0]);
              }}
            />
          </>
        )}
        {source && (
          <>
            <h3 ref={heading} tabIndex={-1}>
              {preview
                ? t('Review the agreement', 'Vereinbarung prüfen')
                : t('Define expected measurements', 'Erwartete Messwerte festlegen')}
            </h3>
            <div className="agreementSource">
              <strong>
                {source.buyer.name} · {source.buyer.version} · {source.buyer.format}
              </strong>
              <span>{t('Original request', 'Originalanfrage')} · SHA-256</span>
              <code>{source.requestSha256}</code>
            </div>
            {!preview ? (
              <fieldset disabled={busy} className="agreementEditor">
                <legend>
                  {t(
                    'Use the identifiers agreed with the supplier.',
                    'Mit dem Lieferanten vereinbarte IDs verwenden.'
                  )}
                </legend>
                <p>
                  {t(
                    'Enter each decimal exactly as expected, including any trailing zeros. For example, 6 and 6.0 differ. Use a point for fractions. Studio compares unit IDs without conversion.',
                    'Jeden Dezimalwert einschließlich der Nachkommastellen exakt angeben. 6 und 6.0 sind verschieden. Einen Dezimalpunkt verwenden. Studio vergleicht Einheiten-IDs ohne Umrechnung.'
                  )}
                </p>
                {input('asset', asset)}
                {rows.map((row, index) => (
                  <fieldset className="agreementItem" key={index}>
                    <legend>{t('Measurement ', 'Messwert ') + (index + 1)}</legend>
                    <div className="agreementFields">
                      {fields.map((k) => input(k, row[k], index))}
                    </div>
                    {rows.length > 1 && (
                      <button
                        className="textButton"
                        type="button"
                        onClick={() => {
                          clear();
                          setRows(rows.filter((_, i) => i !== index));
                          focus(Math.min(index, rows.length - 2) + '-submodelId');
                        }}
                      >
                        {t('Remove measurement ', 'Messwert entfernen · ') + (index + 1)}
                      </button>
                    )}
                  </fieldset>
                ))}
                <div id="agreement-error" tabIndex={-1}>
                  <Feedback message={problem ? explain(problem) : ''} />
                </div>
                <div className="agreementActions">
                  <button
                    className="button light"
                    type="button"
                    disabled={rows.length >= maximumValues}
                    onClick={() => {
                      clear();
                      setRows([...rows, emptyValue(rows[rows.length - 1].submodelId)]);
                      focus(rows.length + '-semanticId');
                    }}
                  >
                    {t('Add measurement', 'Messwert hinzufügen')}
                  </button>
                  <button className="button primary" type="button" onClick={review}>
                    {t('Review agreement', 'Vereinbarung prüfen')}
                  </button>
                </div>
              </fieldset>
            ) : (
              <>
                <p>
                  {t(
                    'Check every identifier, value and unit against the order. The file records expectations only. Retain the original request and agreement separately for incoming inspection.',
                    'Alle IDs, Werte und Einheiten mit dem Auftrag abgleichen. Die Datei enthält nur Erwartungen. Originalanfrage und Vereinbarung für die Wareneingangsprüfung getrennt aufbewahren.'
                  )}
                </p>
                <div>
                  <strong>{labels.asset}</strong>
                  <code>{asset}</code>
                </div>
                {rows.map((row, i) => (
                  <div className="agreementItem" key={i}>
                    <strong>{t('Measurement ', 'Messwert ') + (i + 1)}</strong>
                    <dl>
                      {fields.map((k) => (
                        <div key={k}>
                          <dt>{labels[k]}</dt>
                          <dd>
                            <code>{row[k]}</code>
                          </dd>
                        </div>
                      ))}
                    </dl>
                  </div>
                ))}
                <div className="agreementSource">
                  <span>
                    {t('Agreement', 'Vereinbarung')} · {size(preview.bytes)} · SHA-256
                  </span>
                  <code>{preview.digest}</code>
                </div>
                <div className="agreementActions">
                  <button
                    type="button"
                    disabled={busy}
                    className="button light"
                    onClick={() => {
                      clear();
                      setPreview(undefined);
                    }}
                  >
                    {t('Edit measurements', 'Messwerte bearbeiten')}
                  </button>
                  <button type="button" disabled={busy} className="button primary" onClick={save}>
                    {t('Download agreement', 'Vereinbarung herunterladen')}
                  </button>
                </div>
                {requested && (
                  <>
                    <Feedback
                      kind="ok"
                      message={
                        confirmsFileSave
                          ? t('Agreement saved.', 'Vereinbarung gespeichert.')
                          : t(
                              'Download requested. Check that the file is on disk before closing.',
                              'Download angefordert. Vor dem Schließen prüfen, ob die Datei gespeichert wurde.'
                            )
                      }
                    />
                    <button className="button light" onClick={close}>
                      {t('I have saved the agreement', 'Ich habe die Vereinbarung gesichert')}
                    </button>
                  </>
                )}
              </>
            )}
          </>
        )}
        {busy && <p role="status">{t('Working…', 'In Bearbeitung…')}</p>}
        <Feedback message={error} />
      </div>
    </Modal>
  );
}

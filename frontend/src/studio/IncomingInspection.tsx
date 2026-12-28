import { useEffect, useRef, useState } from 'react';
import { filename, size } from './fileData';
import { inspectDelivery } from './api';
import { saveJson } from './downloads';
import { buyerFeedback } from './buyerRequest';
import { useText } from './locale';
import { Control, Feedback, FilePicker, Icon, Modal } from './ui';
import InspectionResult from './InspectionResult';
import type { Buyer, Catalogue, Inspection, QuantityInspection } from './types';
import './inspection.css';

type Props = { catalogue: Catalogue; profiles: Buyer[]; close: () => void };

export default function IncomingInspection({ catalogue, profiles, close }: Props) {
  const t = useText();
  const [original, setOriginal] = useState<File>();
  const [saved, select] = useState('');
  const [product, setProduct] = useState<File>();
  const [includeAgreement, setIncludeAgreement] = useState(false);
  const [agreement, setAgreement] = useState<File>();
  const [report, setReport] = useState<Inspection | QuantityInspection>();
  const combined = report && 'studioQuantityInspection' in report ? report : undefined;
  const receipt = report && 'studioQuantityInspection' in report ? report.inspection : report;
  const wrongDelivery = product && !/\.zip$/i.test(product.name);
  const pendingAgreement = includeAgreement && (!agreement || !!saved || !!wrongDelivery);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const job = useRef<AbortController | null>(null);
  const checkButton = useRef<HTMLButtonElement>(null);

  useEffect(
    () => () => {
      job.current?.abort();
    },
    []
  );
  function cancel() {
    job.current?.abort();
    job.current = null;
    setBusy(false);
    setError('');
    setReport(undefined);
  }
  function choose(file?: File, index = '') {
    cancel();
    select(index);
    setAgreement(undefined);
    setOriginal(file);
  }
  function chooseSaved(index: string) {
    const value = index ? profiles[Number(index)] : undefined;
    choose(
      value
        ? new File(
            [JSON.stringify(value)],
            filename(value.name + '-' + value.version) + '.request.json',
            { type: 'application/json' }
          )
        : undefined,
      index
    );
  }
  async function inspect() {
    if (!original || !product || pendingAgreement || job.current) return;
    const controller = new AbortController();
    job.current = controller;
    setError('');
    setReport(undefined);
    setBusy(true);
    try {
      const result = await inspectDelivery(
        original,
        product,
        controller.signal,
        catalogue,
        includeAgreement ? agreement : undefined
      );
      if (!controller.signal.aborted) setReport(result);
    } catch (e) {
      if (!controller.signal.aborted) setError(buyerFeedback(e, t));
    } finally {
      if (job.current === controller) {
        job.current = null;
        setBusy(false);
      }
    }
  }

  return (
    <Modal
      title={t('Inspect delivery', 'Lieferung prüfen')}
      eyebrow={t('Incoming inspection', 'Wareneingangsprüfung')}
      onClose={close}
      wide
    >
      <div className="incoming">
        <p className="incomingIntro">
          {t(
            'Compare a supplier’s file with the request you kept. This check creates no draft and leaves your catalogue unchanged.',
            'Die Lieferantendatei mit der eigenen Originalanfrage vergleichen. Die Prüfung erstellt keinen Entwurf und ändert den Katalog nicht.'
          )}
        </p>
        <div className="incomingInputs">
          <section>
            <div className="inputTitle">
              <span>1</span>
              <h3>{t('Your original request', 'Ihre Originalanfrage')}</h3>
            </div>
            <p>
              {t(
                'Use the JSON from your order, never a copy from the delivery.',
                'JSON-Datei aus der eigenen Bestellung verwenden, keine Kopie aus der Lieferung.'
              )}
            </p>
            {profiles.length > 0 && (
              <label className="field">
                <span>{t('Saved revision', 'Gespeicherte Version')}</span>
                <select value={saved} onChange={(e) => chooseSaved(e.target.value)}>
                  <option value="">
                    {t('Choose a saved request…', 'Gespeicherte Anfrage wählen…')}
                  </option>
                  {profiles.map((p, i) => (
                    <option key={i} value={String(i)}>
                      {p.name} · v{p.version} · {p.schemaVersion === 1 ? 'v1' : 'v2'}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {original && (
              <FileName
                file={original}
                label={
                  saved
                    ? t('Saved revision', 'Gespeicherte Version')
                    : t('Original file', 'Originaldatei')
                }
                clear={() => choose()}
              />
            )}
            <FilePicker
              accept=".json,application/json"
              label={
                original
                  ? t('Replace request', 'Anfrage ersetzen')
                  : t('Choose request', 'Anfrage auswählen')
              }
              onFiles={(files) => choose(files[0])}
            />
          </section>
          <section>
            <div className="inputTitle">
              <span>2</span>
              <h3>{t('Supplier delivery', 'Lieferung des Lieferanten')}</h3>
            </div>
            <p>
              {t(
                'Choose an AASX, JSON, XML or single-product buyer ZIP. Studio checks the received bytes directly.',
                'AASX, JSON, XML oder ein Kunden-ZIP mit einem Produkt wählen. Studio prüft die empfangenen Bytes direkt.'
              )}
            </p>
            {product && (
              <FileName
                file={product}
                label={t('Delivery file', 'Lieferdatei')}
                clear={() => {
                  cancel();
                  setProduct(undefined);
                }}
              />
            )}
            <FilePicker
              accept=".aasx,.json,.xml,.zip"
              label={
                product
                  ? t('Replace delivery', 'Lieferung ersetzen')
                  : t('Choose delivery', 'Lieferung auswählen')
              }
              onFiles={(files) => {
                cancel();
                setProduct(files[0]);
              }}
            />
          </section>
        </div>
        <div className="quantityAgreement">
          <label className="check">
            <input
              type="checkbox"
              checked={includeAgreement}
              onChange={(event) => {
                cancel();
                setAgreement(undefined);
                setIncludeAgreement(event.currentTarget.checked);
              }}
            />
            {t('Check agreed values and units', 'Vereinbarte Werte und Einheiten prüfen')}
          </label>
          {includeAgreement && (
            <>
              <p>
                {t(
                  'Choose a separate quantity agreement from the buyer, up to 64 KiB. Studio compares decimal strings and unit identifiers exactly. It does not convert values.',
                  'Separate Messwertvereinbarung des Kunden bis 64 KiB wählen. Studio vergleicht Dezimalwerte als Zeichenfolge und Einheitenkennungen exakt. Es rechnet die Werte nicht um.'
                )}
              </p>
              {saved && (
                <p role="status">
                  {t(
                    'Choose the original JSON file for the exact order hash. A saved revision may have different bytes.',
                    'Für den genauen Hash die ursprüngliche JSON-Datei der Bestellung wählen. Eine gespeicherte Version kann andere Bytes enthalten.'
                  )}
                </p>
              )}
              {wrongDelivery && (
                <p role="status">
                  {t(
                    'For this check, choose the buyer ZIP containing an AASX.',
                    'Für diese Prüfung das Kunden-ZIP mit einer AASX-Datei wählen.'
                  )}
                </p>
              )}
              {agreement && (
                <FileName
                  file={agreement}
                  label={t('Quantity agreement', 'Messwertvereinbarung')}
                  clear={() => {
                    cancel();
                    setAgreement(undefined);
                  }}
                />
              )}
              <FilePicker
                accept=".json,application/json"
                label={
                  agreement
                    ? t('Replace agreement', 'Vereinbarung ersetzen')
                    : t('Choose agreement', 'Vereinbarung auswählen')
                }
                onFiles={(files) => {
                  cancel();
                  setAgreement(files[0]);
                }}
              />
            </>
          )}
        </div>
        <div className="inspectionActions">
          {busy ? (
            <>
              <span role="status">
                {t('Checking the selected files…', 'Ausgewählte Dateien werden geprüft…')}
              </span>
              <button
                type="button"
                className="button light"
                onClick={() => {
                  cancel();
                  requestAnimationFrame(() => checkButton.current?.focus());
                }}
              >
                {t('Cancel', 'Abbrechen')}
              </button>
            </>
          ) : (
            <button
              type="button"
              className="button primary"
              disabled={!product || !original || pendingAgreement}
              ref={checkButton}
              onClick={() => void inspect()}
            >
              <Icon name="shield" />
              {report ? t('Inspect again', 'Erneut prüfen') : t('Inspect files', 'Dateien prüfen')}
            </button>
          )}
        </div>
        <Feedback message={error} />
        {report && receipt && (
          <InspectionResult
            receipt={receipt}
            quantity={combined?.quantity}
            fromLibrary={Boolean(saved)}
            catalogue={catalogue}
            save={() =>
              void saveJson(
                filename(receipt.buyer.name + '-' + receipt.buyer.version) +
                  (combined ? '.quantities.inspection.json' : '.inspection.json'),
                { ...report, originalSource: saved ? 'saved' : 'file' }
              )
            }
          />
        )}
      </div>
    </Modal>
  );
}

function FileName({ file, label, clear }: { file: File; label: string; clear: () => void }) {
  const t = useText();
  return (
    <div className="receivedFile">
      <Icon name="file" />
      <div className="flex">
        <strong>{file.name}</strong>
        <small>
          {label} · {size(file.size)}
        </small>
      </div>
      <Control icon="close" onClick={clear} title={t('Remove ', 'Entfernen · ') + file.name} />
    </div>
  );
}

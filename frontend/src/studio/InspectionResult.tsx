import { useEffect, useRef } from 'react';
import { size } from './fileData';
import { formats, requirementLabels } from './language';
import { useText } from './locale';
import { MaterialIdentifiers } from './MaterialIdentifiers';
import { Findings } from './Problems';
import BuyerSummary from './BuyerSummary';
import TermChanges from './TermChanges';
import { Icon } from './ui';
import type { Catalogue, Inspection, QuantityCheck, QuantityFailure } from './types';

type Props = {
  receipt: Inspection;
  quantity?: QuantityCheck;
  fromLibrary: boolean;
  catalogue: Catalogue;
  save: () => void;
};

export default function InspectionResult({
  receipt: r,
  quantity,
  fromLibrary,
  catalogue,
  save,
}: Props) {
  const t = useText();
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    heading.current?.focus({ preventScroll: true });
    heading.current?.closest('section')?.scrollIntoView({ block: 'start' });
  }, []);
  const { buyer, reader } = r;
  const passed = r.passed && (!quantity || quantity.passed);
  const result = passed
    ? r.issues.length
      ? t('Passed with advice', 'Bestanden mit Hinweisen')
      : t('Requirements met', 'Anforderungen erfüllt')
    : t('Delivery blocked', 'Lieferung gesperrt');
  const message = {
    matched: t(
      'The enclosed request matches your original.',
      'Die beigelegte Anfrage stimmt mit dem Original überein.'
    ),
    different: t(
      'The enclosed request has different terms. Your original governed this check.',
      'Die beigelegte Anfrage weicht ab. Geprüft wurde anhand des Originals.'
    ),
    missing: t(
      'This ZIP has no request to compare. The product was checked against your original.',
      'Dieses ZIP enthält keine Anfrage zum Vergleich. Das Produkt wurde anhand des Originals geprüft.'
    ),
    bare: t(
      'Product checked against your original. There was no delivery ZIP to compare.',
      'Produkt anhand des Originals geprüft. Kein Kunden-ZIP zum Vergleich vorhanden.'
    ),
  };
  const basis = {
    'xml-namespace': t('XML namespace', 'XML-Namensraum'),
    'delivery-report': t('Version declared in ZIP', 'Versionsangabe im ZIP'),
    'buyer-request': t('Version from your request', 'Version aus Ihrer Anfrage'),
  };
  const reading = {
    passed: t('Matched', 'Übereinstimmung'),
    'not-tested': t('Not run', 'Nicht ausgeführt'),
    unreadable: t('Could not read', 'Nicht lesbar'),
    different: t('Differences found', 'Abweichungen'),
  };
  const errors = r.issues.filter((i) => i.severity === 'error');
  const warnings = r.issues.filter((i) => i.severity === 'warning');
  return (
    <section className="inspectionResult" aria-label={t('Inspection result', 'Prüfergebnis')}>
      <div className={'receiptHeader ' + (passed ? 'accepted' : 'blocked')}>
        <Icon name={passed ? 'check' : 'alert'} size={23} />
        <div className="flex">
          <h3 ref={heading} tabIndex={-1}>
            {result}
          </h3>
          <p>{message[r.requestMatch]}</p>
        </div>
        <button type="button" className="button light" onClick={save}>
          <Icon name="download" />
          {t('Save inspection', 'Prüfbericht speichern')}
        </button>
      </div>
      {quantity ? (
        <QuantityResult check={quantity} />
      ) : (
        <p className="quantityScope">
          {t(
            'No separate agreement for values and units was checked.',
            'Es wurde keine separate Vereinbarung zu Werten und Einheiten geprüft.'
          )}
        </p>
      )}
      <dl className="receiptFacts">
        <div>
          <dt>{t('Received', 'Empfangen')}</dt>
          <dd>
            AAS {r.target} · {formats[r.format]}
            <small>{basis[r.targetBasis]}</small>
          </dd>
        </div>
        <div>
          <dt>{t('Product', 'Produkt')}</dt>
          <dd>
            {size(r.size)}
            <small>
              {r.templates.length} {t('submodels', 'Teilmodelle')} · {r.parts.length}{' '}
              {t('file parts', 'Dateiteile')}
            </small>
          </dd>
        </div>
        <div>
          <dt>{t('Independent reader', 'Unabhängiger Leser')}</dt>
          <dd>
            {reading[reader.status]}
            <small>
              {reader.engine ??
                t('AASX only, after required checks', 'Nur AASX nach Pflichtprüfungen')}
            </small>
          </dd>
        </div>
      </dl>
      {errors.length > 0 && (
        <div>
          <h4>
            {t('Blocking findings', 'Sperrgründe')} ({errors.length})
          </h4>
          <Findings items={errors} />
        </div>
      )}
      {warnings.length > 0 && (
        <div>
          <h4>
            {t('Advice', 'Hinweise')} ({warnings.length})
          </h4>
          <Findings items={warnings} />
        </div>
      )}
      {r.omittedIssues > 0 && (
        <p>
          {r.omittedIssues}{' '}
          {t(
            'additional findings omitted. Correct the listed findings and check again.',
            'weitere Befunde ausgeblendet. Angezeigte Befunde korrigieren und erneut prüfen.'
          )}
        </p>
      )}
      {r.enclosed && r.requestMatch === 'different' && (
        <TermChanges source={buyer} current={r.enclosed} received />
      )}
      {buyer.schemaVersion === 2 ? (
        <BuyerSummary
          buyer={buyer}
          catalogue={catalogue}
          results={r.requirements}
          digest={r.buyerSha256}
        />
      ) : (
        <div className="buyerTerms">
          <div className="termHeader">
            <h3>
              {buyer.name} · v{buyer.version}
            </h3>
            <span className="termFormat">
              AAS {buyer.target} · {formats[buyer.format]}
            </span>
          </div>
          <div className="termConditions">
            {[
              buyer.template === 'any'
                ? t('Any template', 'Beliebige Vorlage')
                : 'Digital Nameplate 4.0',
              ...buyer.require.map((c) => t(...requirementLabels[c])),
              ...buyer.languages,
            ].join(' · ')}
          </div>
          <small className="termHash mono">
            {t('Request', 'Anfrage')} · SHA-256 · {r.buyerSha256}
          </small>
        </div>
      )}
      <MaterialIdentifiers rows={r.materialIdDifferences} />
      <details className="receiptEvidence">
        <summary>{t('File hashes and identifiers', 'Datei-Hashes und Kennungen')}</summary>
        <p>
          {t(
            'SHA-256 identifies the selected bytes. The request fingerprint above uses the checked terms without formatting.',
            'SHA-256 identifiziert die ausgewählten Bytes. Der Fingerabdruck oben bezieht sich auf die geprüften Vorgaben ohne Formatierung.'
          )}
        </p>
        <dl>
          <div>
            <dt>
              {fromLibrary
                ? t(
                    'Saved revision (serialized for this check)',
                    'Gespeicherte Version (für diese Prüfung serialisiert)'
                  )
                : t('Original request file', 'Originaldatei der Anfrage')}
            </dt>
            <dd>{r.original.sha256}</dd>
          </div>
          {quantity && (
            <div>
              <dt>{t('Quantity agreement', 'Messwertvereinbarung')}</dt>
              <dd>{quantity.agreementSha256}</dd>
            </div>
          )}
          {r.input.kind === 'zip' && (
            <div>
              <dt>{t('Buyer ZIP', 'Kunden-ZIP')}</dt>
              <dd>{r.input.sha256}</dd>
            </div>
          )}
          <div>
            <dt>{t('Received product', 'Empfangenes Produkt')}</dt>
            <dd>{r.sha256}</dd>
          </div>
          {r.parts.map((part) => (
            <div key={part.path}>
              <dt>
                {part.path} · {part.media}
              </dt>
              <dd>{part.sha256}</dd>
            </div>
          ))}
          <div>
            <dt>{t('Identifiers', 'Kennungen')}</dt>
            <dd>{r.ids.join(' · ')}</dd>
          </div>
          <div>
            <dt>{t('Model check', 'Modellprüfung')}</dt>
            <dd>
              {r.engine} · {r.checkedAt}
            </dd>
          </div>
        </dl>
      </details>
      <p className="receiptScope">
        <Icon name="info" size={17} />
        {t(
          'Unsigned inspection. Verify the sender separately. The saved report includes the order terms and identifiers. It contains no product or attachment bytes.',
          'Unsignierte Prüfung. Den Absender separat prüfen. Der Bericht enthält Vorgaben und Kennungen. Produkt- und Anhangsdateien sind nicht enthalten.'
        )}
      </p>
    </section>
  );
}

function QuantityResult({ check }: { check: QuantityCheck }) {
  const t = useText();
  const reasons: Record<QuantityFailure['reason'], string> = {
    'asset-mismatch': t(
      'The asset differs from the agreement.',
      'Das Asset weicht von der Vereinbarung ab.'
    ),
    'inspection-or-reader-failed': t(
      'Quantities could not be checked. Resolve the inspection or reader failure first.',
      'Messwerte konnten nicht geprüft werden. Zuerst den Prüf- oder Lesefehler beheben.'
    ),
    missing: t('Property missing.', 'Merkmal fehlt.'),
    ambiguous: t('More than one property matches.', 'Mehrere Merkmale stimmen überein.'),
    'property-type': t(
      'Property type or reference differs.',
      'Merkmaltyp oder Referenz weicht ab.'
    ),
    'value-mismatch': t('Decimal value differs.', 'Dezimalwert weicht ab.'),
    'unit-mismatch': t('Unit identifier differs.', 'Einheitenkennung weicht ab.'),
  };
  return (
    <section className="quantityAgreement">
      <h4>{t('Agreed values and units', 'Vereinbarte Werte und Einheiten')}</h4>
      {check.passed ? (
        <p>
          {t(
            'All agreed values and units match.',
            'Alle vereinbarten Werte und Einheiten stimmen überein.'
          )}
        </p>
      ) : (
        <ul>
          {check.failures.map((failure, i) => (
            <li key={i}>
              {'index' in failure && (
                <strong>
                  {t('Item ', 'Position ')}
                  {failure.index + 1} ·{' '}
                </strong>
              )}
              {reasons[failure.reason]}
            </li>
          ))}
        </ul>
      )}
      <p>
        {t('Items in the buyer agreement', 'Positionen in der Kundenvereinbarung')} ·{' '}
        {check.expected}
      </p>
    </section>
  );
}

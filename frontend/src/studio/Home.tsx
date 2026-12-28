import type { ImportHead } from './importUndo';
import { can } from './webSession';
import { useContext } from 'react';
import { standalone } from './runtime';
import { Language, useText } from './locale';
import { dialogTrigger } from './dialogTrigger';
import { Icon } from './ui';
import type { QuickCode } from './types';
import { guideCodes } from './types';
import { guideIcon, starts } from './quickStarts';
import ProductList, { type ProductListProps } from './ProductList';
import pump from './pump.svg';
import './home.css';

interface Props extends ProductListProps {
  onNew: (code?: QuickCode | 'all') => void;
  onBrowse: () => void;
  onExample: () => void;
  onOpen: () => void;
  onBuyer: () => void;
  onDesign: () => void;
  onAgreement: () => void;
  onInspect: () => void;
  lastImport?: ImportHead;
  onUndoImport: () => void;
  onBackup: () => void;
}

export default function Home({
  drafts,
  catalogue,
  onEdit,
  onNew,
  onBrowse,
  onExample,
  onOpen,
  onImport,
  onBuyer,
  onDesign,
  onAgreement,
  onInspect,
  onBatch,
  onDelete,
  lastImport,
  onUndoImport,
  onBackup,
}: Props) {
  const t = useText();
  const locale = useContext(Language);
  if (!can('author'))
    return (
      <main className="container buyerLanding">
        <div className="overline">{t('Buyer workspace', 'Kundenbereich')}</div>
        <h1 id="studio-heading" tabIndex={-1}>
          {t('Orders and deliveries', 'Anfragen und Lieferungen')}
        </h1>
        {can('issue') && (
          <section className="card">
            <h2>{t('Prepare an order', 'Anfrage vorbereiten')}</h2>
            <p>
              {t(
                'Choose the exact guide versions and the requirements for your supplier. Keep the original request for inspection.',
                'Die genauen Vorlagenversionen und Anforderungen für den Lieferanten wählen. Die Originalanfrage für die Prüfung aufbewahren.'
              )}
            </p>
            <div className="row gap-sm wrap">
              <button className="button primary" onClick={dialogTrigger(onDesign)}>
                {t('Design requirements', 'Anforderungen gestalten')}
              </button>
              <button className="button light" onClick={dialogTrigger(onAgreement)}>
                {t('Agree values and units', 'Werte und Einheiten festlegen')}
              </button>
            </div>
          </section>
        )}
        {can('inspect') && (
          <section className="card">
            <h2>{t('Check a delivery', 'Lieferung kontrollieren')}</h2>
            <p>
              {t(
                'Compare the supplied file with your original request. Keep the delivery and the inspection report together.',
                'Die Lieferung mit der Originalanfrage vergleichen. Lieferung und Prüfbericht zusammen aufbewahren.'
              )}
            </p>
            <button className="button primary" onClick={dialogTrigger(onInspect)}>
              {t('Inspect delivery', 'Lieferung prüfen')}
            </button>
          </section>
        )}
      </main>
    );
  const sample = drafts.find((d) => d.example);
  return (
    <main className="container home">
      <div className="pageHeading">
        <div>
          <div className="overline">{t('Workspace', 'Arbeitsbereich')}</div>
          <h1 id="studio-heading" tabIndex={-1}>
            {t('Products', 'Produkte')}
          </h1>
        </div>
        <div className="row gap-sm wrap">
          {can('issue') && (
            <button className="button light designLaunch" onClick={dialogTrigger(onDesign)}>
              <Icon name="list" />
              {t('Design requirements', 'Anforderungen gestalten')}
            </button>
          )}
          {can('issue') && (
            <button className="button light" onClick={dialogTrigger(onAgreement)}>
              {t('Agree values and units', 'Werte und Einheiten festlegen')}
            </button>
          )}
          {can('inspect') && (
            <button className="button light inspectLaunch" onClick={dialogTrigger(onInspect)}>
              <Icon name="shield" />
              {t('Inspect delivery', 'Lieferung prüfen')}
            </button>
          )}
          <button className="button light browseIdta" onClick={dialogTrigger(onBrowse)}>
            <Icon name="layers" />
            {t('IDTA catalogue', 'IDTA-Katalog')}
          </button>
          <button className="button light" onClick={dialogTrigger(onOpen)}>
            <Icon name="folder" />
            {t('Open file', 'Datei öffnen')}
          </button>
          <button className="button primary" onClick={dialogTrigger(onNew)}>
            <Icon name="plus" />
            {t('New product', 'Neues Produkt')}
          </button>
        </div>
      </div>
      <button className="textButton" onClick={dialogTrigger(onBackup)}>
        <Icon name={drafts.length ? 'download' : 'upload'} size={16} />
        {drafts.length ? t('Back up products…', 'Produkte sichern…') :
          t('Restore products…', 'Produkte wiederherstellen…')}
      </button>
      {lastImport && (
        <div className="lastImport row gap-sm wrap spread">
          <div className="importSource">
            <strong>
              {t('Imported rows', 'Importierte Zeilen')} · {lastImport.rows.length}
            </strong>
            <span> {lastImport.source}</span>
          </div>
          <button className="button light" onClick={dialogTrigger(onUndoImport)}>
            {t('Undo last import…', 'Letzten Import rückgängig machen…')}
          </button>
        </div>
      )}
      {!drafts.length ? (
        <>
          <div className="startGrid">
            <section className="welcome">
              <div className="exampleBadge">
                <span className="tealDot" />
                {t('Working example · Pump P-402', 'Übungsbeispiel · Pumpe P-402')}
              </div>
              <div className="heroDrawing">
                <img
                  src={pump}
                  alt={t('Illustration of the example pump', 'Abbildung der Beispielpumpe')}
                />
                <span className="drawingLine" />
                <span className="illustrationTag">P-402</span>
              </div>
              <div className="welcomeCopy">
                <div className="overline">
                  IDTA 02006 <span>·</span> v4.0
                </div>
                <h2>{t('Digital Nameplate', 'Digitales Typenschild')}</h2>
                <p>
                  {t(
                    'Confirm the postal code from the supplier sheet, review the pump against Buyer A’s request and download the AASX.',
                    'Postleitzahl aus der Tabelle bestätigen, die Pumpe nach den Vorgaben von Kunde A prüfen und die AASX-Datei herunterladen.'
                  )}
                </p>
                <button className="button teal" onClick={onExample}>
                  {t('Open example', 'Beispiel öffnen')}
                  <Icon name="arrow" />
                </button>
              </div>
            </section>
            <section className="card tasks">
              <h2>{t('Start with your data', 'Mit eigenen Daten starten')}</h2>
              {(
                [
                  [
                    'shield',
                    t('Check a file', 'Datei prüfen'),
                    t(
                      'Inspect an AASX, JSON, XML or buyer ZIP',
                      'AASX, JSON, XML oder Kunden-ZIP untersuchen'
                    ),
                    onOpen,
                  ],
                  [
                    'table',
                    t('Import a catalogue', 'Katalog importieren'),
                    t(
                      'Map CSV or Excel columns and preview each product',
                      'CSV- oder Excel-Spalten zuordnen und Produkte prüfen'
                    ),
                    onImport,
                  ],
                  [
                    'inbox',
                    t('Respond to a request', 'Anfrage bearbeiten'),
                    t(
                      'Load a buyer request or choose delivery rules',
                      'Kundenanfrage laden oder Lieferregeln festlegen'
                    ),
                    onBuyer,
                  ],
                ] as const
              ).map(([icon, title, sub, fn]) => (
                <button key={icon} className="task" onClick={dialogTrigger(fn)}>
                  <span className="taskIcon">
                    <Icon name={icon} size={21} />
                  </span>
                  <span className="flex">
                    <strong>{title}</strong>
                    <small>{sub}</small>
                  </span>
                  <Icon name="right" size={17} />
                </button>
              ))}
            </section>
          </div>
          <section className="quickStarts" aria-labelledby="quick-starts-title">
            <div className="quickHeading">
              <h2 id="quick-starts-title">
                {t('Start with a template', 'Mit einer Vorlage starten')}
              </h2>
              <button
                type="button"
                className="textButton"
                onClick={dialogTrigger(() => onNew('all'))}
              >
                {t('Browse all guides', 'Alle Vorlagen ansehen')} ({Object.keys(catalogue).length})
                <Icon name="arrow" size={16} />
              </button>
            </div>
            <div className="quickOptions">
              {guideCodes.map((key) => (
                <button key={key} type="button" onClick={dialogTrigger(() => onNew(key))}>
                  <span className="quickCode">
                    <Icon name={guideIcon(key)} size={17} /> IDTA {key}
                  </span>
                  <strong>{starts[key][locale === 'en' ? 0 : 1]}</strong>
                  <span className="quickVersion">
                    v{catalogue[key].version}
                    <Icon name="arrow" size={15} />
                  </span>
                </button>
              ))}
            </div>
          </section>
        </>
      ) : (
        <ProductList
          drafts={drafts}
          catalogue={catalogue}
          onEdit={onEdit}
          onImport={onImport}
          onBatch={onBatch}
          onDelete={onDelete}
        />
      )}
      <div className="footerLine">
        <span>
          <Icon name="lock" size={15} />
          {standalone
            ? t(
                'This Mac stores your drafts and processes your files locally.',
                'Entwürfe und Dateien werden lokal auf diesem Mac verarbeitet.'
              )
            : t(
                'Drafts stay in this browser. Files are processed by your editor service.',
                'Entwürfe bleiben im Browser. Der Editor-Dienst verarbeitet die Dateien.'
              )}
        </span>
        {!standalone && (
          <a
            className="textButton"
            href="/studio-assets/project-notice.txt"
            target="_blank"
            rel="noopener noreferrer"
          >
            {t('Licence and source', 'Lizenz und Quellcode')}
          </a>
        )}
        {drafts.length > 0 && (
          <div className="row wrap gap-md">
            <button className="textButton" onClick={dialogTrigger(onBuyer)}>
              <Icon name="inbox" size={16} />
              {t('Respond to a request', 'Anfrage bearbeiten')}
            </button>
            <button className="textButton" onClick={sample ? () => onEdit(sample) : onExample}>
              {t('Open example', 'Beispiel öffnen')}
              <Icon name="arrow" size={15} />
            </button>
          </div>
        )}
      </div>
    </main>
  );
}

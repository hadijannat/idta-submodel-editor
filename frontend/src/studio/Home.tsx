import { useContext, useMemo, useRef, useState } from 'react';
import { standalone } from './api';
import { Language, useText } from './locale';
import { codeOf, nameplate, titleFor } from './model';
import { titles } from './language';
import { dialogTrigger } from './dialogTrigger';
import { Control, Icon } from './ui';
import type { Catalogue, Draft, Locale, QuickCode } from './types';
import { guideCodes } from './types';
import { guideIcon, starts } from './quickStarts';
import { filterProducts, indexProducts, type ProductScope } from './productIndex';
import pump from './pump.svg';
import './home.css';

interface Props {
  drafts: Draft[];
  catalogue: Catalogue;
  onEdit: (d: Draft) => void;
  onNew: (code?: QuickCode | 'all') => void;
  onBrowse: () => void;
  onExample: () => void;
  onOpen: () => void;
  onImport: () => void;
  onBuyer: () => void;
  onBatch: (visible?: ReadonlySet<string>) => void;
  onDelete: (d: Draft) => void;
}
function when(stamp: number, locale: Locale) {
  const date = new Date(stamp);
  return new Intl.DateTimeFormat(locale, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date);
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
  onBatch,
  onDelete,
}: Props) {
  const t = useText();
  const locale = useContext(Language);
  const [query, setQuery] = useState('');
  const [scope, setScope] = useState<ProductScope>('all');
  const [hideExamples, setHideExamples] = useState(false);
  const search = useRef<HTMLInputElement>(null);
  const list = useMemo(() => indexProducts(drafts, catalogue), [drafts, catalogue]);
  const shown = hideExamples ? list.filter(({ d }) => !d.example) : list;
  const filtered = filterProducts(shown, query, scope);
  const countsByStatus = { input: 0, pending: 0, ready: 0 };
  for (const { status } of shown) countsByStatus[status]++;
  const counts = [
    ['all', t('All products', 'Alle Produkte'), shown.length],
    ['input', t('Needs input', 'Eingabe fehlt'), countsByStatus.input],
    ['pending', t('Review pending', 'Prüfung ausstehend'), countsByStatus.pending],
    ['ready', t('Ready to check', 'Prüfbereit'), countsByStatus.ready],
  ] as const;
  function reset() {
    setScope('all');
    setQuery('');
    setHideExamples(false);
    search.current?.focus();
  }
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
        <>
          <div className="productFilters">
            <div
              className="productScopes"
              role="group"
              aria-label={t('Filter products', 'Produkte filtern')}
            >
              {counts.map(([key, title, count]) => (
                <button
                  key={key}
                  type="button"
                  aria-pressed={scope === key}
                  onClick={() => setScope(key)}
                >
                  {title} <span>{count}</span>
                </button>
              ))}
            </div>
            {sample && (
              <label className="row gap-sm">
                <input
                  type="checkbox"
                  checked={hideExamples}
                  onChange={(e) => setHideExamples(e.target.checked)}
                />
                {t('Hide examples', 'Beispiele ausblenden')}
              </label>
            )}
          </div>
          <div className="workbar">
            <label className="search">
              <Icon name="search" />
              <input
                type="search"
                ref={search}
                aria-label={t('Find a product', 'Produkt suchen')}
                placeholder={t(
                  'Find a product, asset ID or buyer',
                  'Produkt, Anlagen-ID oder Kunde suchen'
                )}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </label>
            <span className="productCount" role="status">
              {filtered.length} {t('of', 'von')} {list.length}{' '}
              {list.length === 1 ? t('product', 'Produkt') : t('products', 'Produkten')}
            </span>
            <div className="spacer" />
            <button className="button light" onClick={dialogTrigger(onImport)}>
              <Icon name="table" />
              {t('Import data', 'Daten importieren')}
            </button>
            <button
              className="button teal"
              disabled={!filtered.length}
              onClick={dialogTrigger(() =>
                onBatch(
                  filtered.length === drafts.length
                    ? undefined
                    : new Set(filtered.map(({ d }) => d.id))
                )
              )}
            >
              <Icon name="layers" />
              {t('Check catalogue', 'Katalog prüfen')}
            </button>
          </div>
          <section className="card productTable">
            <div className="productHeader">
              <span>{t('Product', 'Produkt')}</span>
              <span>{t('Buyer', 'Kunde')}</span>
              <span>{t('Draft status', 'Entwurfsstatus')}</span>
              <span>{t('Last edit', 'Letzte Änderung')}</span>
              <span />
            </div>
            {filtered.map(({ d, issues, status }) => {
              const sm = nameplate(d) ?? d.environment.submodels?.[0];
              const code = codeOf(catalogue, sm);
              return (
                <div key={d.id} className="productLine">
                  <button className="productOpen" onClick={() => onEdit(d)}>
                    <span className="row">
                      <span className="thumb">
                        {d.example ? <img src={pump} alt="" /> : <Icon name="cube" size={25} />}
                      </span>
                      <span className="flex">
                        <strong>{d.label}</strong>
                        <small>
                          {code
                            ? titles(catalogue[code])[locale === 'en' ? 0 : 1]
                            : titleFor(catalogue, sm)}
                          {(d.environment.submodels?.length ?? 0) > 1
                            ? ' +' + ((d.environment.submodels?.length ?? 1) - 1)
                            : ''}
                          {d.example ? t(' · Example', ' · Beispiel') : ''}
                        </small>
                      </span>
                    </span>
                    <span>{d.buyer?.name || '—'}</span>
                    <span>
                      {status === 'input' ? (
                        <span className="badge amber">
                          {issues.length} {t('to fix', 'offen')}
                        </span>
                      ) : status === 'pending' ? (
                        <span className="badge neutral">
                          {t('Review pending', 'Prüfung ausstehend')}
                        </span>
                      ) : (
                        <span className="badge">{t('Ready to check', 'Prüfbereit')}</span>
                      )}
                    </span>
                    <span className="date">{when(d.updated, locale)}</span>
                  </button>
                  <Control
                    icon="delete"
                    title={t('Remove ', 'Entfernen ') + d.label}
                    onClick={dialogTrigger(() => onDelete(d))}
                  />
                </div>
              );
            })}
            {!filtered.length && (
              <div className="empty">
                {t(
                  'No matching drafts. Try a different name or filter.',
                  'Kein passender Entwurf. Filter oder Suchbegriff ändern.'
                )}
                <button type="button" className="textButton" onClick={reset}>
                  {t('Clear filters', 'Filter zurücksetzen')}
                </button>
              </div>
            )}
          </section>
        </>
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

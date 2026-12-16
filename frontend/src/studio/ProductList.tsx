import { memo, useContext, useMemo, useRef, useState } from 'react';
import { Language, useText } from './locale';
import { dialogTrigger } from './dialogTrigger';
import { Control, Icon } from './ui';
import type { Catalogue, Draft } from './types';
import { filterProducts, indexProducts, type ProductScope } from './productIndex';
import pump from './pump.svg';

export interface ProductListProps {
  drafts: Draft[];
  catalogue: Catalogue;
  onEdit: (d: Draft) => void;
  onImport: () => void;
  onBatch: (visible?: ReadonlySet<string>) => void;
  onDelete: (d: Draft) => void;
}

type RowProps = Pick<ProductListProps, 'onEdit' | 'onDelete'> & {
  row: ReturnType<typeof indexProducts>[number];
  dates: Intl.DateTimeFormat;
};

const ProductRow = memo(function ProductRow({ row, onEdit, onDelete, dates }: RowProps) {
  const { d, issues, status, heading } = row;
  const t = useText();
  const locale = useContext(Language);
  return (
    <div className="productLine">
      <button className="productOpen" onClick={() => onEdit(d)}>
        <span className="row">
          <span className="thumb">
            {d.example ? <img src={pump} alt="" /> : <Icon name="cube" size={25} />}
          </span>
          <span className="flex">
            <strong>{d.label}</strong>
            <small>
              {heading[locale === 'en' ? 0 : 1]}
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
            <span className="badge neutral">{t('Review pending', 'Prüfung ausstehend')}</span>
          ) : (
            <span className="badge">{t('Ready to check', 'Prüfbereit')}</span>
          )}
        </span>
        <span className="date">{dates.format(d.updated)}</span>
      </button>
      <Control
        icon="delete"
        title={t('Remove ', 'Entfernen ') + d.label}
        onClick={dialogTrigger(() => onDelete(d))}
      />
    </div>
  );
});

export default function ProductList({
  drafts,
  catalogue,
  onEdit,
  onImport,
  onBatch,
  onDelete,
}: ProductListProps) {
  const t = useText();
  const locale = useContext(Language);
  const dates = useMemo(
    () =>
      new Intl.DateTimeFormat(locale, {
        month: 'short',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
      }),
    [locale]
  );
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
  return (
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
        {drafts.some((d) => d.example) && (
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
              filtered.length === drafts.length ? undefined : new Set(filtered.map(({ d }) => d.id))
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
        {filtered.map((row) => (
          <ProductRow key={row.d.id} row={row} dates={dates} onEdit={onEdit} onDelete={onDelete} />
        ))}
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
  );
}

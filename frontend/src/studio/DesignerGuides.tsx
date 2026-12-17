import { useContext, useMemo, useState } from 'react';
import { Language, useText } from './locale';
import { titles } from './language';
import { keyFor } from './model';
import { quickSearch } from './libraryIndex';
import { guideIcon } from './quickStarts';
import { guideTerms, releaseName } from './designer';
import { Control, Icon } from './ui';
import type { BuyerRequest, Catalogue, Code, GuideTerms } from './types';

export function Pages({
  page,
  count,
  select,
  limit,
}: {
  page: number;
  count: number;
  select: (page: number) => void;
  limit: number;
}) {
  const t = useText();
  if (count <= limit) return null;
  const pages = Math.ceil(count / limit);
  return (
    <div className="designPages">
      <Control
        icon="back"
        title={t('Previous results', 'Vorherige Treffer')}
        disabled={!page}
        onClick={() => select(page - 1)}
      />
      <select
        aria-label={t('Result range', 'Trefferbereich')}
        value={page}
        onChange={(e) => select(Number(e.target.value))}
      >
        {Array.from({ length: pages }, (_, i) => (
          <option value={i} key={i}>
            {i * limit + 1}–{Math.min(count, (i + 1) * limit)} / {count}
          </option>
        ))}
      </select>
      <Control
        icon="arrow"
        title={t('Next results', 'Nächste Treffer')}
        disabled={page + 1 >= pages}
        onClick={() => select(page + 1)}
      />
    </div>
  );
}

export default function DesignerGuides({
  buyer,
  catalogue,
  change,
  edit,
}: {
  buyer: BuyerRequest;
  catalogue: Catalogue;
  change: (patch: Partial<BuyerRequest>) => void;
  edit: (key: Code) => void;
}) {
  const t = useText();
  const locale = useContext(Language);
  const [query, search] = useState('');
  const [page, show] = useState(0);
  const [removing, remove] = useState<Code>();
  const entries = useMemo(() => {
    const include = quickSearch(catalogue, query);
    return Object.values(catalogue)
      .filter((g) => include(keyFor(g)))
      .sort((a, b) => {
        const quick = Number('key' in a) - Number('key' in b);
        return quick || keyFor(a).localeCompare(keyFor(b), 'en', { numeric: true });
      });
  }, [catalogue, query]);
  const selected = new Map(buyer.guides.map((g) => [g.guide, g]));
  const limit = 12;
  function drop(key: Code) {
    change({ guides: buyer.guides.filter((g) => g.guide !== key) });
    remove(undefined);
  }
  function toggle(key: Code) {
    const current = selected.get(key);
    if (!current) change({ guides: [...buyer.guides, guideTerms(key, catalogue)] });
    else if (current.rules.length) remove(key);
    else drop(key);
  }
  function title(g: GuideTerms) {
    return titles(catalogue[g.guide])[locale === 'de' ? 1 : 0];
  }
  return (
    <div className="designColumns">
      <section className="designPane">
        <div className="designHeading">
          <h3>{t('Select IDTA guides', 'IDTA-Vorlagen auswählen')}</h3>
          <span className="badge neutral" role="status">
            {entries.length} / {Object.keys(catalogue).length}
          </span>
        </div>
        <label className="designSearch">
          <Icon name="search" />
          <input
            type="search"
            aria-label={t('Search guides', 'Vorlagen suchen')}
            placeholder={t(
              'Name, IDTA number, version or concept',
              'Name, IDTA-Nummer, Version oder Begriff'
            )}
            value={query}
            onChange={(e) => {
              search(e.target.value);
              show(0);
            }}
          />
        </label>
        <div className="designResults" key={page}>
          {entries.slice(page * limit, (page + 1) * limit).map((entry) => {
            const code = keyFor(entry);
            const checked = selected.has(code);
            return (
              <button
                type="button"
                className="designOption"
                key={code}
                aria-pressed={checked}
                onClick={() => toggle(code)}
              >
                <span className="designGlyph">
                  <Icon name={guideIcon(code)} size={18} />
                </span>
                <span>
                  <strong>{titles(entry)[locale === 'de' ? 1 : 0]}</strong>
                  <small>{releaseName({ guide: code, version: entry.version })}</small>
                </span>
                <Icon name={checked ? 'check' : 'plus'} size={18} />
              </button>
            );
          })}
          {!entries.length && (
            <p className="designHint">
              {t(
                'Try a different title, number or version.',
                'Anderen Titel, andere Nummer oder Version probieren.'
              )}
            </p>
          )}
        </div>
        <Pages count={entries.length} page={page} select={show} limit={limit} />
      </section>
      <section className="designPane selectedGuides">
        <div className="designHeading">
          <h3>{t('Required submodels', 'Erforderliche Teilmodelle')}</h3>
          <span className="badge">{buyer.guides.length}</span>
        </div>
        <p className="designHint">
          {t(
            'Each guide requires a matching submodel. Add field rules in the next step, or keep the template checks alone.',
            'Jede Vorlage verlangt ein passendes Teilmodell. Im nächsten Schritt können Sie Feldregeln ergänzen oder nur die Vorlagenprüfungen verwenden.'
          )}
        </p>
        {!buyer.guides.length ? (
          <div className="designEmpty">
            <Icon name="layers" size={31} />
            <b>{t('Choose your first guide', 'Erste Vorlage auswählen')}</b>
            <span>
              {t(
                'For a pump, start with Digital Nameplate 4.0.',
                'Für eine Pumpe eignet sich das digitale Typenschild 4.0.'
              )}
            </span>
          </div>
        ) : (
          <div className="designSelections">
            {removing && selected.has(removing) && (
              <div className="designNotice" role="alert">
                <strong>
                  {t(
                    'Remove this guide and its rules?',
                    'Diese Vorlage und ihre Regeln entfernen?'
                  )}
                </strong>
                <span>
                  {releaseName(selected.get(removing)!)} · {title(selected.get(removing)!)}
                </span>
                <div className="row gap-sm wrap">
                  <button className="button light small" onClick={() => remove(undefined)}>
                    {t('Keep guide', 'Vorlage behalten')}
                  </button>
                  <button className="button dangerButton small" onClick={() => drop(removing)}>
                    {t('Remove guide and rules', 'Vorlage und Regeln entfernen')}
                  </button>
                </div>
              </div>
            )}
            {buyer.guides.map((g) => (
              <div className="designSelection" key={g.guide}>
                <button type="button" onClick={() => edit(g.guide)}>
                  <small>{releaseName(g)}</small>
                  <strong>{title(g)}</strong>
                  <span>
                    {g.rules.length
                      ? g.rules.length +
                        ' ' +
                        (g.rules.length === 1
                          ? t('field rule', 'Feldregel')
                          : t('field rules', 'Feldregeln'))
                      : t('Set field rules', 'Feldregeln festlegen')}{' '}
                    <Icon name="arrow" size={14} />
                  </span>
                </button>
                <Control
                  title={t('Remove ', 'Entfernen · ') + releaseName(g)}
                  icon="close"
                  onClick={() => toggle(g.guide)}
                />
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}

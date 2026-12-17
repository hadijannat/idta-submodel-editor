import { useContext, useEffect, useMemo, useState } from 'react';
import { getBuyerFields } from './api';
import { buyerFeedback } from './buyerRequest';
import { fieldIndex, fieldTitle, releaseName, replaceRule } from './designer';
import { Language, useText } from './locale';
import { titles } from './language';
import { matches } from './releaseSearch';
import { Feedback, Icon, Loading } from './ui';
import { Pages } from './DesignerGuides';
import DesignerRule from './DesignerRule';
import type { BuyerRequest, BuyerField, Catalogue, Code, GuideTerms } from './types';

interface Props {
  buyer: BuyerRequest;
  count: number;
  catalogue: Catalogue;
  group: GuideTerms;
  choose: (code: Code) => void;
  change: (buyer: BuyerRequest) => void;
  initialField?: string;
}

function FieldBrowser({
  buyer,
  group,
  change,
  fields,
  count,
  initialField,
}: Pick<Props, 'buyer' | 'group' | 'change' | 'initialField' | 'count'> & {
  fields: BuyerField[];
}) {
  const locale = useContext(Language);
  const t = useText();
  const limit = 24;
  const [query, search] = useState('');
  const [requested, only] = useState(false);
  const [current, select] = useState(initialField);
  const [page, show] = useState(() =>
    Math.max(0, Math.floor(fields.findIndex((f) => f.field === initialField) / limit))
  );
  const rules = useMemo(() => new Map(group.rules.map((r) => [r.field, r])), [group.rules]);
  const index = useMemo(() => fields.map((row) => ({ row, text: fieldIndex(row) })), [fields]);
  const filterRules = requested ? rules : undefined;
  const hits = useMemo(() => {
    const filtered = index.filter(
      ({ row, text }) => (!filterRules || filterRules.has(row.field)) && matches(text, query)
    );
    // A copied path can also occur as the suffix of a nested field.
    const exact = filtered.findIndex(({ row }) => row.field === query.trim());
    if (exact > 0) filtered.unshift(...filtered.splice(exact, 1));
    return filtered;
  }, [index, filterRules, query]);
  const active = Math.min(page, Math.max(0, Math.ceil(hits.length / limit) - 1));
  const visible = hits.slice(active * limit, (active + 1) * limit);
  const field = (visible.find((f) => f.row.field === current) ?? visible[0])?.row;
  return (
    <div className="designColumns fieldWorkbench">
      <section className="designPane">
        <label className="designSearch">
          <Icon name="search" />
          <input
            type="search"
            aria-label={t('Find a field', 'Feld suchen')}
            placeholder={t(
              'Field, path, unit or concept ID',
              'Feld, Pfad, Einheit oder Begriffs-ID'
            )}
            value={query}
            onChange={(e) => {
              search(e.target.value);
              show(0);
              select(undefined);
            }}
          />
        </label>
        <div className="designHeading">
          <span role="status">
            {hits.length} / {fields.length} {t('positions', 'Positionen')}
          </span>
          <label className="check">
            <input
              type="checkbox"
              checked={requested}
              onChange={(e) => {
                only(e.target.checked);
                show(0);
                select(undefined);
              }}
            />
            {t('With rules', 'Mit Regeln')} ({group.rules.length})
          </label>
        </div>
        <div className="designResults designFieldList" key={active}>
          {visible.map(({ row }) => (
            <button
              type="button"
              className="designOption"
              aria-pressed={field === row}
              key={row.field}
              onClick={() => select(row.field)}
            >
              <span>
                <strong>{fieldTitle(row, locale)}</strong>
                <small className="mono">{row.field}</small>
              </span>
              {row.unavailableReason ? (
                <span className="badge amber">{t('Unavailable', 'Nicht verfügbar')}</span>
              ) : rules.has(row.field) ? (
                <span className="badge">{t('Rule', 'Regel')}</span>
              ) : (
                <Icon name="right" size={16} />
              )}
            </button>
          ))}
          {!visible.length && (
            <p className="designHint">
              {t(
                'No matching fields. Try a shorter search or clear the filter.',
                'Keine passenden Felder. Suche kürzen oder Filter entfernen.'
              )}
            </p>
          )}
        </div>
        <Pages
          count={hits.length}
          page={active}
          limit={limit}
          select={(i) => {
            show(i);
            select(undefined);
          }}
        />
      </section>
      {field ? (
        <DesignerRule
          field={field}
          key={field.field}
          count={count}
          rule={rules.get(field.field)}
          set={(rule) => change(replaceRule(buyer, group.guide, field.field, rule))}
        />
      ) : (
        <div className="designEmpty">
          <Icon name="search" />
          {t('Select a field to edit a rule.', 'Für eine Regel ein Feld auswählen.')}
        </div>
      )}
    </div>
  );
}

// Keep two verified selections while switching guides in this step. Leaving
// the step or replacing the catalogue discards the cache and its field data.
function fieldReader(catalogue: Catalogue) {
  const recent = new Map<Code, BuyerField[]>();
  return async (code: Code, signal: AbortSignal) => {
    const cached = recent.get(code);
    if (cached) return cached;
    const { fields } = await getBuyerFields(code, catalogue, signal);
    if (!signal.aborted) {
      if (recent.size === 2) recent.delete([...recent.keys()][0]);
      recent.set(code, fields);
    }
    return fields;
  };
}

function LoadFields(props: Props & { read: ReturnType<typeof fieldReader> }) {
  const { group, read } = props;
  const t = useText();
  const [fields, setFields] = useState<BuyerField[]>();
  const [error, setError] = useState('');
  const [attempt, retry] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    void read(group.guide, signal)
      .then((data) => {
        if (!signal.aborted) setFields(data);
      })
      .catch((problem) => {
        if (!signal.aborted) setError(buyerFeedback(problem, t));
      });
    return () => controller.abort();
  }, [group.guide, read, t, attempt]);
  if (error)
    return (
      <div className="designNotice">
        <Feedback message={error} />
        <button
          className="button light"
          onClick={() => {
            setError('');
            retry(attempt + 1);
          }}
        >
          {t('Retry', 'Erneut versuchen')}
        </button>
      </div>
    );
  if (!fields)
    return <Loading label={t('Verifying the field catalogue…', 'Feldkatalog wird geprüft…')} />;
  return <FieldBrowser {...props} fields={fields} />;
}

export default function DesignerFields(props: Props) {
  const { buyer, group, choose, catalogue } = props;
  const read = useMemo(() => fieldReader(catalogue), [catalogue]);
  const locale = useContext(Language);
  const t = useText();
  return (
    <section className="designPane">
      <label className="field">
        <span>{t('Selected guide', 'Gewählte Vorlage')}</span>
        <select value={group.guide} onChange={(e) => choose(e.target.value as Code)}>
          {buyer.guides.map((g) => (
            <option key={g.guide} value={g.guide}>
              {releaseName(g)} · {titles(catalogue[g.guide])[locale === 'de' ? 1 : 0]} (
              {g.rules.length})
            </option>
          ))}
        </select>
      </label>
      <LoadFields read={read} key={group.guide} {...props} />
    </section>
  );
}

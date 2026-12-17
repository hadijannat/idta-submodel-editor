import { useContext, useState } from 'react';
import { Language, useText } from './locale';
import { formats, label, requirementLabels, titles } from './language';
import { operators, ruleCount } from './buyerRequest';
import { DelayedDetails, Icon } from './ui';
import type {
  BuyerRequest,
  Catalogue,
  Code,
  FieldRule,
  GuideResult,
  Issue,
  RuleResult,
} from './types';
import './buyer.css';

type Props = {
  buyer: BuyerRequest;
  catalogue?: Catalogue;
  results?: GuideResult[];
  fix?: (issue: Issue) => void;
  edit?: (code: Code, field: string) => void;
  digest?: string;
};

function Line({
  rule,
  result,
  fix,
  edit,
}: {
  rule: FieldRule;
  result?: RuleResult;
  fix?: Props['fix'];
  edit?: () => void;
}) {
  const t = useText();
  const locale = useContext(Language);
  const field = rule.field.split('.').pop()!;
  const title = label(field.replace(/\[\]$/, ''), locale);
  const blocking = rule.severity === 'required';
  return (
    <li className="termLine">
      <div className="termName">
        <strong>{title}</strong>
        <small className="mono">{rule.field}</small>
      </div>
      <div className="termDescription">
        <div>
          {t(...operators[rule.operator])}{' '}
          {rule.values.map((value, i) => (
            <span className="termValue" key={i}>
              {value}
            </span>
          ))}
        </div>
        <small>
          {blocking ? t('Required', 'Pflicht') : t('Recommended', 'Empfohlen')} ·{' '}
          {rule.scope === 'any'
            ? t('At least one per submodel', 'Mindestens einmal je Teilmodell')
            : t('Every occurrence', 'Jedes Vorkommen')}
        </small>
        {rule.note && <p className="termNote">{rule.note}</p>}
      </div>
      {edit && (
        <button className="textButton small" onClick={edit}>
          <Icon name="edit" size={14} />
          {t('Edit rule', 'Regel bearbeiten')}
        </button>
      )}
      {result && (
        <div className="termOutcome">
          <strong className={result.passed ? 'met' : blocking ? 'unmet' : 'advice'}>
            {result.passed
              ? t('Met', 'Erfüllt')
              : blocking
                ? t('Unmet', 'Offen')
                : t('Advisory', 'Hinweis')}
          </strong>
          {result.checked > 0 && (
            <small>
              {result.satisfied}/{result.checked} {t('matched', 'passend')}
              {result.missing > 0 && ' · ' + result.missing + t(' missing', ' fehlen')}
            </small>
          )}
          {!result.passed && result.path && fix && (
            <button
              type="button"
              className="textButton small"
              onClick={() =>
                fix({
                  group: 'buyer',
                  severity: blocking ? 'error' : 'warning',
                  path: result.path,
                  message: rule.field,
                })
              }
            >
              {t('Go to field', 'Zum Feld')} <Icon name="arrow" size={14} />
            </button>
          )}
        </div>
      )}
    </li>
  );
}

export default function BuyerSummary({ buyer, catalogue, results, fix, digest, edit }: Props) {
  const t = useText();
  const locale = useContext(Language);
  const [openOnly, setOpenOnly] = useState(false);
  const count = ruleCount(buyer);
  const required = buyer.guides.reduce(
    (sum, g) => sum + g.rules.filter((r) => r.severity === 'required').length,
    0
  );
  const satisfied = results?.reduce((sum, g) => sum + g.rules.filter((r) => r.passed).length, 0);
  const missing = results?.filter((g) => !g.matches).length ?? 0;
  const hidePasses = results && openOnly && (satisfied !== count || missing > 0);
  const conditions = [
    ...(buyer.template === '02006-4.0'
      ? [t('Digital Nameplate 4.0', 'Digitales Typenschild 4.0')]
      : []),
    ...buyer.require.map((r) => t(...requirementLabels[r])),
    ...(buyer.languages.length
      ? [t('Product name', 'Produktname') + ' · ' + buyer.languages.join(', ')]
      : []),
  ];
  return (
    <section className="buyerTerms" aria-label={t('Request checklist', 'Prüfliste der Anfrage')}>
      <div className="termHeader">
        <div>
          <div className="overline">
            {t('Buyer request', 'Kundenanfrage')} ·{' '}
            <span className="termVersion">v{buyer.version}</span>
          </div>
          <h3>{buyer.name}</h3>
        </div>
        <span className="termFormat">
          AAS {buyer.target} · {formats[buyer.format]}
        </span>
      </div>
      <div className="termStats">
        <span>
          <b>{buyer.guides.length}</b>{' '}
          {buyer.guides.length === 1 ? t('guide', 'Vorlage') : t('guides', 'Vorlagen')}
        </span>
        {results ? (
          <>
            <span>
              <b>
                {satisfied}/{count}
              </b>{' '}
              {count === 1 ? t('rule met', 'Regel erfüllt') : t('rules met', 'Regeln erfüllt')}
            </span>
            {!!missing && (
              <span className="unmet">
                <b>{missing}</b>{' '}
                {missing === 1
                  ? t('guide missing', 'Vorlage fehlt')
                  : t('guides missing', 'Vorlagen fehlen')}
              </span>
            )}
            {(satisfied !== count || missing > 0) && (
              <label className="check">
                <input
                  type="checkbox"
                  checked={openOnly}
                  onChange={(e) => setOpenOnly(e.target.checked)}
                />
                {t('Unmet only', 'Nur offene')}
              </label>
            )}
          </>
        ) : (
          <>
            <span>
              <b>{required}</b>{' '}
              {required === 1
                ? t('required rule', 'Pflichtregel')
                : t('required rules', 'Pflichtregeln')}
            </span>
            <span>
              <b>{count - required}</b>{' '}
              {count - required === 1
                ? t('recommendation', 'Empfehlung')
                : t('recommendations', 'Empfehlungen')}
            </span>
          </>
        )}
      </div>
      {conditions.length > 0 && (
        <div className="termConditions">
          <b>{t('Package terms', 'Paketvorgaben')}</b> · {conditions.join(' · ')}
        </div>
      )}
      <div className="termSet">
        {buyer.guides.map((group, i) => {
          const guide = catalogue?.[group.guide];
          const summary = results?.[i];
          const missing = summary?.matches === 0;
          const passed = summary?.rules.every((item) => item.passed);
          if (hidePasses && !missing && passed) return null;
          const title = guide ? titles(guide)[locale === 'de' ? 1 : 0] : group.guide.split('@')[0];
          return (
            <div key={group.guide} className="termGroup">
              <div className="termTitle">
                <div>
                  <small>
                    IDTA {group.guide.split('@')[0]} · v{group.version}
                    {group.guide.endsWith('~pea') ? ' · PEA' : ''}
                  </small>
                  <h4>{title}</h4>
                </div>
                {summary && (
                  <span className={missing ? 'unmet' : 'termCount'}>
                    {missing
                      ? t('Missing guide', 'Vorlage fehlt')
                      : summary.matches + t(' matched', ' vorhanden')}
                  </span>
                )}
                {missing && fix && (
                  <button
                    type="button"
                    className="textButton small"
                    onClick={() =>
                      fix({ path: group.guide, message: title, group: 'buyer', severity: 'error' })
                    }
                  >
                    {t('Add guide', 'Vorlage ergänzen')}
                    <Icon name="plus" size={15} />
                  </button>
                )}
              </div>
              {group.rules.length === 0 ? (
                <p className="termOnly">
                  {t(
                    'Supply this submodel. Its template checks apply.',
                    'Dieses Teilmodell liefern. Die Vorlagenprüfungen gelten.'
                  )}
                </p>
              ) : (
                <ul>
                  {group.rules.map((r, j) => {
                    const outcome = summary?.rules[j];
                    if (hidePasses && outcome?.passed) return null;
                    return (
                      <Line
                        key={r.field}
                        rule={r}
                        result={outcome}
                        fix={fix}
                        edit={edit ? () => edit(group.guide, r.field) : undefined}
                      />
                    );
                  })}
                </ul>
              )}
            </div>
          );
        })}
      </div>
      {digest && (
        <small className="termHash mono">
          {t('Request', 'Anfrage')} · SHA-256 · {digest}
        </small>
      )}
    </section>
  );
}

// A catalogue can have 100 rows of up to 256 rules. Mount the checklist
// only while a supplier is reading that row.
export function BatchChecklist(props: Props) {
  const t = useText();
  return (
    <DelayedDetails title={t('Request checklist', 'Prüfliste der Anfrage')}>
      <BuyerSummary {...props} />
    </DelayedDetails>
  );
}

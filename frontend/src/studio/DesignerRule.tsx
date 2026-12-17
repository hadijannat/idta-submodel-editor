import { buyerContract as limits } from './buyerContract';
import { useContext } from 'react';
import { Language, useText } from './locale';
import { operators } from './buyerRequest';
import { changeOperator, fieldTitle, ruleProblem } from './designer';
import { Control, Icon } from './ui';
import type { BuyerField, FieldRule, Operator } from './types';

type Props = {
  field: BuyerField;
  rule?: FieldRule;
  count: number;
  set: (value?: FieldRule) => void;
};

function ValueControls({
  field,
  rule,
  change,
}: {
  field: BuyerField;
  rule: FieldRule;
  change: (values: string[]) => void;
}) {
  const t = useText();
  const { operator, values } = rule;
  if (operator === 'present' || operator === 'https')
    return (
      <p className="designHint">
        {operator === 'present'
          ? t(
              'The supplier must provide a meaningful value for this position.',
              'An dieser Position ist ein aussagekräftiger Wert erforderlich.'
            )
          : t(
              'Checks the HTTPS address without visiting the link.',
              'Prüft die HTTPS-Adresse, ohne den Link aufzurufen.'
            )}
      </p>
    );
  const list = operator === 'oneOf' || operator === 'languages' || operator === 'mediaTypes';
  const limit = limits.operators[operator].max;
  const choices =
    operator === 'mediaTypes' ? field.mediaTypes : operator === 'between' ? [] : field.choices;
  const title =
    operator === 'languages'
      ? t('Language', 'Sprache')
      : operator === 'mediaTypes'
        ? t('Media type', 'Medientyp')
        : t('Value', 'Wert');
  const bound = [t('Minimum', 'Untergrenze'), t('Maximum', 'Obergrenze')];
  const hint = operator === 'languages' ? 'de-DE' : operator === 'mediaTypes' ? 'image/png' : '';
  const lines = field.valueType === 'xs:string' && !hint && operator !== 'between';
  const update = (i: number, value: string) => change(values.map((v, j) => (i === j ? value : v)));
  return (
    <div className="designValues">
      {values.map((v, i) => {
        const name = operator === 'between' ? bound[i] : title + (list ? ' ' + (i + 1) : '');
        return (
          <div className="designValue" key={i}>
            <label className="field">
              <span>
                {name}
                {field.unit && ' · ' + field.unit}
              </span>
              {choices.length > 0 ? (
                <select value={v} onChange={(e) => update(i, e.target.value)}>
                  <option value="">{t('Choose a value', 'Wert wählen')}</option>
                  {choices.map((choice) => (
                    <option
                      key={choice}
                      value={choice}
                      disabled={choice !== v && values.includes(choice)}
                    >
                      {choice.trim() === choice ? choice : JSON.stringify(choice)}
                    </option>
                  ))}
                </select>
              ) : lines ? (
                <textarea rows={2} value={v} onChange={(e) => update(i, e.target.value)} />
              ) : (
                <input
                  type="text"
                  spellCheck={false}
                  value={v}
                  placeholder={hint}
                  onChange={(e) => update(i, e.target.value)}
                />
              )}
            </label>
            {list && values.length > 1 && (
              <Control
                icon="close"
                title={t('Remove ', 'Entfernen · ') + name}
                onClick={() => change(values.filter((_, j) => i !== j))}
              />
            )}
          </div>
        );
      })}
      {list && values.length < Math.min(limit, choices.length || limit) && (
        <button type="button" className="textButton" onClick={() => change([...values, ''])}>
          <Icon name="plus" size={15} />
          {operator === 'languages'
            ? t('Add language', 'Sprache hinzufügen')
            : operator === 'mediaTypes'
              ? t('Add media type', 'Medientyp hinzufügen')
              : t('Add value', 'Wert hinzufügen')}
        </button>
      )}
      {operator === 'languages' && (
        <small>
          {t(
            'Every specified language is checked. Regional tags are distinct.',
            'Jede angegebene Sprache wird geprüft. Regionale Sprachcodes zählen separat.'
          )}
        </small>
      )}
      {operator === 'mediaTypes' && (
        <small>
          {t(
            'Use lowercase media types without parameters.',
            'Medientypen kleingeschrieben und ohne Parameter angeben.'
          )}
        </small>
      )}
      {operator === 'between' && (
        <small>
          {t(
            'Both limits are included. Use a decimal point.',
            'Beide Grenzen zählen mit. Dezimalpunkt verwenden.'
          )}
        </small>
      )}
      {(operator === 'oneOf' || operator === 'equals') && (
        <small>
          {t(
            'The text must match exactly, including spaces and leading zeros.',
            'Die Schreibweise muss mit Leerzeichen und führenden Nullen genau übereinstimmen.'
          )}
        </small>
      )}
    </div>
  );
}

export default function DesignerRule({ field, rule, count, set }: Props) {
  const t = useText();
  const locale = useContext(Language);
  const title = fieldTitle(field, locale);
  const problem = rule && ruleProblem(rule, t);
  const values = field.bounds?.map(String).join(' – ');
  const flags = [
    values && t('Allowed range', 'Wertebereich') + ' ' + values,
    field.nonNegative && t('Non-negative', 'Nicht negativ'),
    field.canIdentifier && t('CAN identifier', 'CAN-Kennung'),
    field.durationPrecision && t('Limited duration precision', 'Begrenzte Zeitauflösung'),
    field.discriminator && t('Depends on ', 'Abhängig von ') + field.discriminator,
    field.requiredNames.length > 0 &&
      t('Required names', 'Erforderliche Namen') + ' · ' + field.requiredNames.join(', '),
  ].filter(Boolean);
  return (
    <section className="designPane designRule" aria-label={t('Rule editor', 'Regel bearbeiten')}>
      <div>
        <div className="designHeading">
          <h3>{title}</h3>
          {rule && (
            <Control
              icon="delete"
              title={t('Remove rule', 'Regel entfernen')}
              onClick={() => set()}
            />
          )}
        </div>
        <small className="mono designPath">{field.field}</small>
      </div>
      <div className="designFacts">
        <span>
          {field.modelType}
          {field.valueType && ' · ' + field.valueType}
        </span>
        {field.unit && <span>{field.unit}</span>}
        {field.repeated && <span>{t('Can repeat', 'Wiederholbar')}</span>}
        {field.minimum !== null && (
          <span>
            {t('Cardinality', 'Kardinalität')} {field.minimum}…{field.maximum ?? '∞'}
          </span>
        )}
      </div>
      {field.semanticId && (
        <details className="designConcept">
          <summary>{t('Concept ID', 'Begriffs-ID')}</summary>
          <small className="mono">{field.semanticId}</small>
        </details>
      )}
      {flags.length > 0 && <p className="designHint">{flags.join(' · ')}</p>}
      {!!field.alternatives.length && (
        <p className="designNotice">
          {t(
            'This field is part of an exclusive choice. Use one branch per occurrence.',
            'Dieses Feld gehört zu einer exklusiven Auswahl. Pro Vorkommen nur einen Zweig verwenden.'
          )}{' '}
          {field.alternatives.map((a) => a.branch).join(' · ')}
        </p>
      )}
      {field.unavailableReason ? (
        <p className="designNotice">
          {t(
            'This position has conflicting types in the published template and cannot be required.',
            'Für diese Position sind widersprüchliche Typen veröffentlicht. Sie kann nicht gefordert werden.'
          )}
        </p>
      ) : !rule ? (
        <>
          <p className="designHint">
            {t(
              'Add a rule to specify what the supplier should deliver. Each position accepts one rule.',
              'Legen Sie mit einer Regel fest, was geliefert werden soll. Pro Position ist eine Regel möglich.'
            )}
          </p>
          <button
            className="button teal"
            disabled={count >= limits.maxRules}
            onClick={() =>
              set({
                field: field.field,
                operator: 'present',
                values: [],
                severity: 'required',
                scope: 'every',
                note: '',
              })
            }
          >
            <Icon name="plus" />
            {count >= limits.maxRules
              ? t(
                  `${limits.maxRules}-rule limit reached`,
                  `Grenze von ${limits.maxRules} Regeln erreicht`
                )
              : t('Add rule', 'Regel hinzufügen')}
          </button>
        </>
      ) : (
        <>
          <label className="field">
            <span>{t('Condition', 'Bedingung')}</span>
            <select
              value={rule.operator}
              onChange={(e) => set(changeOperator(rule, e.target.value as Operator))}
            >
              {field.operators.map((op) => (
                <option value={op} key={op}>
                  {t(...operators[op])}
                </option>
              ))}
            </select>
          </label>
          <ValueControls field={field} rule={rule} change={(values) => set({ ...rule, values })} />
          <div className="designPair">
            <label className="field">
              <span>{t('Priority', 'Priorität')}</span>
              <select
                value={rule.severity}
                onChange={(e) =>
                  set({ ...rule, severity: e.target.value as FieldRule['severity'] })
                }
              >
                <option value="required">{t('Required', 'Pflicht')}</option>
                <option value="recommended">{t('Recommended', 'Empfohlen')}</option>
              </select>
            </label>
            <label className="field">
              <span>{t('Scope', 'Geltungsbereich')}</span>
              <select
                value={rule.scope}
                onChange={(e) => set({ ...rule, scope: e.target.value as FieldRule['scope'] })}
              >
                <option value="every">{t('Every occurrence', 'Jedes Vorkommen')}</option>
                <option value="any">{t('At least one', 'Mindestens einmal')}</option>
              </select>
            </label>
          </div>
          <p className="designHint">
            {rule.severity === 'required'
              ? t(
                  'An unmet rule blocks delivery.',
                  'Eine unerfüllte Regel blockiert die Lieferung.'
                )
              : t(
                  'An unmet rule produces advice.',
                  'Eine unerfüllte Regel ergibt einen Hinweis.'
                )}{' '}
            {rule.scope === 'any'
              ? t(
                  'At least one occurrence must match in each submodel.',
                  'In jedem Teilmodell muss mindestens ein Vorkommen passen.'
                )
              : t(
                  'All occurrences in each matching submodel are checked.',
                  'In jedem passenden Teilmodell werden alle Vorkommen geprüft.'
                )}
          </p>
          <label className="field">
            <span>{t('Note for the supplier', 'Hinweis für den Lieferanten')}</span>
            <textarea
              rows={2}
              aria-label={t('Note for the supplier', 'Hinweis für den Lieferanten')}
              value={rule.note}
              onChange={(e) => set({ ...rule, note: e.target.value })}
            />
            <small>
              {Array.from(rule.note).length}/{limits.maxNote}
            </small>
          </label>
          {problem && (
            <p className="designHint" role="status">
              {problem}
            </p>
          )}
        </>
      )}
    </section>
  );
}

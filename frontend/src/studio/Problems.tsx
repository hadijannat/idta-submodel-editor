import { useId } from 'react';
import { useText } from './locale';
import { children } from './modelTree';
import { Icon, DelayedDetails } from './ui';
import type { Element, Environment, Issue } from './types';

// A list member has no idShort of its own. Only describe a complete match
// in the reviewed model. Keep the server path for navigation and support.
function listMemberLabel(
  environment: Environment | undefined,
  issue: Issue,
  t: ReturnType<typeof useText>
) {
  if (!environment || issue.group !== 'template' || !issue.path) return;
  const [root, ...steps] = issue.path.split('.');
  const match = /^submodels\[(0|[1-9]\d*)\]$/.exec(root);
  if (!match) return;
  const index = Number(match[1]);
  const sub = environment.submodels?.[index];
  if (sub?.modelType !== 'Submodel') return;
  const names = [sub.idShort || t('Submodel ', 'Teilmodell ') + (index + 1)];
  let node: Element = sub;
  let member = false;
  for (const step of steps) {
    const part = /^(submodelElements|value|statements)\[(0|[1-9]\d*)\]$/.exec(step);
    if (!part) return;
    const key =
      node.modelType === 'Submodel'
        ? 'submodelElements'
        : node.modelType === 'Entity'
          ? 'statements'
          : 'value';
    if (key !== part[1]) return;
    const offset = Number(part[2]);
    const entries = children(node);
    if (!Array.isArray(entries)) return;
    const next = entries[offset];
    if (!next?.modelType) return;
    member = node.modelType === 'SubmodelElementList';
    if (member) names.push(t('Item ', 'Eintrag ') + (offset + 1));
    else if (next.idShort) names.push(next.idShort);
    else return;
    node = next;
  }
  return member ? names.join(' / ') : undefined;
}

export function Problems({
  items,
  fix,
  environment,
}: {
  items: Issue[];
  fix?: (issue: Issue) => void;
  environment?: Environment;
}) {
  const prefix = useId();
  const t = useText();
  const labels = items.map((issue) => listMemberLabel(environment, issue, t));
  const groups: Record<string, string> = {
    identity: t('Product identity', 'Produktidentität'),
    files: t('Files', 'Dateien'),
    buyer: t('Buyer', 'Kunde'),
    model: t('AAS model', 'AAS-Modell'),
    template: t('Template', 'Vorlage'),
    reader: t('Independent reader', 'Unabhängiger Leser'),
    input: t('Source row', 'Quellzeile'),
  };
  return (
    <div className="problems">
      {items.map((issue, i) => (
        <div className="problemRow" key={i}>
          <span className={'badge ' + (issue.severity === 'error' ? 'amber' : 'neutral')}>
            {groups[issue.group] || issue.group}
          </span>
          <div className="flex">
            <strong>{issue.message}</strong>
            {labels[i] && (
              <small className="mono" id={prefix + i}>
                {labels[i]}
              </small>
            )}
            {issue.path && <small className="mono">{issue.path}</small>}
          </div>
          {fix && issue.severity === 'error' && issue.path && issue.path !== 'format' && (
            <button
              className="textButton"
              aria-describedby={labels[i] ? prefix + i : undefined}
              onClick={() => fix(issue)}
            >
              {t('Fix', 'Ändern')}
              <Icon name="arrow" size={15} />
            </button>
          )}
        </div>
      ))}
    </div>
  );
}

export function OmittedFindings({ count }: { count?: number }) {
  const t = useText();
  if (!count || count < 1) return null;
  return (
    <p>
      {count}{' '}
      {count === 1
        ? t('additional finding omitted.', 'weiterer Befund ausgeblendet.')
        : t('additional findings omitted.', 'weitere Befunde ausgeblendet.')}{' '}
      {t(
        'Correct the listed findings and check again.',
        'Angezeigte Befunde korrigieren und erneut prüfen.'
      )}
    </p>
  );
}

export function Findings({ items }: { items: Issue[] }) {
  const t = useText();
  const shown = 4;
  const more = items.length - shown;
  return (
    <>
      <Problems items={items.slice(0, shown)} />
      {more > 0 && (
        <DelayedDetails title={t('More findings', 'Weitere Befunde') + ' (' + more + ')'}>
          <Problems items={items.slice(shown)} />
        </DelayedDetails>
      )}
    </>
  );
}

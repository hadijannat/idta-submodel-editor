import { useText } from './locale';
import { Icon, DelayedDetails } from './ui';
import type { Issue } from './types';
export function Problems({ items, fix }: { items: Issue[]; fix?: (issue: Issue) => void }) {
  const t = useText();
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
            {issue.path && <small className="mono">{issue.path}</small>}
          </div>
          {fix && issue.severity === 'error' && issue.path && issue.path !== 'format' && (
            <button className="textButton" onClick={() => fix(issue)}>
              {t('Fix', 'Ändern')}
              <Icon name="arrow" size={15} />
            </button>
          )}
        </div>
      ))}
    </div>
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

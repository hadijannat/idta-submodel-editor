import { useMemo } from 'react';
import { termChanges } from './designer';
import { useText } from './locale';
import type { Buyer } from './types';

export default function TermChanges({ source, current }: { source: Buyer; current: Buyer }) {
  const t = useText();
  const changes = useMemo(() => termChanges(source, current, t), [source, current, t]);
  return (
    <details className="termChanges" open={changes.length > 0}>
      <summary>
        {t('Changes from', 'Änderungen gegenüber')} {source.name} · v{source.version} (
        {changes.length})
      </summary>
      {changes.length ? (
        <dl>
          {changes.map((row, i) => (
            <div key={i}>
              <dt>{row.label}</dt>
              <dd>
                {row.before !== undefined && (
                  <span className="termBefore">
                    <b>{t('Before', 'Vorher')}</b>
                    {row.before}
                  </span>
                )}
                {row.after !== undefined && (
                  <span className="termAfter">
                    <b>{t('After', 'Nachher')}</b>
                    {row.after}
                  </span>
                )}
              </dd>
            </div>
          ))}
        </dl>
      ) : (
        <p>{t('The terms are identical.', 'Die Vorgaben sind identisch.')}</p>
      )}
    </details>
  );
}

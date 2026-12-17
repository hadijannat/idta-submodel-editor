import { useText } from './locale';
import type { diff } from './model';
import { Icon } from './ui';

export function ChangeList({ changes, name }: { changes: ReturnType<typeof diff>; name: string }) {
  const t = useText();
  return (
    <details className="changes">
      <summary>
        <Icon name="right" size={15} />
        {changes.length}{' '}
        {changes.length === 1
          ? t('change since ', 'Änderung seit ')
          : t('changes since ', 'Änderungen seit ')}
        {name}
      </summary>
      <div className="scrollList">
        {changes.slice(0, 100).map((row) => (
          <div key={row.key} className="change">
            <small className="mono">{row.key}</small>
            <div className="row wrap gap-xs">
              <del>{row.from?.slice(0, 160) ?? '—'}</del>
              <Icon name="arrow" size={14} />
              <strong>{row.to?.slice(0, 160) ?? '—'}</strong>
            </div>
          </div>
        ))}
        {changes.length > 100 && (
          <p>{t('Showing the first 100 changes.', 'Erste 100 Änderungen.')}</p>
        )}
      </div>
    </details>
  );
}

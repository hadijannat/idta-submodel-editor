import { useState } from 'react';
import type { DefinitionConflict } from './model';
import { useText } from './locale';

// Walk plain AAS JSON by key so a different property order adds no noise.
// Keep the full originals below the summary for long lists and missing branches.
function changedValues(current: unknown, incoming: unknown) {
  const rows: { path: string; current?: string; incoming?: string }[] = [];
  function compare(a: unknown, b: unknown, path: string) {
    if (a === b || rows.length > 10) return;
    if (
      a &&
      b &&
      typeof a === 'object' &&
      typeof b === 'object' &&
      Array.isArray(a) === Array.isArray(b)
    ) {
      for (const key of new Set([...Object.keys(a), ...Object.keys(b)])) {
        const name = Array.isArray(a) ? path + '[' + key + ']' : (path ? path + '.' : '') + key;
        compare(
          Object.prototype.hasOwnProperty.call(a, key)
            ? (a as Record<string, unknown>)[key]
            : undefined,
          Object.prototype.hasOwnProperty.call(b, key)
            ? (b as Record<string, unknown>)[key]
            : undefined,
          name
        );
        if (rows.length > 10) break;
      }
    } else rows.push({ path, current: JSON.stringify(a), incoming: JSON.stringify(b) });
  }
  compare(current, incoming, '');
  return rows;
}

function Comparison({ current, incoming }: DefinitionConflict) {
  const t = useText();
  const sides = [t('In this product', 'Im Produkt'), t('In the template', 'In der Vorlage')];
  const differences = changedValues(current, incoming);
  return (
    <>
      <dl className="definitionChanges">
        {differences.slice(0, 10).map((diff) => (
          <div key={diff.path}>
            <dt className="mono">{diff.path}</dt>
            {[diff.current, diff.incoming].map((value, index) => (
              <dd key={index}>
                <strong>{sides[index]}</strong>{' '}
                {value === undefined
                  ? t('Absent', 'Fehlt')
                  : value.length > 280
                    ? value.slice(0, 280) + '…'
                    : value}
              </dd>
            ))}
          </div>
        ))}
      </dl>
      {differences.length > 10 && (
        <small>
          {t('Showing the first 10 differences.', 'Die ersten 10 Unterschiede werden angezeigt.')}
        </small>
      )}
      <details>
        <summary>{t('Show complete definitions', 'Vollständige Definitionen anzeigen')}</summary>
        <div className="definitionPair">
          {[current, incoming].map((definition, index) => (
            <div key={index}>
              <strong>{sides[index]}</strong>
              <pre className="jsonViewer" role="region" aria-label={sides[index]} tabIndex={0}>
                {JSON.stringify(definition, null, 2)}
              </pre>
            </div>
          ))}
        </div>
      </details>
    </>
  );
}

function Compare({ current, incoming }: DefinitionConflict) {
  const t = useText();
  const [expanded, setExpanded] = useState(false);
  return (
    <details className="changes" onToggle={(event) => setExpanded(event.currentTarget.open)}>
      <summary>
        {t('Compare', 'Vergleichen')} · {current.idShort || incoming.idShort || current.id}
      </summary>
      {expanded && <Comparison current={current} incoming={incoming} />}
    </details>
  );
}

export function DefinitionReview({ conflicts }: { conflicts: DefinitionConflict[] }) {
  const t = useText();
  return (
    <fieldset className="definitionReview stack gap-sm">
      <legend>{t('Review shared definitions', 'Gemeinsame Definitionen prüfen')}</legend>
      <p>
        {t(
          'These IDs have different definitions. Keeping the current ones preserves your product. A buyer requiring every original definition will block delivery.',
          'Diese IDs haben verschiedene Definitionen. Mit den bisherigen Definitionen bleibt das Produkt unverändert. Verlangt der Kunde alle Originaldefinitionen, wird die Übergabe blockiert.'
        )}
      </p>
      {conflicts.map(({ current, incoming }) => (
        <div className="stack gap-sm" key={current.id}>
          <Compare current={current} incoming={incoming} />
          <label className="definitionConsent">
            <input type="checkbox" required />
            <span>
              {t('Keep the product definition for ', 'Produktdefinition beibehalten für ')}
              <span className="mono">{current.id}</span>
            </span>
          </label>
        </div>
      ))}
    </fieldset>
  );
}

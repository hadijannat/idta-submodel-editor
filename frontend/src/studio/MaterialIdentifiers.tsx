import { useText } from './locale';
import type { MaterialIdDifference } from './types';
import { Icon } from './ui';

const specification =
  'https://industrialdigitaltwin.org/wp-content/uploads/2024/06/IDTA-02034-1-0-Submodel_CreationAndClassificationOfMaterial.pdf#page=10';

// Each known difference is an extra prefix or suffix. Keep the text selectable
// as one complete ID and fall back to plain text for any other difference.
function highlight(value: string, other: string) {
  if (value.length > other.length && other) {
    if (value.startsWith(other)) {
      return (
        <>
          {other}
          <mark>{value.slice(other.length)}</mark>
        </>
      );
    }
    if (value.endsWith(other)) {
      return (
        <>
          <mark>{value.slice(0, -other.length)}</mark>
          {other}
        </>
      );
    }
  }
  return value;
}

export function MaterialIdentifiers({ rows }: { rows?: MaterialIdDifference[] }) {
  const t = useText();
  if (!rows?.length) return null;
  return (
    <details className="materialIds">
      <summary>
        <Icon name="right" size={15} />
        <span>
          IDTA 02034 ·{' '}
          {rows.length === 1
            ? t('Check one semantic ID with the buyer', 'Eine semantische ID mit dem Kunden prüfen')
            : t(
                `Check ${rows.length} semantic IDs with the buyer`,
                `${rows.length} semantische IDs mit dem Kunden prüfen`
              )}
        </span>
      </summary>
      <p>
        {t(
          'The file keeps the template IDs. The PDF uses different IDs. Confirm which ones the receiving system expects.',
          'Die Datei behält die IDs der Vorlage bei. Das PDF verwendet andere IDs. Klären Sie, welche das Zielsystem erwartet.'
        )}
      </p>
      {rows.map(({ element, template, pdf }) => (
        <div key={element}>
          <strong>{element}</strong>
          <dl>
            <div>
              <dt>{t('Template', 'Vorlage')} 1.0.1</dt>
              <dd className="mono">{highlight(template, pdf)}</dd>
            </div>
            <div>
              <dt>PDF</dt>
              <dd className="mono">{highlight(pdf, template)}</dd>
            </div>
          </dl>
        </div>
      ))}
      <a className="textButton" href={specification} target="_blank" rel="noreferrer">
        IDTA 02034 · {t('Tables 1 and 2', 'Tabellen 1 und 2')}
        <Icon name="external" size={15} />
      </a>
    </details>
  );
}

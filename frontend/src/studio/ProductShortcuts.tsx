// SPDX-License-Identifier: MPL-2.0
import { useText } from './locale';

/** Skip the product fields without changing the product hash or submitting a form. */
function moveTo(id: string) {
  const target = document.getElementById(id);
  if (!target || target.matches(':disabled')) return;
  target.scrollIntoView({ block: 'center', behavior: 'instant' });
  target.focus({ preventScroll: true });
}

export default function ProductShortcuts() {
  const t = useText();
  return (
    <nav
      className="productShortcuts"
      aria-label={t('Product shortcuts', 'Sprungziele im Produkt')}
      onKeyDown={(event) => {
        if (event.key === 'Escape') moveTo('studio-heading');
      }}
    >
      <button
        type="button"
        className="button light"
        aria-controls="studio-review"
        onClick={() => moveTo('studio-review')}
      >
        {t('Go to package review', 'Zur Paketprüfung')}
      </button>
      <button
        type="button"
        className="button light"
        aria-controls="studio-buyer"
        onClick={() => moveTo('studio-buyer')}
      >
        {t('Go to buyer requirements', 'Zu den Kundenanforderungen')}
      </button>
    </nav>
  );
}

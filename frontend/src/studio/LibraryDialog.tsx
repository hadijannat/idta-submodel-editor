import { useEffect, useState } from 'react';
import { getTemplateLibrary } from './api';
import { isLibrary, type Library } from './libraryIndex';
import { useText } from './locale';
import type { LibraryProps } from './TemplateLibrary';
import { Feedback, Loading } from './ui';

type Ready = { Browse: typeof import('./TemplateLibrary').default; library: Library };

// Only the public, versioned catalogue is shared within this page. Never cache
// a rejected request, a supplier file or any product-specific selection.
let cached: Ready | undefined;

export default function LibraryDialog(props: LibraryProps) {
  const t = useText();
  const [ready, setReady] = useState<Ready>();
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    // Mount the search field after the native dialog is open, including cached visits.
    if (cached) {
      setReady(cached);
      return;
    }
    const controller = new AbortController();
    Promise.all([import('./TemplateLibrary'), getTemplateLibrary(controller.signal)])
      .then(([{ default: Browse }, library]) => {
        if (controller.signal.aborted) return;
        if (!isLibrary(library)) throw new Error('Invalid template catalogue');
        cached = { Browse, library };
        setReady(cached);
      })
      .catch(() => {
        if (!controller.signal.aborted) setFailed(true);
      });
    return () => controller.abort();
  }, [attempt]);
  return (
    <section className="templateLibrary">
      {ready ? (
        <ready.Browse {...props} library={ready.library} />
      ) : failed ? (
        <div className="stack">
          <Feedback
            message={t(
              'The catalogue could not be loaded. Guided templates are still available.',
              'Der Katalog konnte nicht geladen werden. Geführte Vorlagen bleiben verfügbar.'
            )}
          />
          <div className="row gap-sm wrap">
            <button
              type="button"
              className="button primary"
              onClick={() => {
                setFailed(false);
                setAttempt((n) => n + 1);
              }}
            >
              {t('Retry', 'Erneut versuchen')}
            </button>
            <button type="button" className="button light" onClick={props.onBack}>
              {t('Guided templates', 'Geführte Vorlagen')}
            </button>
          </div>
        </div>
      ) : (
        <Loading label={t('Opening the catalogue…', 'Katalog wird geöffnet…')} />
      )}
    </section>
  );
}

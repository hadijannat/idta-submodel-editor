import { useEffect, useRef, useState } from 'react';
import { useText } from './locale';
import type { Element } from './types';
import { Feedback } from './ui';

function byteCount(encoded: string) {
  return Math.floor((encoded.replace(/=+$/, '').length * 3) / 4);
}

export function BlobInput({
  el,
  title,
  hint,
  onChange,
}: {
  el: Element;
  title: string;
  hint?: string;
  onChange: (edit: (next: Element) => void) => boolean;
}) {
  const t = useText();
  const [picked, setPicked] = useState<{ file: File; encoded: string }>();
  const [mime, setMime] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const reader = useRef<FileReader | null>(null);
  const encoded = typeof el.value === 'string' ? el.value : '';
  // Sibling edits clone every element. Only invalidate a pending selection
  // when this target changes, including clear, undo and redo of its bytes.
  useEffect(() => {
    setPicked(undefined);
    setMime('');
    setError('');
    setLoading(false);
    return () => {
      const current = reader.current;
      reader.current = null;
      current?.abort();
    };
  }, [encoded, el.contentType]);
  function select(file: File) {
    reader.current?.abort();
    setPicked(undefined);
    setError('');
    if (!file.size || file.size > 1024 * 1024) {
      setError(
        t('Choose a non-empty file up to 1 MiB.', 'Eine nicht leere Datei bis 1 MiB auswählen.')
      );
      return;
    }
    const task = new FileReader();
    reader.current = task;
    setLoading(true);
    task.onload = () => {
      if (reader.current !== task) return;
      reader.current = null;
      setMime(file.type);
      setPicked({ file, encoded: String(task.result).split(',')[1] });
      setLoading(false);
    };
    task.onerror = () => {
      if (reader.current !== task) return;
      reader.current = null;
      setError(t('The file could not be read.', 'Datei konnte nicht gelesen werden.'));
      setLoading(false);
    };
    task.readAsDataURL(file);
  }
  function apply() {
    if (!picked) return;
    setError('');
    if (
      onChange((next) => {
        next.value = picked.encoded;
        if (mime.trim()) next.contentType = mime.trim();
        else delete next.contentType;
      })
    )
      setPicked(undefined);
    else
      setError(
        t(
          'Inline data was not saved. Check the draft message and the 6 MiB model limit.',
          'Daten wurden nicht gespeichert. Entwurfshinweis und Modellgrenze von 6 MiB prüfen.'
        )
      );
  }
  return (
    <fieldset className="referenceInput">
      <legend>{title}</legend>
      {encoded && (
        <div className="row spread wrap">
          <span>
            {byteCount(encoded).toLocaleString()} bytes ·{' '}
            {el.contentType || t('No media type', 'Kein Medientyp')}
          </span>
          <button
            type="button"
            className="textButton small"
            onClick={() =>
              onChange((next) => {
                delete next.value;
                delete next.contentType;
              })
            }
          >
            {t('Clear data', 'Daten löschen')}
          </button>
        </div>
      )}
      <label className="field">
        <span>{t('Select inline data', 'Eingebettete Daten auswählen')}</span>
        <input
          type="file"
          disabled={loading}
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = '';
            if (file) select(file);
          }}
        />
      </label>
      <small>
        {t('Stored in the model · 1 MiB per file', 'Im Modell gespeichert · 1 MiB pro Datei')}
        {hint && ' · ' + t('Template hint ', 'Vorlagenhinweis ') + hint}
      </small>
      {loading && <span role="status">{t('Reading file…', 'Datei wird gelesen…')}</span>}
      {error && <Feedback message={error} />}
      {picked && (
        <>
          <strong>
            {picked.file.name} · {picked.file.size.toLocaleString()} bytes
          </strong>
          <label className="field">
            <span>{t('Confirm media type', 'Medientyp bestätigen')}</span>
            <input spellCheck={false} value={mime} onChange={(e) => setMime(e.target.value)} />
          </label>
          <small>
            {t(
              'Use the actual format. Leave it empty if unknown in AAS 3.1.',
              'Tatsächliches Format angeben. Bei AAS 3.1 im Zweifel leer lassen.'
            )}
          </small>
          <div className="row wrap">
            <button type="button" className="button light" onClick={apply}>
              {t('Use these bytes', 'Daten übernehmen')}
            </button>
            <button
              type="button"
              className="textButton small"
              onClick={() => {
                setPicked(undefined);
                setError('');
              }}
            >
              {t('Cancel', 'Abbrechen')}
            </button>
          </div>
        </>
      )}
    </fieldset>
  );
}

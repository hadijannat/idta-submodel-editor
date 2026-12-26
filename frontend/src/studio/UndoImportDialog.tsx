// SPDX-License-Identifier: MPL-2.0
import { useState } from 'react';
import { useText } from './locale';
import type { ImportSnapshot } from './importUndo';
import { Feedback, Modal } from './ui';

interface Props {
  snapshot: ImportSnapshot;
  finish: (undo: boolean) => Promise<void>;
  close: () => void;
}

export default function UndoImportDialog({ snapshot, finish, close }: Props) {
  const t = useText();
  const [saving, setSaving] = useState(false);
  const [forget, setForget] = useState(false);
  const [error, setError] = useState('');
  async function apply() {
    setSaving(true);
    setError('');
    try {
      await finish(!forget);
    } catch (problem) {
      setError((problem as Error).message);
      setSaving(false);
    }
  }
  return (
    <Modal
      title={
        forget
          ? t('Discard the undo data?', 'Wiederherstellungsdaten verwerfen?')
          : t('Undo this import?', 'Diesen Import rückgängig machen?')
      }
      onClose={() => {
        if (!saving) close();
      }}
    >
      <strong className="importSource">{snapshot.source}</strong>
      {forget ? (
        <p>
          {t(
            'All products will stay as they are. You will no longer be able to undo this import.',
            'Alle Produkte bleiben unverändert. Dieser Import lässt sich danach nicht mehr rückgängig machen.'
          )}
        </p>
      ) : (
        <>
          <ul>
            <li>
              {t('New drafts to delete', 'Zu löschende neue Entwürfe')} ·{' '}
              {snapshot.rows.length - snapshot.before.length}
            </li>
            <li>
              {t('Earlier versions to restore', 'Wiederherzustellende frühere Versionen')} ·{' '}
              {snapshot.before.length}
            </li>
          </ul>
          <p>
            {t(
              'Earlier versions include the original files. Saved column mappings, other products and downloaded files will stay as they are. This action cannot be reversed.',
              'Frühere Versionen enthalten die ursprünglichen Dateien. Gespeicherte Spaltenzuordnungen, andere Produkte und Downloads bleiben erhalten. Dieser Vorgang ist endgültig.'
            )}
          </p>
          <button className="textButton" disabled={saving} onClick={() => setForget(true)}>
            {t(
              'Keep products and discard undo data…',
              'Produkte behalten und Wiederherstellungsdaten verwerfen…'
            )}
          </button>
        </>
      )}
      <Feedback message={error} />
      <div className="actions">
        <button className="button light" disabled={saving} onClick={close}>
          {t('Cancel', 'Abbrechen')}
        </button>
        <button
          className="button dangerButton"
          disabled={saving || !!error}
          onClick={() => void apply()}
        >
          {saving
            ? t('Saving…', 'Speichern…')
            : forget
              ? t('Discard undo data', 'Wiederherstellungsdaten verwerfen')
              : t('Undo this import', 'Diesen Import rückgängig machen')}
        </button>
      </div>
    </Modal>
  );
}

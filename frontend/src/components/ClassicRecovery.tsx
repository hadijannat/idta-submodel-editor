// SPDX-License-Identifier: MPL-2.0
import type { DraftInfo } from '../hooks/useDraftAutoSave';

interface Props {
  info: DraftInfo;
  save: () => Promise<boolean>;
  restore: () => Promise<boolean>;
  discard: () => Promise<boolean>;
  download: () => void;
}

export function ClassicRecovery({ info, save, restore, discard, download }: Props) {
  const { dirty, busy, pending, timestamp, message, compatible } = info;
  if (!dirty && !pending && !timestamp && !message) return null;
  const when = timestamp ? new Date(timestamp).toLocaleString() : '';
  return (
    <section className="classic-recovery" aria-label="Browser draft">
      {message && <p role="alert">{message}</p>}
      <p role="status">
        {pending ? (timestamp ? 'Saved draft from ' + when : 'The saved draft was removed.')
          : dirty ? 'Changes waiting to save in this browser.'
          : timestamp ? 'Draft saved in this browser · ' + when : 'Check local draft storage.'}
      </p>
      {pending && timestamp && !compatible && (
        <p>{info.modeMismatch
          ? 'This draft uses a different export mode. Reopen it in the original mode or download its values for review.'
          : 'This draft has a different or unverified source. You can download its values for review.'}</p>
      )}
      <p>Browser drafts expire after seven days. Reselect any attached files after restoring.</p>
      <div className="classic-recovery-actions">
        {pending && compatible && (
          <button type="button" className="btn btn-primary" disabled={busy}
            onClick={() => {
              if (!dirty || window.confirm('Replace current edits with the saved draft?')) void restore();
            }}>Restore saved draft</button>
        )}
        {!pending && (dirty || message) && (
          <button type="button" className="btn btn-primary" disabled={busy}
            onClick={() => void save()}>{message ? 'Retry storage' : 'Save draft now'}</button>
        )}
        {!!timestamp && (
          <button type="button" className="btn btn-secondary" disabled={busy}
            onClick={download}>Download saved values</button>
        )}
        {(pending || !!timestamp) && (
          <button type="button" className="btn btn-secondary" disabled={busy}
            onClick={() => {
              if (!timestamp || window.confirm('Delete the saved copy from this browser? The open form stays unchanged.')) {
                void discard();
              }
            }}>{timestamp ? 'Delete saved copy' : 'Resume saving'}</button>
        )}
      </div>
    </section>
  );
}

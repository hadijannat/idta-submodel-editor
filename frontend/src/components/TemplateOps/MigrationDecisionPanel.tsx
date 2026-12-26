// SPDX-License-Identifier: MPL-2.0
/** Record or check a blocked transition. The service never receives the decision file. */
import { useEffect, useRef, useState } from 'react';
import {
  makeDecision,
  MAX_DECISION_BYTES,
  outcomes,
  validReference,
  verifyDecision,
  type HeldPreview,
} from './migrationDecision';

type Props = {
  preview: HeldPreview;
  warnings: string[];
  recheck: (signal: AbortSignal) => Promise<void>;
};

function download(text: string) {
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([text], { type: 'application/json' }));
  link.download = 'migration-decision.json';
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

export default function MigrationDecisionPanel({ preview, warnings, recheck }: Props) {
  const [reference, setReference] = useState('');
  const [choices, setChoices] = useState(() => preview.groups.map(() => ''));
  const [working, setWorking] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [verified, setVerified] = useState<Awaited<ReturnType<typeof verifyDecision>> | null>(null);
  const pending = useRef<AbortController | null>(null);
  useEffect(() => () => pending.current?.abort(), []);

  const complete = choices.filter(Boolean).length;
  function reset() {
    setMessage('');
    setError('');
    setVerified(null);
  }

  async function check(file?: File) {
    if (pending.current) return;
    const controller = new AbortController();
    pending.current = controller;
    setWorking(true);
    reset();
    try {
      if (file && (file.size < 1 || file.size > MAX_DECISION_BYTES)) {
        throw new Error('Choose a decision file up to 2 MiB.');
      }
      const record = file ? await file.text() : await makeDecision(preview, reference, choices);
      const result = await verifyDecision(preview, record);
      if (controller.signal.aborted) return;
      await recheck(controller.signal);
      if (controller.signal.aborted) return;
      if (file) {
        setVerified(result);
        setMessage('Record matches this held draft. Confirm the reference with the reviewer.');
      } else {
        download(record);
        setMessage(
          'Decision file prepared. Keep it with the migration report. The draft stays on the original release.'
        );
      }
    } catch (e) {
      if (!controller.signal.aborted)
        setError(e instanceof Error ? e.message : 'Could not verify the decision.');
    } finally {
      if (!controller.signal.aborted) setWorking(false);
      pending.current = null;
    }
  }

  return (
    <section className="migration-decision" aria-label="Record a migration decision">
      <h5>Record a decision</h5>
      <p>
        These choices leave the current draft unchanged. Choose one action for every group of
        findings. If paths need different actions, refer the group to its owner.
      </p>
      <p className="migration-decision__count" role="status">
        {complete} of {preview.groups.length} groups reviewed
      </p>
      <fieldset disabled={working}>
        <legend>Review findings</legend>
        {preview.groups.map(({ reason, warningIndexes, paths }, index) => (
          <div className="migration-decision__row" key={index}>
            <strong>
              {index + 1}. {reason}
            </strong>
            <p>{warnings[warningIndexes[0]]}</p>
            {warningIndexes.length > 1 && (
              <details>
                <summary>Show {warningIndexes.length - 1} more findings</summary>
                <ul>
                  {warningIndexes.slice(1).map((i) => (
                    <li key={i}>{warnings[i]}</li>
                  ))}
                </ul>
              </details>
            )}
            <label>
              <span>
                Action for group {index + 1}
                {paths.length
                  ? ' · ' + paths.length + (paths.length === 1 ? ' path' : ' paths')
                  : ''}
              </span>
              <select
                value={choices[index]}
                onChange={(event) => {
                  const value = event.currentTarget.value;
                  reset();
                  setChoices((current) =>
                    current.map((choice, i) => (i === index ? value : choice))
                  );
                }}
              >
                <option value="">Choose an action</option>
                {Object.entries(outcomes).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
          </div>
        ))}
        <label>
          <span>Decision reference</span>
          <input
            type="text"
            value={reference}
            maxLength={64}
            autoComplete="off"
            placeholder="REV-204"
            onChange={(event) => {
              reset();
              setReference(event.currentTarget.value);
            }}
          />
        </label>
        <p>
          Use a ticket or review ID. Start with a letter or digit. Use 3–64 letters, digits, dots,
          underscores, slashes or hyphens. Leave names and product values out.
        </p>
        <button
          type="button"
          className="btn btn--secondary"
          disabled={complete !== choices.length || !validReference(reference)}
          onClick={() => void check()}
        >
          Download decision
        </button>
        <label>
          <span>Check a saved decision</span>
          <input
            type="file"
            accept=".json,application/json"
            onChange={(event) => {
              const file = event.currentTarget.files?.[0];
              event.currentTarget.value = '';
              if (file) void check(file);
            }}
          />
        </label>
      </fieldset>
      <p>
        When you download or check a record, this editor rechecks the draft and selected attachments
        on the server. Your decision stays on this device. The unsigned file includes the reference,
        field paths and hashes. Store it privately.
      </p>
      {working && <p role="status">Rechecking both releases and the draft…</p>}
      {error && <p role="alert">{error}</p>}
      {message && <p role="status">{message}</p>}
      {verified && (
        <div>
          <strong>Checked record · {verified.reference}</strong>
          <p>{verified.recordedAt}</p>
          <ol>
            {verified.choices.map((choice, i) => (
              <li key={i}>{outcomes[choice]}</li>
            ))}
          </ol>
        </div>
      )}
    </section>
  );
}

import { createContext, useContext, useEffect, useRef, useState } from 'react';
import { useText } from './locale';

// A single imported field may have thousands of ordered keys or specific IDs.
// Keep indices absolute so edits and removals always target the original row.
const PAGE_SIZE = 20;

// Only the target row receives the new request. Both endpoints of a
// relationship must expose their first incomplete key before the row gets focus.
export const EntryPageRequest = createContext<{ key: string } | undefined>(undefined);

export function useEntryPage(count: number, title: string, incomplete: number) {
  const t = useText();
  const fieldset = useRef<HTMLFieldSetElement>(null);
  const request = useContext(EntryPageRequest);
  const [handled, setHandled] = useState(request);
  const [offset, setOffset] = useState(Math.max(0, incomplete));
  // Show the right page in this render. Typing can change which entry is
  // incomplete and must never move the user away from a manual selection.
  if (request && request !== handled) {
    setHandled(request);
    if (incomplete >= 0) setOffset(incomplete);
  }
  const [focus, setFocus] = useState<number>();
  const start = Math.floor(Math.min(offset, Math.max(0, count - 1)) / PAGE_SIZE) * PAGE_SIZE;
  const end = Math.min(start + PAGE_SIZE, count);
  function show(index: number) {
    setOffset(index);
    setFocus(index);
  }
  useEffect(() => {
    if (focus === undefined) return;
    const entry = fieldset.current?.querySelector<HTMLElement>('[data-entry="' + focus + '"]');
    const target =
      entry?.querySelector<HTMLInputElement>('input[aria-invalid=true]') ??
      entry?.querySelector<HTMLInputElement>('input');
    target?.focus();
    setFocus(undefined);
  }, [focus]);

  const controls = count > PAGE_SIZE && (
    <div className="row wrap gap-sm">
      <label className="field">
        <span>{title}</span>
        <select value={start} onChange={(e) => show(Number(e.target.value))}>
          {Array.from({ length: Math.ceil(count / PAGE_SIZE) }, (_, page) => {
            const from = page * PAGE_SIZE;
            return (
              <option key={from} value={from}>
                {from + 1}–{Math.min(from + PAGE_SIZE, count)} / {count}
              </option>
            );
          })}
        </select>
      </label>
      {incomplete >= 0 && (incomplete < start || incomplete >= end) && (
        <button type="button" className="textButton small" onClick={() => show(incomplete)}>
          {t('Go to incomplete entry ', 'Zum unvollständigen Eintrag ') + (incomplete + 1)}
        </button>
      )}
    </div>
  );
  return { fieldset, start, end, show, controls };
}

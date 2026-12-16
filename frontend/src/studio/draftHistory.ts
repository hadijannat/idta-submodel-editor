import { fitsModel } from './modelSize';
import { currentCitations } from './model';
import type { Draft, Mutate } from './types';

const undoLimit = 30;
const activityLimit = 150;
const groupWithinMs = 3000;

export interface EditHistory {
  back: readonly Draft[];
  forward: readonly Draft[];
}

export const emptyHistory: EditHistory = { back: [], forward: [] };

// The activity log is persisted. Group consecutive keystrokes, but give each
// successful write its own increasing revision for multi-tab conflict detection.
export function stamp(draft: Draft, action: string, at: number): Draft {
  const { history } = draft;
  const last = history[history.length - 1];
  const recent = last?.action === action && at - last.at < groupWithinMs;
  const entries = recent ? history.slice(0, -1) : history;
  return {
    ...draft,
    updated: at,
    rev: draft.rev + 1,
    history: [...entries, { action, at }].slice(-activityLimit),
  };
}

// AAS models are JSON trees. Copy their mutable containers and keep immutable
// strings, especially Base64 Blob values, shared across undo snapshots.
// Preserve repeated references within the copy, as structuredClone does.
function copyModel<T>(value: T, seen = new WeakMap<object, object>()): T {
  if (value === null || typeof value !== 'object') return value;
  const previous = seen.get(value);
  if (previous) return previous as T;
  const copy = (Array.isArray(value) ? value.slice() : { ...value }) as T & object;
  seen.set(value, copy);
  for (const key of Object.keys(copy) as (keyof T)[]) {
    copy[key] = copyModel(copy[key], seen);
  }
  return copy;
}

// Work on an isolated model. Attachments and concept descriptions are replaced
// as whole records, so large immutable payloads can be shared across edits.
export function editDraft(previous: Draft, change: Parameters<Mutate>[0]): Draft | undefined {
  const next: Draft = {
    ...previous,
    environment: {
      ...previous.environment,
      assetAdministrationShells: copyModel(previous.environment.assetAdministrationShells),
      submodels: copyModel(previous.environment.submodels),
    },
    files: previous.files.slice(),
    citations: previous.citations.slice(),
  };
  change(next);
  if (!fitsModel(next.environment, previous.environment)) return;
  next.citations = currentCitations(next);
  return next;
}

export function remember(history: EditHistory, previous: Draft): EditHistory {
  return { back: [...history.back.slice(1 - undoLimit), previous], forward: [] };
}

export function moveEdit(history: EditHistory, draft: Draft, direction: 'undo' | 'redo') {
  const undo = direction === 'undo';
  const source = undo ? history.back : history.forward;
  const value = source[source.length - 1];
  if (!value || value.id !== draft.id) return;
  const remaining = source.slice(0, -1);
  return {
    // Restore content only. The caller stamps this as a new edit.
    next: { ...value, history: draft.history, rev: draft.rev },
    history: undo
      ? { back: remaining, forward: [...history.forward, draft] }
      : { back: [...history.back, draft], forward: remaining },
  };
}

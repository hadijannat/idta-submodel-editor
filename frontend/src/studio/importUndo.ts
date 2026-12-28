// SPDX-License-Identifier: MPL-2.0
import { stamp } from './draftHistory';
import type { Draft } from './types';

export type ImportHead = {
  token: string;
  source: string;
  at: number;
  rows: Pick<Draft, 'id' | 'rev'>[];
};
export type ImportSnapshot = ImportHead & { before: Draft[] };
export type ImportChange = { record: ImportSnapshot } | { consume: string };

export function recordImport(saved: Draft[], previous: Draft[]): ImportSnapshot | undefined {
  const prior = new Map(previous.map((draft) => [draft.id, draft]));
  const before: Draft[] = [];
  if (!saved.length || new Set(saved.map((row) => row.id)).size !== saved.length) return;
  for (const draft of saved) {
    const original = prior.get(draft.id);
    if ((original?.rev ?? 0) + 1 !== draft.rev) return;
    if (original) before.push(original);
  }
  return {
    token: crypto.randomUUID(),
    source: saved[0].sourceRow?.name ?? '',
    at: saved[0].updated,
    rows: saved.map(({ id, rev }) => ({ id, rev })),
    before,
  };
}

export function affectsImport(head: ImportHead, changes: Draft[]) {
  const ids = new Set(changes.map((item) => item.id));
  return head.rows.some((row) => ids.has(row.id));
}

// An imported row with a prior revision must have exactly one saved predecessor.
// Never turn an incomplete snapshot into a deletion or rewind a revision counter.
export function planUndo(snapshot: ImportSnapshot, current: Draft[]) {
  const originals = new Map(snapshot.before.map((item) => [item.id, item]));
  const latest = new Map(current.map((item) => [item.id, item]));
  if (
    !snapshot.rows.length ||
    !snapshot.token ||
    originals.size !== snapshot.before.length ||
    new Set(snapshot.rows.map(({ id }) => id)).size !== snapshot.rows.length
  )
    return;
  const remove: Draft[] = [];
  const restore: { original: Draft; imported: Draft }[] = [];
  for (const { id, rev } of snapshot.rows) {
    const imported = latest.get(id);
    if (!imported || imported.rev !== rev) return;
    if (rev === 1) {
      remove.push(imported);
      continue;
    }
    const original = originals.get(id);
    if (!original || original.rev < 1 || original.rev + 1 !== rev) return;
    restore.push({ original, imported });
  }
  if (restore.length !== originals.size) return;
  return { remove, restore };
}

export function restoreImports(
  plan: NonNullable<ReturnType<typeof planUndo>>,
  action: string,
  at: number
) {
  return plan.restore.map(({ original, imported }) =>
    stamp({ ...original, rev: imported.rev, history: imported.history }, action, at)
  );
}

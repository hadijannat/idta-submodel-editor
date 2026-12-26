// SPDX-License-Identifier: MPL-2.0
import { describe, expect, it, vi } from 'vitest';
import { draft } from '../../tests/studioFixtures';
import { affectsImport, planUndo, recordImport, restoreImports } from './importUndo';
import { createWriteQueue } from './storage';
import { stamp } from './draftHistory';
import type { Draft } from './types';

const prior = { ...draft('pump'), rev: 9, history: [{ action: 'Opened', at: 10 }] };
const update = stamp(
  {
    ...prior,
    label: 'Changed',
    sourceRow: { name: 'row.csv', row: 2, sha256: 'f', cells: [], columns: [] },
  },
  'Imported',
  3000
);
const added = draft('new');
const other = draft('unrelated');

describe('undoing a saved spreadsheet', () => {
  it('only removes new products and gives previous content a new revision', () => {
    const snapshot = recordImport([update, added], [prior, other])!;
    expect(snapshot.source).toBe('row.csv');
    expect(snapshot.before).toEqual([prior]);
    expect(affectsImport(snapshot, [other])).toBe(false);
    expect(affectsImport(snapshot, [added, other])).toBe(true);
    const plan = planUndo(snapshot, [added, other, update])!;
    expect(plan.remove).toEqual([added]);
    const [restored] = restoreImports(plan, 'Reverted', 4000);
    expect(restored).toEqual({
      ...prior,
      rev: 11,
      updated: 4000,
      history: [...update.history, { at: 4000, action: 'Reverted' }],
    });
    expect(prior.history).toHaveLength(1);
    expect(update.label).toBe('Changed');
  });
  it('rejects duplicate IDs, missing predecessors and stale versions before importing', () => {
    expect(recordImport([], [other])).toBeUndefined();
    expect(recordImport([added, added], [])).toBeUndefined();
    expect(recordImport([update], [other])).toBeUndefined();
    expect(recordImport([update], [{ ...prior, rev: 11 }])).toBeUndefined();
    expect(recordImport([added], [added])).toBeUndefined();
  });
  it('never restores a partial set or deletes an update with a missing backup', () => {
    const previous = recordImport([update, added], [prior])!;
    const products = [update, added];
    for (const invalid of [
      { ...previous, before: [] },
      { ...previous, before: [{ ...prior, rev: 6 }] },
      { ...previous, before: [prior, prior] },
      { ...previous, before: [prior, other] },
      { ...previous, token: '' },
      { ...previous, rows: [...previous.rows, previous.rows[0]] },
    ])
      expect(planUndo(invalid, products)).toBeUndefined();
    for (const current of [
      [update],
      [added],
      [{ ...update, rev: 11 }, added],
      [update, { ...added, rev: 2 }],
    ]) {
      expect(planUndo(previous, current)).toBeUndefined();
    }
  });
  it('persists single-row checkpoints separately from edits on either side', async () => {
    const write = vi.fn<(item: { save: Draft[] }) => Promise<void>>(async () => {});
    const queue = createWriteQueue(write);
    const snapshot = recordImport([update], [prior])!;
    void queue.enqueue({ save: [prior] });
    void queue.enqueue({ save: [update], sheet: { record: snapshot } });
    void queue.enqueue({ save: [{ ...update, rev: 11 }] });
    await queue.settled();
    expect(write.mock.calls.map(([item]) => item.save[0].rev)).toEqual([9, 10, 11]);
    expect(write.mock.calls[1][0]).toMatchObject({ sheet: { record: snapshot } });
  });
});

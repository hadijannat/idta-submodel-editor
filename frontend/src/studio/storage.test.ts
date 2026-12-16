import { describe, expect, it, vi } from 'vitest';
import {
  createWriteQueue,
  defaults,
  mergePreferences,
  RevisionConflict,
  PreferenceConflict,
} from './storage';
import type { Draft } from './types';
import { draft } from '../../tests/studioFixtures';

const edit = (rev: number, id = 'pump') => ({ ...draft(id), rev });

describe('draft write queue', () => {
  it('coalesces slow consecutive saves and checks the revision before the first pending edit', async () => {
    let finish!: () => void;
    const slow = new Promise<void>((resolve) => {
      finish = resolve;
    });
    const write = vi.fn<(item: { save: Draft[] }) => Promise<void>>(() => slow);
    const queue = createWriteQueue(write);
    queue.enqueue({ save: [edit(2)] });
    await Promise.resolve();
    expect(write).toHaveBeenCalledTimes(1);
    for (let rev = 3; rev <= 60; rev++) queue.enqueue({ save: [edit(rev)] });
    expect(write).toHaveBeenCalledTimes(1);
    finish();
    await queue.settled();
    expect(write).toHaveBeenCalledTimes(2);
    expect(write.mock.calls[1][0]).toMatchObject({ save: [edit(60)], expectedRev: 2 });
  });

  it('keeps delete, different products and preferences in their original order', async () => {
    const write = vi.fn<(item: { save: Draft[] }) => Promise<void>>(async () => {});
    const queue = createWriteQueue(write);
    queue.enqueue({ save: [edit(1)] });
    queue.enqueue({ save: [edit(1, 'motor')] });
    queue.enqueue({ save: [], prefs: { buyers: [], mappings: [], locale: 'de' } });
    queue.enqueue({ save: [edit(2)] });
    queue.enqueue({ save: [], remove: [edit(2)] });
    await queue.settled();
    expect(write.mock.calls.map(([item]) => item.save.map((d) => d.id))).toEqual([
      ['pump'],
      ['motor'],
      [],
      ['pump'],
      [],
    ]);
    expect(write.mock.calls[4][0]).toMatchObject({ remove: [edit(2)] });
  });

  it('isolates a conflicted revision without disabling unrelated writes', async () => {
    const write = vi
      .fn<() => Promise<void>>()
      .mockRejectedValueOnce(new RevisionConflict())
      .mockResolvedValue(undefined);
    const queue = createWriteQueue(write);
    await expect(queue.enqueue({ save: [edit(2)] })).rejects.toThrow('Another tab');
    await queue.enqueue({ save: [edit(2, 'motor')] });
    await expect(queue.enqueue({ save: [edit(3)] })).rejects.toThrow('Another tab');
    expect(write).toHaveBeenCalledTimes(2);
    expect(queue.hasConflict('pump')).toBe(true);
    expect(queue.hasConflict('motor')).toBe(false);
  });

  it('keeps rolled-back imports retryable, isolating only the outdated revision', async () => {
    const write = vi
      .fn<() => Promise<void>>()
      .mockRejectedValueOnce(new PreferenceConflict())
      .mockRejectedValueOnce(new RevisionConflict(undefined, 'pump'))
      .mockResolvedValue(undefined);
    const queue = createWriteQueue(write);
    const rows = { save: [edit(2), edit(1, 'motor')], prefs: defaults };
    await expect(queue.enqueue(rows)).rejects.toThrow(PreferenceConflict);
    expect(queue.hasConflict()).toBe(false);
    await expect(queue.enqueue(rows)).rejects.toThrow(RevisionConflict);
    expect(queue.hasConflict('pump')).toBe(true);
    expect(queue.hasConflict('motor')).toBe(false);
    await queue.enqueue({ save: [edit(1, 'motor')] });
    await expect(queue.enqueue({ save: [edit(3)] })).rejects.toThrow(RevisionConflict);
    expect(write).toHaveBeenCalledTimes(3);
  });

  it('retains independently saved mappings and locale in two tabs', () => {
    const mapping = (name: string) => ({ name, columns: ['Label'], mapping: { label: 0 } });
    const first = { ...defaults, locale: 'de' as const, mappings: [mapping('one')] };
    const merged = mergePreferences(first, defaults, { ...defaults, mappings: [mapping('two')] });
    expect(merged.locale).toBe('de');
    expect(merged.mappings.map((m) => m.name)).toEqual(['one', 'two']);
    expect(() =>
      mergePreferences(first, defaults, {
        ...defaults,
        mappings: [{ ...mapping('one'), columns: ['Changed'] }],
      })
    ).toThrow(PreferenceConflict);
  });

  it('never applies a later edit on top of a failed transaction', async () => {
    const write = vi.fn(async () => {
      throw new Error('conflict');
    });
    const queue = createWriteQueue(write);
    queue.enqueue({ save: [edit(7)] });
    queue.enqueue({ save: [edit(4, 'motor')] });
    await expect(queue.settled()).rejects.toThrow('conflict');
    expect(write).toHaveBeenCalledTimes(1);
  });
});

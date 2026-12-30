// SPDX-License-Identifier: MPL-2.0
import { act, cleanup, renderHook } from '@testing-library/react';
import localforage from 'localforage';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { SubmodelUISchema } from '../../types/ui-schema';
import { getDraftKey } from '../useDraftAutoSave';
import { useSubmodelForm } from '../useSubmodelForm';

vi.mock('localforage', () => ({
  default: { getItem: vi.fn(), setItem: vi.fn(), removeItem: vi.fn() },
}));

const formSource: SubmodelUISchema = {
  submodelId: 'urn:test:draft', idShort: 'Item', semanticId: null,
  description: null, administration: null, templateSha256: 'approved',
  elements: [], supplementaryFiles: [],
};
const key = getDraftKey('Item', '1.0');
const storage = new Map<string, unknown>();
const db = vi.mocked(localforage);
function saved() {
  return {
    templateName: 'Item', templateVersion: '1.0', templateSha256: 'approved',
    timestamp: Date.now(), revision: 'previous',
    data: { elements: { Title: { value: 'stored' } } },
  };
}

async function start(initialSchema = formSource) {
  const view = renderHook(() => useSubmodelForm({
    templateName: 'Item', templateVersion: '1.0', initialSchema,
  }));
  await act(async () => {});
  return view;
}
type Editor = Awaited<ReturnType<typeof start>>['result'];
function edit(result: Editor, value: string) {
  act(() => result.current.form.setValue('elements.Title.value', value, { shouldDirty: true }));
}

beforeEach(() => {
  vi.useFakeTimers();
  storage.clear();
  db.getItem.mockImplementation(async (name: string) => storage.get(name) ?? null);
  db.setItem.mockImplementation(async (name, value) => {
    storage.set(name, structuredClone(value));
    return value;
  });
  db.removeItem.mockImplementation(async name => { storage.delete(name); });
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.clearAllMocks();
});

describe('Classic recovery', () => {
  it.each([true, false])('keeps a saved draft in its original export mode (%s)', async sourceInstance => {
    const source = { ...formSource, kind: 'Template' as const, instanceIdentity: sourceInstance };
    const first = await start(source);
    edit(first.result, 'precision');
    await act(async () => { expect(await first.result.current.saveDraft()).toBe(true); });
    const copy = structuredClone(storage.get(key));
    first.unmount();

    const second = await start({ ...source, instanceIdentity: !sourceInstance });
    expect(second.result.current.draftInfo).toMatchObject({ compatible: false, pending: true });
    const before = structuredClone(second.result.current.form.getValues());
    await act(async () => { expect(await second.result.current.recoverDraft()).toBe(false); });
    expect(second.result.current.form.getValues()).toEqual(before);
    edit(second.result, 'other');
    await act(() => vi.advanceTimersByTimeAsync(30_000));
    expect(storage.get(key)).toEqual(copy);
    second.unmount();

    const third = await start(source);
    expect(third.result.current.draftInfo?.compatible).toBe(true);
    await act(async () => { expect(await third.result.current.recoverDraft()).toBe(true); });
    expect(third.result.current.form.getValues('elements.Title.value')).toBe('precision');
  });

  it.each(['aasId', 'globalAssetId', 'assetKind'])(
    'keeps a legacy instance draft with %s out of a template form', async field => {
      const copy = saved();
      storage.set(key, { ...copy, data: { ...copy.data, metadata: { [field]: 'existing' } } });
      const { result } = await start({ ...formSource, kind: 'Template', instanceIdentity: false });
      expect(result.current.draftInfo?.compatible).toBe(false);
      await act(async () => { expect(await result.current.recoverDraft()).toBe(false); });
      expect(storage.has(key)).toBe(true);
    }
  );

  it('still opens an unmarked draft without instance identifiers in template mode', async () => {
    storage.set(key, saved());
    const { result } = await start({ ...formSource, kind: 'Template', instanceIdentity: false });
    expect(result.current.draftInfo?.compatible).toBe(true);
    await act(async () => { expect(await result.current.recoverDraft()).toBe(true); });
    expect(result.current.form.getValues('elements.Title.value')).toBe('stored');
  });

  it('saves the first edit on time, skips clean intervals and restores without deleting the backup', async () => {
    const { result, unmount } = await start();
    edit(result, 'precision');
    await act(() => vi.advanceTimersByTimeAsync(29_999));
    expect(storage.has(key)).toBe(false);
    await act(() => vi.advanceTimersByTimeAsync(1));
    expect(storage.get(key)).toMatchObject({
      templateSha256: 'approved', data: { elements: { Title: { value: 'precision' } } },
    });
    expect(result.current.draftInfo?.dirty).toBe(false);
    await act(() => vi.advanceTimersByTimeAsync(30_000));
    expect(db.setItem).toHaveBeenCalledTimes(1);
    unmount();
    const next = await start();
    expect(next.result.current.draftInfo).toMatchObject({ pending: true, compatible: true });
    edit(next.result, 'new');
    await act(() => vi.advanceTimersByTimeAsync(60_000));
    expect(db.setItem).toHaveBeenCalledTimes(1);
    await act(async () => { expect(await next.result.current.recoverDraft()).toBe(true); });
    expect(next.result.current.form.getValues('elements.Title.value')).toBe('precision');
    expect(storage.has(key)).toBe(true);
    await act(async () => { await next.result.current.dismissDraft(); });
    expect(storage.has(key)).toBe(false);
  });

  it.each(['changed', undefined])('holds a different or unknown source (%s) for review', async sha => {
    storage.set(key, { ...saved(), templateSha256: sha });
    const { result } = await start();
    expect(result.current.draftInfo).toMatchObject({ pending: true, compatible: false });
    edit(result, 'keep');
    await act(async () => { expect(await result.current.recoverDraft()).toBe(false); });
    expect(result.current.form.getValues('elements.Title.value')).toBe('keep');
    await act(() => vi.advanceTimersByTimeAsync(30_000));
    expect(db.setItem).not.toHaveBeenCalled();
    expect(db.removeItem).not.toHaveBeenCalled();
  });

  it('refuses another tab’s new revision on save and on stale deletion', async () => {
    const first = await start();
    const second = await start();
    edit(first.result, 'tab one');
    edit(second.result, 'tab two');
    await act(async () => { await first.result.current.saveDraft(); });
    await act(async () => { expect(await second.result.current.saveDraft()).toBe(false); });
    expect(second.result.current.draftInfo?.message).toContain('Another tab');
    expect(second.result.current.form.getValues('elements.Title.value')).toBe('tab two');
    expect(storage.get(key)).toMatchObject({ data: { elements: { Title: { value: 'tab one' } } } });
    edit(first.result, 'newer');
    await act(async () => { await first.result.current.saveDraft(); });
    await act(async () => { expect(await second.result.current.dismissDraft()).toBe(false); });
    expect(db.removeItem).not.toHaveBeenCalled();
    expect(storage.get(key)).toMatchObject({ data: { elements: { Title: { value: 'newer' } } } });
  });

  it('recovers fields without accepting embedded submissions', async () => {
    const previous = saved();
    storage.set(key, { ...previous, data: { ...previous.data, attachments: [{ dataBase64: 'private' }] } });
    const { result } = await start();
    await act(async () => { await result.current.recoverDraft(); });
    expect(result.current.form.getValues()).toEqual(previous.data);
  });

  it('makes a quota failure visible and preserves edits for a retry', async () => {
    const { result } = await start();
    edit(result, 'retry');
    db.setItem.mockRejectedValueOnce(new Error('quota'));
    await act(async () => { expect(await result.current.saveDraft()).toBe(false); });
    expect(result.current.draftInfo?.message).toContain('unavailable or full');
    expect(result.current.draftInfo?.dirty).toBe(true);
    expect(storage.has(key)).toBe(false);
    await act(async () => { expect(await result.current.saveDraft()).toBe(true); });
    expect(result.current.draftInfo?.message).toBeUndefined();
    expect(storage.get(key)).toMatchObject({ data: { elements: { Title: { value: 'retry' } } } });
  });

  it('never overwrites a saved draft when the initial read failed', async () => {
    storage.set(key, saved());
    db.getItem.mockRejectedValueOnce(new Error('read failed'));
    const { result } = await start();
    edit(result, 'new');
    await act(() => vi.advanceTimersByTimeAsync(60_000));
    expect(db.setItem).not.toHaveBeenCalled();
    await act(async () => { await result.current.saveDraft(); });
    expect(result.current.draftInfo?.pending).toBe(true);
    expect(db.setItem).not.toHaveBeenCalled();
  });

  it('expires only the old record for this release', async () => {
    const another = getDraftKey('Item', '2.0');
    storage.set(key, { ...saved(), timestamp: Date.now() - 8 * 86400_000 });
    storage.set(another, saved());
    const { result } = await start();
    expect(result.current.draftInfo?.pending).toBe(false);
    expect(storage.has(key)).toBe(false);
    expect(storage.has(another)).toBe(true);
  });
});

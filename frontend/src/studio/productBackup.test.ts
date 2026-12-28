// SPDX-License-Identifier: MPL-2.0
import { afterEach, beforeEach, describe, it, expect, vi } from 'vitest';
import { draft } from '../../tests/studioFixtures';
import { upload } from './api';
import { hash } from './integrity';
import { readSnapshot } from './backup';
import { makeSnapshot } from './productBackup';
import { can, storageName } from './webSession';
import type { Draft, RestoredDraft } from './types';

vi.mock('./api', () => ({ upload: vi.fn() }));
vi.mock('./webSession', () => ({
  can: vi.fn(),
  storageName: vi.fn(),
  authorizedHeaders: vi.fn(),
}));

const signal = () => new AbortController().signal;
const checksum = (data: string) => hash(new TextEncoder().encode(data));

async function product(id: string) {
  const part = 'Synthetic file ' + id;
  const d = draft(id, [
    {
      path: '/aasx/file.txt',
      data: btoa(part),
      media: 'text/plain',
      role: 'file',
      sha256: await checksum(part),
      size: part.length,
    },
  ]);
  d.environment = { submodels: [{ id: 'urn:test:' + id, idShort: 'Pump', modelType: 'Submodel' }] };
  d.history = Array.from({ length: 150 }, (_, i) => ({ at: i + 1, action: 'Edit ' + i }));
  return d;
}

async function reply(file: File): Promise<RestoredDraft> {
  const data = await file.text();
  const body = JSON.parse(data);
  delete body.studioDraft;
  return { ...body, example: false, backupSha256: await checksum(data) };
}

async function snapshot(drafts?: Draft[]) {
  const backup = await makeSnapshot(
    drafts ?? [await product('first'), await product('second')],
    signal()
  );
  const file = new File([backup.document], 'private-workspace-name.studio-set.json');
  return { file, expected: backup.sha256, doc: JSON.parse(await file.text()) };
}

beforeEach(() => {
  vi.mocked(storageName).mockReturnValue('operator-local-partition');
  vi.mocked(can).mockReturnValue(true);
  vi.mocked(upload).mockImplementation(reply as typeof upload);
});
afterEach(() => {
  vi.resetAllMocks();
  vi.unstubAllGlobals();
});

describe('product set backup', () => {
  it('preserves every activity entry, value and file and keeps local IDs and names out of the service request', async () => {
    const source = [await product('first'), await product('second')];
    const { file, expected, doc } = await snapshot(source);
    expect(await file.text()).not.toContain('operator-local-partition');
    expect(doc.items).toHaveLength(2);
    expect(JSON.parse(doc.items[0].data)).not.toHaveProperty('id');
    expect(JSON.parse(doc.items[0].data)).not.toHaveProperty('baseline');
    const progress = vi.fn();
    const restored = await readSnapshot(file, expected, signal(), progress);
    expect(progress.mock.calls).toEqual([
      [0, 2],
      [1, 2],
      [2, 2],
    ]);
    expect(restored[0].updated).toBeGreaterThan(restored[1].updated);
    expect(new Set(restored.map((d) => d.id)).size).toBe(2);
    for (const [index, d] of restored.entries()) {
      expect(d.id).not.toBe(source[index].id);
      expect(d.rev).toBe(1);
      expect(d.files).toEqual(source[index].files);
      expect(d.history).toEqual(source[index].history);
      expect(d.environment).toEqual(source[index].environment);
      expect(d.restoredFrom?.sha256).toBe(doc.items[index].sha256);
      const [input, purpose] = vi.mocked(upload).mock.calls[index];
      expect(input.name).toBe('product-' + (index + 1) + '.studio.json');
      expect(purpose).toBe('draft');
    }
  });

  it('checks outer digest, original account and final item bytes before any uploads', async () => {
    const { file, expected, doc } = await snapshot();
    await expect(readSnapshot(file, 'f'.repeat(64), signal(), vi.fn())).rejects.toMatchObject({
      issue: 'changed',
    });
    vi.mocked(storageName).mockReturnValueOnce('other');
    await expect(readSnapshot(file, expected, signal(), vi.fn())).rejects.toMatchObject({
      issue: 'owner',
    });
    doc.items[1].data += ' ';
    const changed = JSON.stringify(doc);
    await expect(
      readSnapshot(new File([changed], 'changed.json'), await checksum(changed), signal(), vi.fn())
    ).rejects.toMatchObject({ issue: 'changed', row: 2 });
    expect(upload).not.toHaveBeenCalled();
  });

  it('rejects empty or oversized sets and malformed envelopes', async () => {
    const one = await product('one');
    await expect(makeSnapshot([], signal())).rejects.toMatchObject({ issue: 'size' });
    await expect(makeSnapshot(Array(101).fill(one), signal())).rejects.toMatchObject({
      issue: 'size',
    });
    const { doc } = await snapshot([one]);
    const valid = JSON.stringify(doc);
    for (const bad of [
      '{',
      JSON.stringify({ ...doc, token: 'secret' }),
      JSON.stringify({ ...doc, items: [] }),
      JSON.stringify({ ...doc, studioProducts: 2 }),
      valid.replace('{"studioProducts":1', '{"studioProducts":1,"studioProducts":1'),
    ]) {
      await expect(
        readSnapshot(new File([bad], 'invalid.json'), await checksum(bad), signal(), vi.fn())
      ).rejects.toMatchObject({ issue: 'shape' });
    }
    const tooBig = { size: 35 * 1024 * 1024 + 1 } as File;
    await expect(readSnapshot(tooBig, '0'.repeat(64), signal(), vi.fn())).rejects.toMatchObject({
      issue: 'size',
    });
    expect(upload).not.toHaveBeenCalled();
  });

  it('refuses to back up corrupted local bytes', async () => {
    const item = await product('one');
    item.files[0] = { ...item.files[0], data: btoa('wrong') };
    await expect(makeSnapshot([item], signal())).rejects.toMatchObject({ issue: 'files', row: 1 });
  });

  it.each(['bytes', 'history', 'value', 'response', 'type'])(
    'rejects a changed %s in the last response',
    async (which) => {
      const { file, expected } = await snapshot();
      const altered = async (input: File) => {
        const row = await reply(input);
        if (which === 'bytes') row.files[0] = { ...row.files[0], data: btoa('changed') };
        else if (which === 'history') row.history.pop();
        else if (which === 'response') row.backupSha256 = 'f'.repeat(64);
        else if (which === 'type') row.target = '3.0';
        else row.environment = {};
        return row;
      };
      vi.mocked(upload)
        .mockImplementationOnce(reply as typeof upload)
        .mockImplementationOnce(altered as typeof upload);
      await expect(readSnapshot(file, expected, signal(), vi.fn())).rejects.toMatchObject({
        row: 2,
      });
    }
  );

  it('stops after cancellation and refuses a missing author role', async () => {
    const { file, expected } = await snapshot();
    const controller = new AbortController();
    await expect(
      readSnapshot(file, expected, controller.signal, (done) => {
        if (done === 1) controller.abort();
      })
    ).rejects.toMatchObject({ name: 'AbortError' });
    expect(upload).toHaveBeenCalledOnce();
    vi.mocked(can).mockReturnValue(false);
    await expect(readSnapshot(file, expected, signal(), vi.fn())).rejects.toMatchObject({
      issue: 'owner',
    });
    expect(upload).toHaveBeenCalledOnce();
  });
});

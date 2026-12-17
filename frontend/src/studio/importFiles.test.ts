// @vitest-environment node
import { afterEach, describe, expect, it, vi } from 'vitest';
import { readSheet, stageAttachments } from './importFiles';
import { readMapping } from './readMapping';
import type { FilePart } from './types';

const text = (value: string) => value;
const signal = new AbortController().signal;
const sheet = { columns: ['Product', 'Serial'], rows: [['Pump', '42']], sha256: 'a'.repeat(64) };
const saved = { name: 'Equipment', columns: sheet.columns, mapping: { unit: 0, serial_number: 1 } };
const json = (value: unknown) => new File([JSON.stringify(value)], 'order.json');
const file = new File(['abc'], 'part.pdf');
const stored: FilePart = {
  path: '/first.pdf',
  data: 'YWJj',
  media: 'application/pdf',
  role: 'file',
  sha256: 'b'.repeat(64),
  size: 3,
};

afterEach(() => vi.unstubAllGlobals());

describe('mapping import', () => {
  it('round-trips headings and uses the original column order', async () => {
    await expect(readMapping(json(saved), sheet, signal)).resolves.toEqual({
      name: saved.name,
      mapping: saved.mapping,
    });
    await expect(
      readMapping(json({ ...saved, columns: [...saved.columns].reverse() }), sheet, signal)
    ).rejects.toThrow();
  });
  it.each([{ unknown: 0 }, { unit: -1 }, { unit: 2 }, { unit: 0.1 }, { unit: '0' }, [0]])(
    'rejects unknown fields or invalid column indexes in %j',
    async (mapping) => {
      await expect(readMapping(json({ ...saved, mapping }), sheet, signal)).rejects.toThrow();
    }
  );
  it('rejects size before reading and checks cancellation before parsing', async () => {
    const source = json(saved);
    const read = vi.spyOn(source, 'text');
    vi.spyOn(source, 'size', 'get').mockReturnValueOnce(60 * 4000 * 6 + 16 * 1024 + 1);
    await expect(readMapping(source, sheet, signal)).rejects.toThrow();
    expect(read).not.toHaveBeenCalled();
    const controller = new AbortController();
    read.mockImplementationOnce(async () => {
      controller.abort();
      return '{';
    });
    await expect(readMapping(source, sheet, controller.signal)).rejects.toMatchObject({
      name: 'AbortError',
    });
  });
});

describe('staging catalogue files', () => {
  it('rejects over-budget file groups without sending them', async () => {
    const send = vi.fn();
    vi.stubGlobal('fetch', send);
    await expect(stageAttachments([], Array(31).fill(file), signal, text)).rejects.toThrow(
      '30 files'
    );
    const large = new File(['x'], 'large.pdf');
    vi.spyOn(large, 'size', 'get').mockReturnValue(27 * 1024 * 1024);
    await expect(stageAttachments([stored], [large], signal, text)).rejects.toThrow('36 MiB');
    expect(send).not.toHaveBeenCalled();
  });

  it('keeps already-staged files intact when a later file collides', async () => {
    const send = vi
      .fn()
      .mockResolvedValueOnce(Response.json({ ...stored, path: '/second.pdf' }))
      .mockResolvedValueOnce(Response.json({ ...stored, path: '/FIRST.pdf' }));
    vi.stubGlobal('fetch', send);
    const files = [stored];
    await expect(stageAttachments(files, [file, file, file], signal, text)).rejects.toThrow(
      'share a name'
    );
    expect(send).toHaveBeenCalledTimes(2);
    expect(files).toEqual([stored]);
  });

  it.each([{ rows: [] }, { rows: [['short']] }, { rows: [null] }])(
    'rejects unusable sheet rows %j',
    async ({ rows }) => {
      vi.stubGlobal('fetch', async () => Response.json({ ...sheet, rows }));
      await expect(readSheet(new File(['x'], 'valves.csv'))).rejects.toThrow('spreadsheet');
    }
  );
});

// @vitest-environment node
import { afterEach, describe, expect, it, vi } from 'vitest';
import { saveDraft } from './backup';
import { fitsModel, modelBytes } from './modelSize';
import { buyerArchive, check, checkBatch } from './api';
import { draft } from '../../tests/studioFixtures';

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

function blockedRows(init: RequestInit) {
  const { rows } = JSON.parse(String(init.body)) as { rows?: { label: string }[] };
  return {
    count: 0,
    products: rows?.map(({ label }, i) => ({
      index: i + 1,
      label,
      report: { ready: false, issues: [] },
    })),
  };
}

describe('bounded catalogue checks', () => {
  it('rejects repeated attachment bytes before serializing a row and permits a smaller retry', async () => {
    const fetch = vi.fn<(url: string, init: RequestInit) => Promise<Response>>(async (_url, init) =>
      Response.json({
        ...blockedRows(init),
        data: '',
        sha256: 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
      })
    );
    vi.stubGlobal('fetch', fetch);
    const file = {
      data: 'A'.repeat(400 * 1024),
      size: 300 * 1024,
      media: 'image/png',
      path: '/logo.png',
      role: 'file',
      sha256: 'x',
    } as const;
    const rows = Array.from({ length: 100 }, (_, i) => draft('pump-' + i, [file]));
    const stringifyModel = vi.fn(() => ({}));
    Object.defineProperty(rows[0].environment, 'toJSON', { value: stringifyModel });
    await expect(checkBatch(rows, rows)).rejects.toThrow(/36 MiB/);
    expect(fetch).not.toHaveBeenCalled();
    expect(stringifyModel).not.toHaveBeenCalled();
    rows[1].environment.submodels = [
      { id: 'outside', modelType: 'Submodel' },
      { id: 'unique-selected', modelType: 'Submodel' },
    ];
    const outside = draft('peer');
    outside.environment.submodels = [{ id: 'outside', modelType: 'Submodel' }];
    await checkBatch(rows.slice(0, 2), [...rows, outside]);
    expect(fetch).toHaveBeenCalledTimes(1);
    const body = JSON.parse(String(fetch.mock.calls[0][1].body));
    expect(body.rows).toHaveLength(2);
    expect(body.rows[1].files[0].data.length).toBe(file.data.length);
    expect(body.otherIds).toEqual(['outside']);
  });
  it('checks a large catalogue without disclosing unrelated IDs or losing collisions', async () => {
    const sha256 = 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855';
    const fetch = vi.fn<(url: string, init: RequestInit) => Promise<Response>>(async (_url, init) =>
      Response.json({ ...blockedRows(init), data: '', sha256, fileSha256: sha256 })
    );
    vi.stubGlobal('fetch', fetch);
    const all = Array.from({ length: 1768 }, (_, i) => {
      const row = draft('draft-' + i);
      row.environment.assetAdministrationShells = [
        {
          id: 'shell-' + i,
          modelType: 'AssetAdministrationShell',
          assetInformation: { assetKind: 'Instance', globalAssetId: 'asset-' + i },
        },
      ];
      row.environment.submodels = [{ id: 'submodel-' + i, modelType: 'Submodel' }];
      return row;
    });
    const selection = all.slice(0, 100);
    await checkBatch(selection, all);
    // A shell on a different product can also collide with an asset or submodel.
    all[1700].environment.assetAdministrationShells![0].id = 'asset-0';
    all[1701].environment.submodels![0].id = 'asset-0';
    all[1702].environment.submodels![0].id = 'shell-99';
    await checkBatch(selection, all);
    await check(all[0], all);
    await buyerArchive(all[0], all, sha256);
    const peers = fetch.mock.calls.map(
      ([, init]) => JSON.parse(String(init.body)).otherIds as string[]
    );
    expect(peers.map((ids) => ids.slice().sort())).toEqual([
      [],
      ['asset-0', 'shell-99'],
      ['asset-0'],
      ['asset-0'],
    ]);
  });
  it('counts UTF-8 bytes for models and labels before submitting a batch', async () => {
    const fetch = vi.fn();
    vi.stubGlobal('fetch', fetch);
    const text = '型'.repeat(150 * 1024);
    const rows = Array.from({ length: 100 }, (_, i) => draft(String(i)));
    for (const row of rows) row.environment = { submodels: [{ id: text, modelType: 'Submodel' }] };
    await expect(checkBatch(rows, rows)).rejects.toThrow(/36 MiB/);
    expect(fetch).not.toHaveBeenCalled();
  });
  it.each(['timeout', 'cancel'])(
    'keeps the request deadline and supports user cancellation (%s)',
    async (mode) => {
      vi.useFakeTimers();
      vi.stubGlobal(
        'fetch',
        (_url: string, init: RequestInit) =>
          new Promise((_resolve, reject) => {
            init.signal!.addEventListener('abort', () => reject(init.signal!.reason), {
              once: true,
            });
          })
      );
      const controller = new AbortController();
      const pending = check(draft('pump'), [], controller.signal);
      if (mode === 'cancel') {
        controller.abort();
        await expect(pending).rejects.toMatchObject({ name: 'AbortError' });
      } else {
        const result = expect(pending).rejects.toThrow(/timed out/);
        await vi.advanceTimersByTimeAsync(90000);
        await result;
        expect(controller.signal.aborted).toBe(false);
      }
      expect(vi.getTimerCount()).toBe(0);
    }
  );
});

it('measures compact UTF-8 bytes and prevents a backup that cannot be restored', async () => {
  const product = draft('mixed-language draft');
  const sm = {
    modelType: 'Submodel',
    id: 'urn:test:asset',
    idShort: 'Machine',
    description: [{ language: 'de', text: 'Größe' }],
  };
  product.environment.submodels = [sm];
  const limit = 6 * 1024 * 1024;
  sm.description[0].text += 'A'.repeat(
    limit - new Blob([JSON.stringify(product.environment)]).size
  );
  expect(modelBytes(product.environment)).toBe(limit);
  expect(fitsModel(product.environment)).toBe(true);
  sm.description[0].text += 'Ä';
  expect(fitsModel(product.environment)).toBe(false);
  await expect(saveDraft(product)).rejects.toThrow(/6 MiB/);
  const larger = structuredClone(product.environment);
  larger.submodels![0].description![0].text += 'B';
  expect(fitsModel(product.environment, larger)).toBe(true);
  expect(fitsModel(larger, product.environment)).toBe(false);
});

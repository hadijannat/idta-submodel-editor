// @vitest-environment node
import { afterEach, describe, expect, it, vi } from 'vitest';
import { draft } from '../../tests/studioFixtures';
import { payloadDigest } from '../../tests/buyerFixtures';
import { checkBatch } from './api';
import { examples } from './model';
import type { Draft } from './types';

const products: Draft[] = [
  {
    ...draft('Pump'),
    buyer: examples[0],
    sourceRow: { name: 'line.csv', sha256: 'a'.repeat(64), row: 7, columns: [], cells: [] },
  },
  draft('Valve'),
];
const first = {
  index: 1,
  label: 'Pump',
  sourceRow: 7,
  report: { ready: false, issues: [] },
};
const second = {
  index: 2,
  label: 'Valve',
  sourceRow: null,
  report: { ready: true, issues: [] },
  file: '002-Valve.aasx',
};

afterEach(() => vi.unstubAllGlobals());

function reply(rows: unknown[], count = 1) {
  vi.stubGlobal('fetch', async () =>
    Response.json({ products: rows, count, data: 'e30=', sha256: payloadDigest })
  );
}

describe('batch row attribution without a v2 request', () => {
  it('accepts a failed spreadsheet row followed by a ready unbound product', async () => {
    reply([first, second]);
    expect((await checkBatch(products, products)).products).toEqual([first, second]);
  });

  it.each([
    { reason: 'wrong count', rows: [first, second], count: 2 },
    { reason: 'missing result', rows: [second] },
    { reason: 'missing issue list', rows: [{ ...first, report: { ready: false } }, second] },
    { reason: 'swapped rows', rows: [second, first] },
    { reason: 'duplicate index', rows: [first, { ...second, index: 1 }] },
    { reason: 'mismatched product name', rows: [{ ...first, label: second.label }, second] },
    { reason: 'mismatched spreadsheet row', rows: [{ ...first, sourceRow: 8 }, second] },
    { reason: 'blocked file', rows: [first, { ...second, report: first.report }] },
    { reason: 'non-string filename', rows: [first, { ...second, file: 1 }] },
  ])('rejects a $reason', async ({ rows, count }) => {
    reply(rows, count);
    await expect(checkBatch(products, products)).rejects.toThrow('selected rows');
  });

  it('uses the service fallback and 120 Unicode character limit for product names', async () => {
    const label = '😀'.repeat(121);
    const selection = [
      { ...products[0], label: '' },
      { ...products[1], label },
    ];
    reply([
      { ...first, label: 'Product 1' },
      { ...second, label: '😀'.repeat(120) },
    ]);
    expect((await checkBatch(selection, selection)).count).toBe(1);
  });
});

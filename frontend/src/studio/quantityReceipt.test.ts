// SPDX-License-Identifier: MPL-2.0
import { afterEach, describe, expect, it, vi } from 'vitest';
import { catalogue, original, product, sample } from '../../tests/inspectionFixtures';
import { inspectDelivery } from './api';
import { hash } from './integrity';
import { verifyQuantityInspection } from './quantityReceipt';
import type { QuantityInspection } from './types';

const zip = new File(['{}'], 'product.zip');
const signal = () => new AbortController().signal;
const order = original(sample().buyer);

async function fixture() {
  const inspection = sample();
  inspection.input.kind = 'zip';
  inspection.enclosed = inspection.buyer;
  inspection.requestMatch = 'matched';
  inspection.targetBasis = 'delivery-report';
  const agreement = new File(
    [
      JSON.stringify({
        quantityAgreement: 1,
        requestSha256: inspection.original.sha256,
        globalAssetId: 'asset',
        quantities: [
          {
            submodelId: 'submodel',
            semanticId: 'urn:test:pressure',
            value: '6',
            unitId: 'urn:unit:bar',
          },
        ],
      }),
    ],
    'agreed.json'
  );
  const report: QuantityInspection = {
    studioQuantityInspection: 1,
    passed: true,
    inspection,
    quantity: {
      quantityCheck: 1,
      expected: 1,
      failures: [],
      passed: true,
      requestSha256: inspection.original.sha256,
      inputSha256: inspection.input.sha256,
      agreementSha256: await hash(new Uint8Array(await agreement.arrayBuffer())),
      productSha256: inspection.sha256,
      checkedAt: inspection.checkedAt,
    },
  };
  return { agreement, report };
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe('combined buyer inspection', () => {
  it('submits exactly three independent files and requires the combined verdict', async () => {
    const { agreement, report } = await fixture();
    const send = vi.fn(async (_url: string, init: RequestInit) => {
      const fields = init.body as FormData;
      expect([...fields.keys()].sort()).toEqual(['agreement', 'file', 'original']);
      expect(fields.get('agreement')).toBe(agreement);
      expect(fields.get('original')).toBe(order);
      expect(fields.get('file')).toBe(zip);
      return Response.json(report);
    });
    vi.stubGlobal('fetch', send);
    expect(await inspectDelivery(order, zip, signal(), catalogue, agreement)).toEqual(report);
    expect(send).toHaveBeenCalledTimes(1);
    expect(send.mock.calls[0][0]).toMatch(/\/api\/studio\/inspect-quantities$/);
  });

  it('accepts a failed quantity with an otherwise compliant delivery', async () => {
    const { agreement, report } = await fixture();
    report.passed = report.quantity.passed = false;
    report.quantity.failures = [{ index: 0, reason: 'unit-mismatch' }];
    await verifyQuantityInspection(report, order, zip, agreement, signal(), catalogue);
    report.quantity.failures = [{ reason: 'asset-mismatch' }];
    await verifyQuantityInspection(report, order, zip, agreement, signal(), catalogue);
  });

  it('prevents a silent fallback to the ordinary inspection', async () => {
    const { agreement, report } = await fixture();
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(Response.json(report.inspection))
      .mockResolvedValueOnce(Response.json({ ...report.inspection, quantity: report.quantity }));
    vi.stubGlobal('fetch', fetch);
    await expect(inspectDelivery(order, zip, signal(), catalogue, agreement)).rejects.toThrow();
    expect(fetch).toHaveBeenCalledTimes(1);
    await expect(inspectDelivery(order, zip, signal(), catalogue)).rejects.toThrow();
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  it('checks all four hashes, the item count, scope and timestamp', async () => {
    const { agreement, report } = await fixture();
    for (const invalid of [
      { quantityCheck: 2 },
      { expected: 0 },
      { expected: 2 },
      { expected: 129 },
      { checkedAt: '2026-03-16T13:00:01Z' },
      { requestSha256: 'c'.repeat(64) },
      { productSha256: 'c'.repeat(64) },
      { inputSha256: 'c'.repeat(64) },
      { agreementSha256: 'c'.repeat(64) },
      { other: true },
      { passed: 1 },
      { failures: null },
    ]) {
      const changed = {
        ...report,
        quantity: { ...report.quantity, ...invalid },
      } as QuantityInspection;
      await expect(
        verifyQuantityInspection(changed, order, zip, agreement, signal(), catalogue)
      ).rejects.toThrow();
    }
    const other = new File([await agreement.text(), ' '], agreement.name);
    await expect(
      verifyQuantityInspection(report, order, zip, other, signal(), catalogue)
    ).rejects.toThrow();
  });

  it('rejects conflicting, out-of-range and duplicate failures', async () => {
    const { agreement, report } = await fixture();
    const first = { index: 0, reason: 'property-type' };
    for (const failures of [
      [],
      [first, first],
      [{ reason: 'missing' }],
      [{ index: 0, reason: 'other' }],
      [{ index: -1, reason: 'unit-mismatch' }],
      [{ index: 1, reason: 'missing' }],
      [{ index: 0.1, reason: 'missing' }],
      [{ reason: 'inspection-or-reader-failed' }],
      [{ reason: 'asset-mismatch', index: 0 }],
      [{ ...first, value: 'unapproved' }],
    ]) {
      const changed = {
        ...report,
        passed: false,
        quantity: { ...report.quantity, passed: false, failures },
      } as QuantityInspection;
      await expect(
        verifyQuantityInspection(changed, order, zip, agreement, signal(), catalogue)
      ).rejects.toThrow();
    }
    report.quantity.passed = false;
    report.quantity.failures = [{ index: 0, reason: 'missing' }];
    await expect(
      verifyQuantityInspection(report, order, zip, agreement, signal(), catalogue)
    ).rejects.toThrow();
  });

  it('refuses non-ZIP, oversized and missing terms before sending anything', async () => {
    const send = vi.fn();
    vi.stubGlobal('fetch', send);
    const { agreement } = await fixture();
    for (const terms of [
      new File(['{}'], 'order.xml'),
      new File([], 'empty.json'),
      new File([new Uint8Array(64 * 1024 + 1)], 'large.json'),
    ]) {
      await expect(inspectDelivery(order, zip, signal(), catalogue, terms)).rejects.toThrow();
    }
    await expect(inspectDelivery(order, product, signal(), catalogue, agreement)).rejects.toThrow();
    expect(send).not.toHaveBeenCalled();
  });

  it('cancels while reading agreement bytes and never returns a stale verdict', async () => {
    const { agreement, report } = await fixture();
    const controller = new AbortController();
    const read = agreement.arrayBuffer.bind(agreement);
    vi.spyOn(agreement, 'arrayBuffer').mockImplementation(async () => {
      controller.abort();
      return read();
    });
    await expect(
      verifyQuantityInspection(report, order, zip, agreement, controller.signal, catalogue)
    ).rejects.toMatchObject({ name: 'AbortError' });
  });
});

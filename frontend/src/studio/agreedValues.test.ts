// SPDX-License-Identifier: MPL-2.0
import { describe, it, expect } from 'vitest';
import { bindRequest, emptyValue, maximumValues, prepareValues } from './agreedValues';
import { emptyRequest } from './designer';
import { hash } from './integrity';

const sha = 'a'.repeat(64);
const row = {
  submodelId: 'urn:example:submodel:p402',
  semanticId: 'urn:example:pressure',
  value: '6.0',
  unitId: 'http://qudt.org/vocab/unit/BAR',
};
const asset = 'urn:example:asset:p402';
const order = { ...emptyRequest(), name: 'Teil für P-402' };
const encode = (value: string) => new TextEncoder().encode(value);

describe('The buyer defines separate, exact terms', () => {
  it('hashes the bytes of the buyer original even when two files have equal parsed terms', async () => {
    const right = encode(JSON.stringify(order, null, 2) + '\n');
    const left = encode(JSON.stringify(order));
    const a = await bindRequest(right, order);
    const b = await bindRequest(left, order);
    expect(a.buyer).toEqual(order);
    expect(a.requestSha256).toBe(await hash(right));
    expect(b.requestSha256).toBe(await hash(left));
    expect(a.requestSha256).not.toBe(b.requestSha256);
  });
  it('rejects a changed service response, unreadable file and non-AASX terms', async () => {
    const data = encode(JSON.stringify(order));
    await expect(bindRequest(data, { ...order, version: 'changed' })).rejects.toThrow('differs');
    await expect(bindRequest(encode('{'), order)).rejects.toThrow('differs');
    await expect(bindRequest(data, { ...order, format: 'json' })).rejects.toThrow('AASX');
    await expect(bindRequest(new Uint8Array(65537), order)).rejects.toThrow('AASX');
  });
  it('preserves ordered exact decimal strings without conversion and omits UI metadata', () => {
    const rows = ['6', '6.0', '+6', '-0.10', '.99', '06.', '4'.repeat(128)].map((value, index) => ({
      ...row,
      value,
      semanticId: 'urn:id:' + index,
    }));
    const expanded = rows.map((r) => ({ ...r, localKey: 'never share me' }));
    const result = prepareValues(sha, asset, expanded);
    if (!('data' in result)) throw new Error('Terms refused');
    expect(JSON.parse(result.data)).toStrictEqual({
      quantityAgreement: 1,
      requestSha256: sha,
      globalAssetId: asset,
      quantities: rows,
    });
    expect(result.bytes).toBe(encode(result.data).length);
  });
  it('rejects duplicate semantic IDs in a submodel, including rows with different units', () => {
    expect(prepareValues(sha, asset, [row, { ...row, unitId: 'urn:unit:Pa' }])).toEqual({
      problem: { at: 'semanticId', index: 1, duplicate: 0 },
    });
    expect(prepareValues(sha, asset, [row, { ...row, submodelId: 'urn:other' }])).toHaveProperty(
      'data'
    );
  });
  it('rejects incomplete or excessive terms without writing a partial agreement', () => {
    expect(prepareValues(sha, '', [row])).toEqual({ problem: { at: 'asset' } });
    expect(prepareValues(sha, asset, [emptyValue()])).toEqual({
      problem: { at: 'submodelId', index: 0 },
    });
    expect(prepareValues(sha, asset, [])).toEqual({ problem: { at: 'rows' } });
    const rows = Array.from({ length: maximumValues }, (_, index) => ({
      ...row,
      semanticId: 'urn:example:' + index,
    }));
    expect(prepareValues(sha, asset, rows)).toHaveProperty('data');
    expect(prepareValues(sha, asset, [...rows, row])).toEqual({ problem: { at: 'rows' } });
    expect(
      prepareValues(
        sha,
        asset,
        rows.map((r) => ({ ...r, unitId: 'µ'.repeat(250) }))
      )
    ).toEqual({ problem: { at: 'size' } });
    expect(() => prepareValues('not a digest', asset, [row])).toThrow();
  });
  it.each(['', '6 bar', '1E3', '.', '1,0', ' 6', '6\n', '4'.repeat(129)])(
    'rejects invalid decimal %s',
    (value) => {
      expect(prepareValues(sha, asset, [{ ...row, value }])).toEqual({
        problem: { at: 'value', index: 0 },
      });
    }
  );
  it.each(['', ' accidental', 'line\nbreak', 'u\u0000nit', 'abc\ud800', 'a'.repeat(2049)])(
    'rejects invalid identifiers',
    (unitId) => {
      expect(prepareValues(sha, asset, [{ ...row, unitId }])).toEqual({
        problem: { at: 'unitId', index: 0 },
      });
    }
  );
});

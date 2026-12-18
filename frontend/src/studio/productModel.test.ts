// @vitest-environment node
import { describe, expect, it } from 'vitest';
import cases from '../../tests/contracts/product-model.json';
import { draft, quickStarts } from '../../tests/studioFixtures';
import { indexIdentities, quickIssues } from './productChecks';
import { indexProducts } from './productIndex';
import type { Draft, Element, FilePart, Reference } from './types';

function product(...elements: Element[]) {
  const d = draft('unit');
  d.environment = {
    assetAdministrationShells: [
      {
        modelType: 'AssetAdministrationShell',
        id: 'urn:shell:1',
        assetInformation: { globalAssetId: 'urn:asset:1', assetKind: 'Instance' },
        submodels: [],
      },
    ],
    submodels: [
      {
        modelType: 'Submodel',
        id: 'urn:unit:1',
        semanticId: {
          type: 'ExternalReference',
          keys: [{ type: 'GlobalReference', value: 'https://admin-shell.io/idta/cds/nameplate/4' }],
        },
        submodelElements: elements,
      },
    ],
  };
  return d;
}

function check(d: Draft, group: string, valid: boolean, key?: string) {
  const before = structuredClone(d);
  const local = quickIssues(d, indexIdentities([d]), quickStarts);
  const indexed = indexProducts([d], quickStarts)[0].issues;
  expect(indexed).toEqual(local);
  expect(local.some((x) => x.group === group && (!key || key === x.key))).toBe(!valid);
  expect(d).toEqual(before);
}

describe('overlapping product model checks', () => {
  // A renamed key or a dropped row would otherwise shrink the comparison unnoticed.
  it('runs the whole shared corpus', () => {
    expect([cases.identities.length, cases.files.length, cases.countries.length]).toEqual([
      23, 30, 8,
    ]);
    for (const rows of [cases.identities, cases.files])
      expect(new Set(rows.map((row) => row.name)).size).toBe(rows.length);
  });

  it.each(cases.identities)(
    '$name',
    ({ ids, links, valid, keyType, nested, kind, extraLinks, shells }) => {
      const d = product();
      d.environment.submodels = ids.map((id) => ({ id, modelType: 'Submodel', kind }));
      const shell = d.environment.assetAdministrationShells![0];
      shell.submodels = [
        ...links.map((value) => ({ keyType: keyType ?? 'Submodel', value })),
        ...(extraLinks ?? []),
      ].map((link): Reference => ({
        type: 'ModelReference',
        keys: [
          { type: link.keyType, value: link.value },
          ...(nested ? [{ type: 'Property', value: 'label' }] : []),
        ],
      }));
      d.environment.assetAdministrationShells = [
        shell,
        {
          ...structuredClone(shell),
          id: 'urn:shell:2',
          assetInformation: { globalAssetId: 'urn:asset:2', assetKind: 'Instance' },
        },
      ].slice(0, shells ?? 1);
      check(d, 'identity', valid);
    }
  );

  it.each(cases.files)('$name', ({ value, path, valid, contentType, role, pad }) => {
    // A long name is spelled out here so that its length is evident in the corpus.
    const long = pad && '/' + pad.char.repeat(pad.count) + '.pdf';
    const d = product({
      modelType: 'File',
      idShort: 'CompanyLogo',
      value: long ?? value,
      contentType,
    });
    d.files = [
      {
        path: (long ?? path)!,
        role: (role ?? 'file') as FilePart['role'],
        media: 'application/pdf',
        size: 0,
        sha256: '',
        data: '',
      },
    ];
    check(d, 'files', valid, 'CompanyLogo');
  });

  it.each(cases.countries)('checks country "$value"', ({ value, valid }) => {
    const d = product({
      modelType: 'SubmodelElementCollection',
      idShort: 'AddressInformation',
      value: [{ idShort: 'CountryCode', modelType: 'Property', value }],
    });
    check(d, 'template', valid, 'CountryCode');
  });

  it('reads the same 29 characters as surrounding space as the service', () => {
    const run = (from: number, to: number) =>
      Array.from({ length: to - from + 1 }, (_, i) => from + i);
    const spaces = [
      ...run(0x9, 0xd),
      ...run(0x1c, 0x20),
      ...[0x85, 0xa0, 0x1680],
      ...run(0x2000, 0x200a),
      ...[0x2028, 0x2029, 0x202f, 0x205f, 0x3000],
    ];
    expect(spaces).toHaveLength(29);
    const near = [0x8, 0xe, 0x1b, 0x21, 0x84, 0x86, 0xa1, 0x180e, 0x1fff, 0x200b, 0x2027, 0x202a];
    const padded = (id: string) => {
      const d = product();
      d.environment.submodels![0].id = id;
      d.environment.assetAdministrationShells![0].submodels = [
        { type: 'ModelReference', keys: [{ type: 'Submodel', value: id }] },
      ];
      const issues = quickIssues(d, indexIdentities([d]), quickStarts);
      expect(issues.filter((x) => x.group === 'identity').length).toBeLessThan(2);
      return issues.some((x) => x.message === 'Remove spaces around this identifier.');
    };
    for (const code of [...spaces, ...near, 0x2060, 0xfeff]) {
      const char = String.fromCharCode(code);
      const expected = spaces.includes(code);
      expect([code, padded(char + 'urn:unit:1'), padded('urn:unit:1' + char)]).toEqual([
        code,
        expected,
        expected,
      ]);
      expect(padded('urn:unit' + char + '1')).toBe(false);
    }
  });

  it('reports a malformed shell link without failing the other checks', () => {
    const d = product();
    const shell = d.environment.assetAdministrationShells![0];
    for (const link of [null, {}, { keys: [null] }]) {
      shell.submodels = [link as unknown as Reference];
      const issues = quickIssues(d, indexIdentities([d]), quickStarts);
      expect(issues.filter((x) => x.key === 'shell').map((x) => x.message)).toEqual([
        'Relink the shell to these submodels.',
      ]);
    }
  });

  it('names a shell ID problem before the links that depend on it', () => {
    const d = product();
    d.environment.assetAdministrationShells![0].id = 'urn:unit:1';
    const issues = quickIssues(d, indexIdentities([d]), quickStarts);
    expect(issues.filter((x) => x.key === 'shell').map((x) => x.message)).toEqual([
      'This ID is already in use.',
      'Relink the shell to these submodels.',
    ]);
  });
});

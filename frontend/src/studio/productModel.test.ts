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
  it.each(cases.identities)('$name', ({ ids, links, valid, keyType, nested, kind }) => {
    const d = product();
    d.environment.submodels = ids.map((id) => ({ id, modelType: 'Submodel', kind }));
    d.environment.assetAdministrationShells![0].submodels = links.map(
      (value): Reference => ({
        type: 'ModelReference',
        keys: [
          { type: keyType ?? 'Submodel', value },
          ...(nested ? [{ type: 'Property', value: 'label' }] : []),
        ],
      })
    );
    check(d, 'identity', valid);
  });

  it.each(cases.files)(
    'resolves "$value" against its part inventory',
    ({ value, path, valid, contentType, role }) => {
      const d = product({ modelType: 'File', idShort: 'CompanyLogo', value, contentType });
      d.files = [
        {
          path,
          role: (role ?? 'file') as FilePart['role'],
          media: 'application/pdf',
          size: 0,
          sha256: '',
          data: '',
        },
      ];
      check(d, 'files', valid, 'CompanyLogo');
    }
  );

  it.each(cases.countries)('checks country "$value"', ({ value, valid }) => {
    const d = product({
      modelType: 'SubmodelElementCollection',
      idShort: 'AddressInformation',
      value: [{ idShort: 'CountryCode', modelType: 'Property', value }],
    });
    check(d, 'template', valid, 'CountryCode');
  });
});

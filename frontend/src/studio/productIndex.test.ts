// @vitest-environment node
import { assert, expect, it, vi } from 'vitest';
import { editDraft, emptyHistory, moveEdit, remember, stamp } from './draftHistory';
import { reviewTarget } from './issueTarget';
import { examples, shellOf } from './model';
import { indexIdentities, quickIssues } from './productChecks';
import { profile } from '../../tests/buyerFixtures';
import productLinks from '../../tests/contracts/product-links.json';
import { draft, quickStarts } from '../../tests/studioFixtures';
import { filterProducts, indexProducts } from './productIndex';
import type { Catalogue, Draft, Element, Submodel } from './types';

// Exercise the same path a supplier uses without loading the editor service,
// the download helpers or the browser database, even through indirect imports.
vi.mock('./api', () => {
  throw new Error('Local product checks loaded the network adapter');
});
vi.mock('./storage', () => {
  throw new Error('Local product checks loaded the storage adapter');
});

const semanticId = 'https://admin-shell.io/idta/cds/nameplate/4';
const nameplateId = {
  type: 'ExternalReference',
  keys: [{ type: 'GlobalReference', value: semanticId }],
};
const catalogue: Catalogue = {
  ...quickStarts,
  '02006': { ...quickStarts['02006'], title: 'Digital Nameplate', semanticId },
};

it('finds product and manufacturer names in every nameplate language and the exact product link', () => {
  const product = draft('P-402');
  const label = (idShort: string, en: string, de: string): Element => ({
    modelType: 'MultiLanguageProperty',
    idShort,
    value: [
      { language: 'en', text: en },
      { language: 'de', text: de },
    ],
  });
  const plate: Submodel = {
    id: 'urn:test:plate',
    modelType: 'Submodel',
    semanticId: nameplateId,
    submodelElements: [
      label('TypeNameOfProduct', 'Centrifugal pump', 'Kreiselpumpe'),
      label('ModelNameOfProduct', 'Cold series', 'Kühlserie'),
      label('ManufacturerName', 'Example Pumps', 'Pumpenwerk'),
      {
        modelType: 'Property',
        idShort: 'UniqueProductIdentifier',
        value: 'https://example.org/p402',
      },
    ],
  };
  product.environment.submodels = [plate];
  const rows = indexProducts([product, draft('P-403')], catalogue);
  for (const term of [
    'Centrifugal pump',
    'Kreiselpumpe',
    'Kuhlserie',
    'Pumpenwerk',
    'https://example.org/p402',
  ]) {
    expect(
      filterProducts(rows, term, 'all').map(({ d }) => d.id),
      term
    ).toEqual(['P-402']);
  }
});

function pump(id: string): Draft {
  return {
    ...draft(id),
    label: 'Pump ' + id,
    environment: {
      assetAdministrationShells: [
        {
          modelType: 'AssetAdministrationShell',
          id: 'urn:shell:' + id,
          submodels: [
            { type: 'ModelReference', keys: [{ type: 'Submodel', value: 'urn:nameplate:' + id }] },
          ],
          assetInformation: { assetKind: 'Instance', globalAssetId: 'urn:asset:1' },
        },
      ],
      submodels: [
        {
          modelType: 'Submodel',
          id: 'urn:nameplate:' + id,
          semanticId: nameplateId,
          submodelElements: [
            {
              idShort: 'ManufacturerName',
              modelType: 'MultiLanguageProperty',
              value: [{ language: 'de', text: 'Müller' }],
            },
            {
              idShort: 'AddressInformation',
              modelType: 'SubmodelElementCollection',
              value: [
                { idShort: 'PostalCode', modelType: 'Property', value: '52062' },
                {
                  idShort: 'CityName',
                  modelType: 'MultiLanguageProperty',
                  value: [{ language: 'de', text: 'Aachen' }],
                },
                { idShort: 'CountryCode', modelType: 'Property', value: 'DE' },
              ],
            },
          ],
        },
      ],
    },
  };
}

function withProductLink(value: string) {
  const product = pump('P-402');
  product.environment.submodels![0].submodelElements!.push({
    modelType: 'Property',
    idShort: 'UniqueProductIdentifier',
    valueType: 'xs:anyURI',
    value,
  });
  return product;
}

function linkRequest() {
  const request = profile();
  request.template = 'any';
  request.languages = [];
  request.require = [];
  request.guides[0].rules = [
    {
      field: 'UniqueProductIdentifier',
      operator: 'https',
      values: [],
      severity: 'required',
      scope: 'every',
      note: '',
    },
  ];
  return request;
}

it.each(productLinks)(
  'checks the exact product link "$value" in the editor and list',
  ({ value, valid }) => {
    const product = withProductLink(value);
    const legacy = { ...examples[0], languages: [], require: ['link' as const] };
    const both = linkRequest();
    both.require = ['link'];
    for (const buyer of [legacy, linkRequest(), both]) {
      product.buyer = buyer;
      const before = structuredClone(product);
      const issues = quickIssues(product, indexIdentities([product]), catalogue);
      const [row] = indexProducts([product], catalogue);
      expect(row.status).toBe(valid ? 'ready' : 'input');
      expect(row.issues).toEqual(issues);
      expect(issues).toMatchObject(
        valid ? [] : [{ group: 'buyer', key: 'UniqueProductIdentifier' }]
      );
      expect(product).toEqual(before);
    }
  }
);

it('leaves optional links and other rules to the full buyer review', () => {
  const product = withProductLink('http://site.test/part');
  const request = linkRequest();
  product.buyer = request;
  const [group] = request.guides;
  const [rule] = group.rules;
  rule.severity = 'recommended';
  expect(indexProducts([product], catalogue)[0].status).toBe('ready');
  rule.severity = 'required';
  rule.operator = 'present';
  expect(indexProducts([product], catalogue)[0].status).toBe('ready');
  rule.operator = 'https';
  rule.scope = 'any';
  expect(indexProducts([product], catalogue)[0].status).toBe('input');
  rule.field = 'CompanyLogo';
  expect(indexProducts([product], catalogue)[0].status).toBe('ready');
  rule.field = 'UniqueProductIdentifier';
  group.version = '3.0.3';
  expect(indexProducts([product], catalogue)[0].status).toBe('ready');
  group.version = '4.0';
  group.releaseHash = '0'.repeat(64);
  expect(indexProducts([product], catalogue)[0].status).toBe('ready');
  product.buyer = null;
  expect(indexProducts([product], catalogue)[0].status).toBe('ready');
});

it('keeps a hidden ID conflict visible and updates the result after editing and undo', () => {
  const original = pump('P-402');
  const other = pump('P-403');
  const before = structuredClone([original, other]);
  const search = (candidate: Draft) =>
    filterProducts(indexProducts([candidate, other], catalogue), 'P-402', 'input');

  const rows = search(original);
  expect(rows).toHaveLength(1);
  const [row] = rows;
  expect(row.d).toBe(original);
  expect(row.issues).toMatchObject([{ group: 'identity', key: 'asset' }]);
  const [{ group, key, message }] = row.issues;
  const target = reviewTarget(original, catalogue, {
    group,
    path: key,
    message,
    severity: 'error',
  });
  expect(target).toMatchObject({ screen: 'identity', key: 'asset' });

  const edited = editDraft(original, (copy) => {
    const shell = shellOf(copy);
    assert.isDefined(shell, 'The sample pump must have a shell');
    shell.assetInformation.globalAssetId = 'urn:asset:2';
  });
  assert.isDefined(edited, 'Replacing a duplicate ID should create an edit');
  const current = stamp(edited, 'Replace asset ID', 10);
  expect(search(current)).toEqual([]);
  const ready = filterProducts(indexProducts([other, current], catalogue), '02006', 'ready');
  expect(ready.map((r) => r.d.id)).toEqual(['P-402', 'P-403']);
  const undo = moveEdit(remember(emptyHistory, original), current, 'undo');
  assert.isDefined(undo, 'The edit should be reversible');
  expect(search(undo.next)).toMatchObject([{ issues: row.issues }]);
  expect([original, other]).toEqual(before);
});

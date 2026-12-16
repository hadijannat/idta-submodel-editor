// @vitest-environment node
import { assert, expect, it, vi } from 'vitest';
import { editDraft, emptyHistory, moveEdit, remember, stamp } from './draftHistory';
import { reviewTarget } from './issueTarget';
import { shellOf } from './model';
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

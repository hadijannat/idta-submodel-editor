// @vitest-environment node
import { expect, it, vi } from 'vitest';
import { editDraft, emptyHistory, moveEdit, remember, stamp } from './draftHistory';
import { reviewTarget } from './issueTarget';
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

  const [row] = search(original);
  expect(row.d).toBe(original);
  expect(row.issues.map((issue) => issue.key)).toEqual(['asset']);
  const target = reviewTarget(original, catalogue, {
    group: 'identity',
    path: 'asset',
    severity: 'error',
    message: row.issues[0].message,
  });
  expect(target).toMatchObject({ screen: 'identity', key: 'asset' });

  const edited = editDraft(original, (copy) => {
    copy.environment.assetAdministrationShells![0].assetInformation.globalAssetId = 'urn:asset:2';
  })!;
  const current = stamp(edited, 'Replace asset ID', 10);
  expect(search(current)).toEqual([]);
  const ready = filterProducts(indexProducts([other, current], catalogue), '02006', 'ready');
  expect(ready.map((r) => r.d.id)).toEqual(['P-402', 'P-403']);
  const undo = moveEdit(remember(emptyHistory, original), current, 'undo')!;
  expect(search(undo.next)[0].issues).toEqual(row.issues);
  expect([original, other]).toEqual(before);
});

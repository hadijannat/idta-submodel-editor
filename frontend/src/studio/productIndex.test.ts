import { expect, it } from 'vitest';
import { draft, quickStarts } from '../../tests/studioFixtures';
import { filterProducts, indexProducts } from './productIndex';
import type { Element, Submodel } from './types';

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
  const semanticId = 'https://admin-shell.io/idta/cds/nameplate/4';
  const plate: Submodel = {
    id: 'urn:test:plate',
    modelType: 'Submodel',
    semanticId: {
      type: 'ExternalReference',
      keys: [{ type: 'GlobalReference', value: semanticId }],
    },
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
  const catalogue = {
    ...quickStarts,
    '02006': { ...quickStarts['02006'], semanticId },
    '02066': { ...quickStarts['02066'], environment: { submodels: [] } },
  };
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

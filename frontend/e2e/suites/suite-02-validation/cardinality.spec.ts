/**
 * Cardinality of v4 properties, collections and list items.
 */

import { test, expect } from '@playwright/test';
import { APIClient } from '../../helpers/api-client';
import { openCarbonFootprint, openNameplateV4 } from '../../helpers/template-editor';
import {
  CARBON_FOOTPRINT,
  NAMEPLATE_V4,
  createMinimalNameplateFormData,
  createNameplateMarking,
  createNameplateWithoutManufacturer,
  createFootprintListForm,
  createProductCarbonFootprint,
} from '../../helpers/test-data-factory';

const API_BASE_URL = process.env.VITE_API_URL || 'http://localhost:8000';
const TEST_TEMPLATE = 'Digital Nameplate';

test.describe('Cardinality Validation', () => {
  let api: APIClient;

  test.beforeEach(async ({ request }) => {
    api = new APIClient(request, API_BASE_URL);
  });

  function validate(data: Record<string, unknown>) {
    return api.validateFormData(TEST_TEMPLATE, data, NAMEPLATE_V4);
  }

  test.describe('[1] - Exactly One Required', () => {
    test('missing required field fails validation', async () => {
      const result = await validate(createNameplateWithoutManufacturer());
      expect(result).toMatchObject({
        valid: false,
        errors: [{ field: 'ManufacturerName', code: 'required' }],
      });
    });

    test('present required field passes validation', async () => {
      const result = await validate(createMinimalNameplateFormData());
      expect(result).toMatchObject({ valid: true, errors: [] });
    });
  });

  test.describe('[0..1] - Optional Single', () => {
    test('empty optional field passes validation', async () => {
      const data = createMinimalNameplateFormData();
      expect(data).not.toHaveProperty('UniqueProductIdentifier');
      expect(await validate(data)).toMatchObject({ valid: true, errors: [] });
    });

    test('provided optional field passes validation', async () => {
      const result = await validate({
        ...createMinimalNameplateFormData(),
        UniqueProductIdentifier: 'https://example.com/products/1',
      });
      expect(result).toMatchObject({ valid: true, errors: [] });
    });
  });

  test.describe('Optional Markings list', () => {
    test('omitting the list keeps both required fields on the source marking', async () => {
      const data = createMinimalNameplateFormData();
      delete data.Markings;
      const result = await validate(data);
      expect(result.valid).toBe(false);
      expect(result.errors).toHaveLength(2);
      expect(result.errors).toEqual(
        expect.arrayContaining([
          expect.objectContaining({ field: 'Markings[0].MarkingFile', code: 'required_value' }),
          expect.objectContaining({
            field: 'Markings[0].TypeOfConformityRegulation',
            code: 'required_value',
          }),
        ])
      );
    });

    test('empty optional list passes validation', async () => {
      const result = await validate({ ...createMinimalNameplateFormData(), Markings: [] });
      expect(result).toMatchObject({ valid: true, errors: [] });
    });

    test('multiple items in optional list passes validation', async () => {
      const result = await validate({
        ...createMinimalNameplateFormData(),
        Markings: [createNameplateMarking('Test A'), createNameplateMarking('Test B')],
      });
      expect(result).toMatchObject({ valid: true, errors: [] });
    });
  });

  // ProductCarbonFootprints is a required list. Nameplate's only list is optional.
  test.describe('At least one item required', () => {
    test('omitting the optional footprint list keeps its five required answers', async () => {
      const result = await api.validateFormData(
        'Carbon Footprint',
        { ProductCarbonFootprints: [createProductCarbonFootprint()] },
        CARBON_FOOTPRINT
      );
      const retained = [
        'PcfCalculationMethods[0]',
        'ProductOrSectorSpecificRule.PcfRuleOperator',
        'ProductOrSectorSpecificRule.PcfRuleName',
        'ExternalPcfApi.PcfApiEndpoint',
        'ExternalPcfApi.PcfApiQuery',
      ];
      expect(result.valid).toBe(false);
      expect(result.errors).toHaveLength(retained.length);
      for (const field of retained) {
        expect(result.errors).toContainEqual(
          expect.objectContaining({
            field: `ProductOrSectorSpecificCarbonFootprints[0].${field}`,
            code: 'required_value',
          })
        );
      }
    });

    test('empty required list fails validation', async () => {
      const result = await api.validateFormData(
        'Carbon Footprint', createFootprintListForm([]), CARBON_FOOTPRINT
      );
      expect(result).toMatchObject({
        valid: false,
        errors: [{ field: 'ProductCarbonFootprints', code: 'min_items' }],
      });
    });

    test('list with one item passes validation', async () => {
      const result = await api.validateFormData(
        'Carbon Footprint', createFootprintListForm([createProductCarbonFootprint()]), CARBON_FOOTPRINT
      );
      expect(result).toMatchObject({ valid: true, errors: [] });
    });
  });

  test.describe('UI Cardinality Enforcement', () => {
    test('one optional Markings container allows multiple marking items', async ({ page }) => {
      const editor = await openNameplateV4(page);
      const list = editor.getListField('Markings');
      await expect(list).toHaveAttribute('data-cardinality', '[0..1]');
      await expect(list.locator('.aas-list-item')).toHaveCount(1);
      await editor.addListItem('Markings');
      await expect(list.locator('.aas-list-item')).toHaveCount(2);
      await expect(list.getByRole('button', { name: 'Add item' })).toBeEnabled();
    });

    test('remove button is disabled when min cardinality reached', async ({ page }) => {
      const editor = await openCarbonFootprint(page);
      const list = editor.getListField('ProductCarbonFootprints');
      await expect(list).toHaveAttribute('data-required', 'true');
      const items = list.locator(':scope > .aas-list-items > .aas-list-item');
      await expect(items).toHaveCount(1);
      await expect(items.locator(':scope > .aas-list-item-header button[aria-label="Remove item"]'))
        .toBeDisabled();
    });

    test('required field indicator is shown', async ({ page }) => {
      const editor = await openNameplateV4(page);
      await expect(editor.getField('PostalCode').locator('.aas-required')).toHaveText('*');
      await expect(editor.getField('UniqueProductIdentifier').locator('.aas-optional')).toBeVisible();
    });
  });

  test.describe('Schema Cardinality Information', () => {
    test('schema distinguishes required and optional properties and collections', async () => {
      const schema = await api.getTemplateSchema(TEST_TEMPLATE, NAMEPLATE_V4);
      expect(schema.elements).toEqual(expect.arrayContaining([
        expect.objectContaining({ idShort: 'ManufacturerName', cardinality: '[1]' }),
        expect.objectContaining({ idShort: 'AddressInformation', cardinality: '[1]' }),
        expect.objectContaining({ idShort: 'UniqueProductIdentifier', cardinality: '[0..1]' }),
      ]));
    });

    test('cardinality patterns are valid', async () => {
      const schema = await api.getTemplateSchema(TEST_TEMPLATE, NAMEPLATE_V4);
      for (const element of schema.elements) {
        expect(element.cardinality, element.idShort).toMatch(/^\[\d+(?:\.\.(?:\d+|\*))?\]$/);
      }
    });
  });

  test.describe('Nested Cardinality', () => {
    test('cardinality enforced in nested collections', async () => {
      const result = await validate({ ...createMinimalNameplateFormData(), AddressInformation: {} });
      expect(result.valid).toBe(false);
      expect(result.errors).toHaveLength(3);
      for (const field of ['PostalCode', 'CityName', 'CountryCode']) {
        expect(result.errors).toContainEqual(
          expect.objectContaining({ field: `AddressInformation.${field}`, code: 'required' })
        );
      }
    });

    test('nested list cardinality is enforced', async () => {
      const item = { ...createProductCarbonFootprint(), LifeCyclePhases: [] };
      const result = await api.validateFormData(
        'Carbon Footprint', createFootprintListForm([item]), CARBON_FOOTPRINT
      );
      expect(result).toMatchObject({
        valid: false,
        errors: [{ field: 'ProductCarbonFootprints[0].LifeCyclePhases', code: 'min_items' }],
      });
    });
  });
});

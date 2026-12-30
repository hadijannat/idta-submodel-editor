/**
 * Server-side validation against published templates and the export endpoint.
 */

import { test, expect } from '@playwright/test';
import { APIClient } from '../../helpers/api-client';
import {
  CARBON_FOOTPRINT,
  NAMEPLATE_V4,
  createNameplateFormData,
  createNameplateMarking,
  createNameplateWithoutManufacturer,
  createMinimalNameplateFormData,
  createFootprintListForm,
  createProductCarbonFootprint,
} from '../../helpers/test-data-factory';

const API_BASE_URL = process.env.VITE_API_URL || 'http://localhost:8000';
const TEST_TEMPLATE = 'Digital Nameplate';

test.describe('Server-Side Validation', () => {
  let api: APIClient;

  test.beforeEach(async ({ request }) => {
    api = new APIClient(request, API_BASE_URL);
  });

  function validate(data: Record<string, unknown>) {
    return api.validateFormData(TEST_TEMPLATE, data, NAMEPLATE_V4);
  }

  test.describe('Valid Data', () => {
    test('accepts valid complete form data', async () => {
      const result = await validate(createNameplateFormData());
      expect(result).toMatchObject({ valid: true, errors: [] });
    });

    test('accepts minimal valid form data', async () => {
      const result = await validate(createMinimalNameplateFormData());
      expect(result).toMatchObject({ valid: true, errors: [] });
    });
  });

  test.describe('Invalid Data', () => {
    test('rejects data with missing required fields', async () => {
      const result = await validate(createNameplateWithoutManufacturer());
      expect(result).toMatchObject({
        valid: false,
        errors: [{ field: 'ManufacturerName', code: 'required' }],
      });
    });

    test('error messages indicate missing field', async () => {
      const result = await validate(createNameplateWithoutManufacturer());
      expect(result.errors[0].message).toContain('ManufacturerName');
    });

    test('error includes path to invalid field', async () => {
      const result = await validate({
        ...createMinimalNameplateFormData(),
        AddressInformation: { PostalCode: '1010', CountryCode: 'AT' },
      });
      expect(result).toMatchObject({
        valid: false,
        errors: [{ field: 'AddressInformation.CityName', code: 'required' }],
      });
    });
  });

  test.describe('Type Validation', () => {
    test('validates string type fields', async () => {
      const result = await validate({ ...createMinimalNameplateFormData(), SerialNumber: 'SN-001' });
      expect(result).toMatchObject({ valid: true, errors: [] });
    });

    test('validates multi-language property structure', async () => {
      const formData = createMinimalNameplateFormData();
      const valid = await validate({ ...formData, ManufacturerName: { en: 'English', de: 'Deutsch' } });
      expect(valid).toMatchObject({ valid: true, errors: [] });

      const invalid = await validate({ ...formData, ManufacturerName: 'missing language' });
      expect(invalid).toMatchObject({
        valid: false,
        errors: [{ field: 'ManufacturerName', code: 'required_translation' }],
      });
    });
  });

  test.describe('Cardinality Validation', () => {
    test('validates minimum cardinality', async () => {
      const result = await validate({ ManufacturerName: { en: 'Test' }, Markings: [] });
      expect(result).toMatchObject({
        valid: false,
        errors: [{ field: 'AddressInformation', code: 'required' }],
      });
    });

    test('validates maximum cardinality for lists', async () => {
      // [0..1] limits the container. The marking items have no upper bound.
      const schema = await api.getTemplateSchema(TEST_TEMPLATE, NAMEPLATE_V4);
      expect(schema.elements.find((element) => element.idShort === 'Markings')).toMatchObject({
        cardinality: '[0..1]',
        itemTemplate: { cardinality: '[1..*]' },
      });
      const result = await validate({
        ...createMinimalNameplateFormData(),
        Markings: [createNameplateMarking('Test A'), createNameplateMarking('Test B')],
      });
      expect(result).toMatchObject({ valid: true, errors: [] });
    });
  });

  test.describe('Semantic Validation', () => {
    test('validates enum values against allowed set', async () => {
      const checkUnit = (unit: string) => api.validateFormData(
        'Carbon Footprint',
        createFootprintListForm([createProductCarbonFootprint(unit)]),
        CARBON_FOOTPRINT
      );
      expect(await checkUnit('kg')).toMatchObject({ valid: true, errors: [], warnings: [] });
      expect(await checkUnit('unknown-unit')).toMatchObject({
        valid: true,
        errors: [],
        warnings: [{
          field: 'ProductCarbonFootprints[0].ReferenceImpactUnitForCalculation',
          code: 'not_in_value_list',
        }],
      });
    });
  });

  test.describe('Nested Structure Validation', () => {
    test('validates nested collection structure', async () => {
      const result = await validate({
        ...createMinimalNameplateFormData(),
        AddressInformation: {
          PostalCode: '1010',
          CityName: { en: 'Vienna', de: 'Wien' },
          CountryCode: 'AT',
          StreetName: { de: 'Teststraße' },
        },
      });
      expect(result).toMatchObject({ valid: true, errors: [] });
    });

    test('validates deeply nested properties', async () => {
      const first = createNameplateMarking('Test A');
      const result = await validate({
        ...createMinimalNameplateFormData(),
        Markings: [first, { MarkingFile: first.MarkingFile }],
      });
      expect(result).toMatchObject({
        valid: false,
        errors: [{ field: 'Markings[1].TypeOfConformityRegulation', code: 'required' }],
      });
    });
  });

  test.describe('Warning Generation', () => {
    test('generates warnings for optional but recommended fields', async () => {
      const result = await validate({
        ...createMinimalNameplateFormData(),
        TypeNameOfProduct: { value: {} },
      });
      expect(result.warnings).toMatchObject([
        { field: 'TypeNameOfProduct', code: 'recommended_value' },
      ]);
    });

    test('warnings do not block validation', async () => {
      const result = await validate({
        ...createMinimalNameplateFormData(),
        UniqueProductIdentifier: 'missing-scheme',
      });
      expect(result).toMatchObject({
        valid: true,
        errors: [],
        warnings: [{ field: 'UniqueProductIdentifier', code: 'format_hint' }],
      });
    });
  });

  test.describe('Export Blocking', () => {
    test('invalid data blocks export', async () => {
      await expect(
        api.exportAasx(TEST_TEMPLATE, createNameplateWithoutManufacturer(), NAMEPLATE_V4)
      ).rejects.toThrow(/422.*VALIDATION_FAILED.*ManufacturerName/);
    });

    test('valid data allows export', async () => {
      const aasx = await api.exportAasx(TEST_TEMPLATE, createNameplateFormData(), NAMEPLATE_V4);
      expect(aasx.subarray(0, 4)).toEqual(Buffer.from([0x50, 0x4b, 0x03, 0x04]));
    });
  });

  test.describe('Version-Specific Validation', () => {
    test('validates against correct template version', async () => {
      const versions = await api.getTemplateVersions(TEST_TEMPLATE);
      expect(versions).toContainEqual(expect.objectContaining({ version: NAMEPLATE_V4.version }));
      const schema = await api.getTemplateSchema(TEST_TEMPLATE, NAMEPLATE_V4);
      expect(schema.semanticId).toBe('https://admin-shell.io/idta/cds/nameplate/4');
      expect((await validate(createNameplateFormData())).valid).toBe(true);
    });
  });

  test.describe('Error Response Format', () => {
    test('error response includes code', async () => {
      const result = await validate({
        ...createMinimalNameplateFormData(),
        DateOfManufacture: 'invalid-date',
      });
      expect(result).toMatchObject({
        valid: false,
        errors: [{ field: 'DateOfManufacture', code: 'type_mismatch' }],
      });
    });

    test('error response is properly structured', async () => {
      const result = await validate(createNameplateWithoutManufacturer());
      expect(result).toEqual({
        valid: false,
        errors: [{ field: 'ManufacturerName', code: 'required', message: expect.any(String) }],
        warnings: [],
      });
    });
  });
});

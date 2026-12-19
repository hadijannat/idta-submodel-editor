/**
 * Property Field Tests
 *
 * String, date, URI, and integer properties in published templates.
 */

import { test, expect } from '@playwright/test';
import { openNameplateV4, openIntegerProperty } from '../../helpers/template-editor';
import type { FormEditorPage } from '../../pages/form-editor.page';
import { APIClient } from '../../helpers/api-client';
import { NAMEPLATE_V4, createMinimalNameplateFormData } from '../../helpers/test-data-factory';

const API_BASE_URL = process.env.VITE_API_URL || 'http://localhost:8000';
const TEST_TEMPLATE = 'Digital Nameplate';

test.describe('Property Fields', () => {
  let formEditor: FormEditorPage;

  test.beforeEach(async ({ page }) => {
    formEditor = await openNameplateV4(page);
  });

  test.describe('String Properties', () => {
    test('can fill string property with text', async () => {
      const testValue = 'SENSOR-001';
      await formEditor.fillProperty('CodeOfProduct', testValue);
      await expect(formEditor.getFieldInput('CodeOfProduct')).toHaveValue(testValue);
    });

    test('string property accepts Unicode characters', async () => {
      const testValue = 'Müller Gerät 日本語 العربية';
      await formEditor.fillProperty('SerialNumber', testValue);

      const value = await formEditor.getPropertyValue('SerialNumber');
      expect(value).toBe(testValue);
    });

    test('string property can be cleared', async () => {
      await formEditor.fillProperty('SerialNumber', 'Initial Value');
      await formEditor.fillProperty('SerialNumber', '');

      const value = await formEditor.getPropertyValue('SerialNumber');
      expect(value).toBe('');
    });

    test('long string values are handled correctly', async () => {
      const longValue = 'A'.repeat(500);
      await formEditor.fillProperty('SerialNumber', longValue);

      const value = await formEditor.getPropertyValue('SerialNumber');
      expect(value).toBe(longValue);
    });
  });

  test.describe('Date Properties', () => {
    test('can fill date property with valid date', async () => {
      await formEditor.fillDateProperty('DateOfManufacture', '2024-06-15');

      await expect(formEditor.getFieldInput('DateOfManufacture')).toHaveValue('2024-06-15');
    });

    test('date property uses a focusable native date control', async () => {
      const input = formEditor.getFieldInput('DateOfManufacture');
      await expect(input).toHaveAttribute('type', 'date');
      await input.click();
      await expect(input).toBeFocused();
    });
  });

  test.describe('URI Properties', () => {
    test('can fill URI property with valid URL', async () => {
      const validUrl = 'https://example.com/products/test-001';
      await formEditor.fillProperty('UniqueProductIdentifier', validUrl);

      const value = await formEditor.getPropertyValue('UniqueProductIdentifier');
      expect(value).toBe(validUrl);
    });

    test('URI property validates URL format', async () => {
      await formEditor.fillProperty('UniqueProductIdentifier', 'not-a-valid-url');

      const field = formEditor.getField('UniqueProductIdentifier');
      await expect(field.locator('.aas-warning-message')).toContainText('URI');
      await expect(field.getByRole('alert')).toHaveCount(0);
    });
  });

  test.describe('Property Value Persistence', () => {
    test('values persist when navigating between steps', async () => {
      const testUri = 'https://example.com/persistence-test';
      await formEditor.fillProperty('UniqueProductIdentifier', testUri);

      // Navigate away
      await formEditor.goToStep('export');

      // Navigate back
      await formEditor.goToStep('fill-fields');

      // Verify value is still there
      const value = await formEditor.getPropertyValue('UniqueProductIdentifier');
      expect(value).toBe(testUri);
    });

    test('multiple field values persist together', async () => {
      const testUri = 'https://example.com/multi-field-test';
      const testSerial = 'SN-MULTI-001';

      await formEditor.fillProperty('UniqueProductIdentifier', testUri);
      await formEditor.fillProperty('SerialNumber', testSerial);

      // Navigate away and back
      await formEditor.goToStep('export');
      await formEditor.goToStep('fill-fields');

      // Verify both values
      const uriValue = await formEditor.getPropertyValue('UniqueProductIdentifier');
      const serialValue = await formEditor.getPropertyValue('SerialNumber');

      expect(uriValue).toBe(testUri);
      expect(serialValue).toBe(testSerial);
    });
  });
});

test.describe('Integer Properties', () => {
  test('can fill integer property with number', async ({ page }) => {
    const { field, input } = await openIntegerProperty(page);
    await input.fill('2024');
    await input.blur();
    await expect(input).toHaveValue('2024');
    await expect(field.getByRole('alert')).toHaveCount(0);
  });

  test('integer property rejects non-numeric input', async ({ page }) => {
    const { input } = await openIntegerProperty(page);
    await input.pressSequentially('xyz');
    await expect(input).toHaveValue('');
  });

  test('integer property handles negative numbers', async ({ page }) => {
    const { field, input } = await openIntegerProperty(page);
    await input.fill('-100');
    await input.blur();
    await expect(input).toHaveValue('-100');
    await expect(field.getByRole('alert')).toHaveCount(0);
  });
});

test.describe('Wide Integers', () => {
  // 2^53 + 1 is the first integer a JavaScript number cannot hold.
  const ABOVE_SAFE = '9007199254740993';

  test('a value beyond 2^53 stays as typed and is held to the type limit', async ({ page }) => {
    const { field, input } = await openIntegerProperty(page);
    await input.fill(ABOVE_SAFE);
    await input.blur();

    await expect(input).toHaveValue(ABOVE_SAFE);
    await expect(field.getByRole('alert')).toHaveText('Must be at most 2147483647');
  });

  test('an ordinary value replaces a wide one without leaving an error', async ({ page }) => {
    const { field, input } = await openIntegerProperty(page);
    await input.fill(ABOVE_SAFE);
    await input.blur();
    await expect(field.getByRole('alert')).toHaveCount(1);

    await input.fill('2024');
    await input.blur();
    await expect(input).toHaveValue('2024');
    await expect(field.getByRole('alert')).toHaveCount(0);
  });
});

test.describe('Export Integration', () => {
  test('filled property values appear in exported JSON', async ({ request }) => {
    const api = new APIClient(request, API_BASE_URL);

    const testUri = 'https://example.com/export-test-001';
    const formData = {
      ...createMinimalNameplateFormData(),
      UniqueProductIdentifier: testUri,
      ManufacturerName: { en: 'Export Test Manufacturer' },
    };

    // Export via API
    const exportedJson = await api.exportJson(TEST_TEMPLATE, formData, NAMEPLATE_V4);

    expect(exportedJson).toMatchObject({
      submodels: [{
        submodelElements: expect.arrayContaining([
          expect.objectContaining({ idShort: 'UniqueProductIdentifier', value: testUri }),
        ]),
      }],
    });
  });
});

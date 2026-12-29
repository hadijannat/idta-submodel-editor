/**
 * Smoke Tests (Suite 00)
 *
 * Minimal reproducible tests that verify the core application flow:
 * 1. Application loads
 * 2. Templates are listed
 * 3. Template can be selected
 * 4. Basic form field can be filled
 * 5. Export produces valid AASX
 *
 * These tests run on every PR and should complete in < 2 minutes.
 */

import { readFile } from 'node:fs/promises';
import { pathToFileURL } from 'node:url';
import { test, expect, type Page } from '@playwright/test';
import { TemplateSelectorPage } from '../../pages/template-selector.page';
import { FormEditorPage } from '../../pages/form-editor.page';
import { APIClient } from '../../helpers/api-client';
import { isConformanceToolAvailable, validateAasx } from '../../helpers/conformance-runner';
import { resolveFixturePath } from '../../helpers/fixtures-loader';

// Test configuration
const TEST_TEMPLATE = 'Digital Nameplate';
const NAMEPLATE_V4 = { status: 'published', version: '4.0' } as const;
const API_BASE_URL = process.env.VITE_API_URL || 'http://localhost:8000';
const ZIP_HEADER = Buffer.from([0x50, 0x4b, 0x03, 0x04]);

const nameplateData = {
  UniqueProductIdentifier: 'https://example.com/products/smoke-test-001',
  ManufacturerName: { en: 'Smoke Test Manufacturer' },
  AddressInformation: {
    PostalCode: '1010',
    CityName: { en: 'Vienna' },
    CountryCode: 'AT',
  },
  TypeNameOfProduct: { en: 'Smoke Test Product' },
  // This minimal API example intentionally removes the source marking.
  Markings: [],
};

// AAS 3.1 permits empty Files. Give the 3.0 checker real, typed file references.
function svgFile(name: string) {
  return {
    value: pathToFileURL(resolveFixturePath(`nameplate-v4/${name}.svg`)).href,
    contentType: 'image/svg+xml',
  };
}

async function selectNameplateV4(page: Page) {
  const templateSelector = new TemplateSelectorPage(page);
  const main = page.getByRole('main');
  await templateSelector.goto();
  await templateSelector.searchAndSelectTemplate(TEST_TEMPLATE);
  await expect(main.locator('.template-summary-subtitle')).toHaveText(TEST_TEMPLATE, {
    ignoreCase: true,
  });
  const version = main.getByRole('combobox', { name: 'Template version' });
  await version.selectOption(NAMEPLATE_V4.version);
  await expect(version).toHaveValue(NAMEPLATE_V4.version);
  await expect(main.locator('.template-source .template-version')).toHaveText(
    `v${NAMEPLATE_V4.version}`
  );
}

test.describe('Smoke Tests', () => {
  test.describe.configure({ mode: 'serial' });

  test('can load application and see template list', async ({ page }) => {
    const templateSelector = new TemplateSelectorPage(page);

    // Navigate to the app
    await templateSelector.goto();

    // Verify template list is visible
    await expect(templateSelector.templateList).toBeVisible();

    // Verify at least one template is shown
    const templateCount = await templateSelector.getTemplateCount();
    expect(templateCount).toBeGreaterThan(0);
  });

  test('can select a template and see form editor', async ({ page }) => {
    await selectNameplateV4(page);
    await expect(page.getByRole('heading', { name: 'Configure Instance' })).toBeVisible();
  });

  test('can fill a basic property field', async ({ page }) => {
    const formEditor = new FormEditorPage(page);
    await selectNameplateV4(page);
    await formEditor.goToStep('fill-fields');
    const testUri = nameplateData.UniqueProductIdentifier;
    await formEditor.fillProperty('UniqueProductIdentifier', testUri);
    expect(await formEditor.getPropertyValue('UniqueProductIdentifier')).toBe(testUri);
  });

  test('API health check returns OK', async ({ request }) => {
    const api = new APIClient(request, API_BASE_URL);

    // Check health endpoint
    const health = await api.healthCheck();
    expect(health.status).toBe('healthy');
  });

  test('can fetch templates via API', async ({ request }) => {
    const api = new APIClient(request, API_BASE_URL);

    // Fetch templates
    const response = await api.getTemplates();

    // Verify response structure
    expect(response.templates).toBeDefined();
    expect(Array.isArray(response.templates)).toBe(true);
    expect(response.total).toBeGreaterThan(0);

    // Verify Digital Nameplate is in the list
    const nameplate = response.templates.find(
      (t) => t.name.toLowerCase() === TEST_TEMPLATE.toLowerCase()
    );
    expect(nameplate).toBeDefined();
  });

  test('can fetch template schema via API', async ({ request }) => {
    const api = new APIClient(request, API_BASE_URL);

    const schema = await api.getTemplateSchema(TEST_TEMPLATE, NAMEPLATE_V4);
    expect(schema.submodelId).toBe('https://admin-shell.io/idta/SubmodelTemplate/DigitalNameplate/4/0');
    expect(schema.idShort).toBe('Nameplate');
    expect(schema.elements).toContainEqual(
      expect.objectContaining({ idShort: 'UniqueProductIdentifier', modelType: 'Property' })
    );
  });

  test('can validate form data via API', async ({ request }) => {
    const api = new APIClient(request, API_BASE_URL);

    const result = await api.validateFormData(TEST_TEMPLATE, nameplateData, NAMEPLATE_V4);
    expect(result.errors).toHaveLength(0);
    expect(result.valid).toBe(true);
  });

  test('can export AASX via API', async ({ request }) => {
    const api = new APIClient(request, API_BASE_URL);

    const aasxBuffer = await api.exportAasx(TEST_TEMPLATE, nameplateData, NAMEPLATE_V4);

    expect(aasxBuffer.subarray(0, ZIP_HEADER.length)).toEqual(ZIP_HEADER);
  });

  test('exported AASX passes conformance check', async ({ request }) => {
    // Skip if conformance tool is not available
    const conformanceAvailable = await isConformanceToolAvailable();
    test.skip(
      !conformanceAvailable,
      'aas-test-engines not installed. Install with: pip install aas-test-engines'
    );

    const api = new APIClient(request, API_BASE_URL);

    const formData = {
      ...nameplateData,
      CompanyLogo: svgFile('company-logo'),
      Markings: [
        {
          TypeOfConformityRegulation: 'Test marking',
          MarkingFile: svgFile('test-marking'),
        },
      ],
    };

    const aasxBuffer = await api.exportAasx(TEST_TEMPLATE, formData, NAMEPLATE_V4);

    // Run conformance check
    const result = await validateAasx(aasxBuffer);

    // Log details for debugging
    if (!result.passed) {
      console.log('Conformance check failed:');
      console.log('Errors:', result.errors);
      console.log('Warnings:', result.warnings);
      console.log('stdout:', result.stdout);
      console.log('stderr:', result.stderr);
    }

    // Assert conformance
    expect(result.passed).toBe(true);
    expect(result.errors).toHaveLength(0);
  });

  test('can complete full flow: select template, fill form, export', async ({ page }) => {
    const formEditor = new FormEditorPage(page);
    await selectNameplateV4(page);
    await formEditor.goToStep('fill-fields');

    const address = nameplateData.AddressInformation;
    await formEditor.fillProperty('UniqueProductIdentifier', nameplateData.UniqueProductIdentifier);
    await formEditor.fillMultiLangProperty(
      'ManufacturerName', 'en', nameplateData.ManufacturerName.en
    );
    await formEditor.fillProperty('PostalCode', address.PostalCode);
    await formEditor.fillMultiLangProperty('CityName', 'en', address.CityName.en);
    await formEditor.fillProperty('CountryCode', address.CountryCode);

    // The v4 template starts with one marking whose type and file are required.
    const marking = svgFile('test-marking');
    await formEditor.fillProperty('TypeOfConformityRegulation', 'Test marking');
    await formEditor.setFileUrl('MarkingFile', marking.value);
    await formEditor.setFileContentType('MarkingFile', marking.contentType);

    await formEditor.goToStep('export');
    await page.getByRole('button', { name: 'Run validation' }).click();
    await expect(page.getByText(/^No blocking errors/)).toBeVisible();
    await expect(formEditor.exportAasxButton).toBeVisible();
    await expect(formEditor.exportJsonButton).toBeVisible();

    const [download] = await Promise.all([
      page.waitForEvent('download'),
      formEditor.exportAasxButton.click(),
    ]);
    expect(await download.failure()).toBeNull();
    expect(download.suggestedFilename()).toMatch(/\.aasx$/i);
    const aasx = await readFile(await download.path());
    expect(aasx.subarray(0, ZIP_HEADER.length)).toEqual(ZIP_HEADER);
  });
});

// Additional smoke test for search functionality
test.describe('Search Smoke Tests', () => {
  test('template search filters results correctly', async ({ page }) => {
    const templateSelector = new TemplateSelectorPage(page);

    // Navigate
    await templateSelector.goto();

    // Get initial count
    const initialCount = await templateSelector.getTemplateCount();

    // Search for specific term
    await templateSelector.searchTemplates('Nameplate');

    // Verify filtered results
    const filteredCount = await templateSelector.getTemplateCount();
    expect(filteredCount).toBeLessThanOrEqual(initialCount);
    expect(filteredCount).toBeGreaterThan(0);

    // Verify Digital Nameplate is in results
    const isVisible = await templateSelector.isTemplateVisible(TEST_TEMPLATE);
    expect(isVisible).toBe(true);

    // Clear search
    await templateSelector.clearSearch();

    // Verify all templates are back
    const resetCount = await templateSelector.getTemplateCount();
    expect(resetCount).toBe(initialCount);
  });
});

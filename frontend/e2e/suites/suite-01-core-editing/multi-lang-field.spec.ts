/**
 * Multi-Language Property Field Tests
 *
 * Tests for MultiLanguageProperty editing including language selection,
 * adding/removing languages, and language-specific value handling.
 */

import { test, expect } from '@playwright/test';
import { openNameplateV4 } from '../../helpers/template-editor';
import type { FormEditorPage } from '../../pages/form-editor.page';
import { APIClient } from '../../helpers/api-client';
import { NAMEPLATE_V4, createMinimalNameplateFormData } from '../../helpers/test-data-factory';

const API_BASE_URL = process.env.VITE_API_URL || 'http://localhost:8000';
const TEST_TEMPLATE = 'Digital Nameplate';

test.describe('Multi-Language Property Fields', () => {
  let formEditor: FormEditorPage;

  test.beforeEach(async ({ page }) => {
    formEditor = await openNameplateV4(page);
  });

  function manufacturer() {
    return formEditor.getMultiLangField('ManufacturerName');
  }

  async function selectLanguage(code: string) {
    const tab = manufacturer().locator(`[role="tab"][aria-controls$="-panel-${code}"]`);
    await tab.click();
    await expect(tab).toHaveAttribute('aria-selected', 'true');
    return manufacturer().getByRole('textbox');
  }

  test.describe('Language Selection', () => {
    test('can fill value for default language', async () => {
      const input = manufacturer().getByRole('textbox', { name: /in English/i });
      await input.fill('Test Manufacturer');
      await expect(input).toHaveValue('Test Manufacturer');
    });

    test('can switch between languages', async () => {
      await formEditor.fillMultiLangProperty('ManufacturerName', 'en', 'English Name');
      const german = await selectLanguage('de');
      await expect(german).toHaveAccessibleName(/in German/i);
      await expect(german).toHaveValue('');
    });

    test('different languages maintain separate values', async () => {
      await formEditor.fillMultiLangProperty('ManufacturerName', 'en', 'English Name');
      await formEditor.fillMultiLangProperty('ManufacturerName', 'de', 'Deutscher Name');
      await expect(await selectLanguage('en')).toHaveValue('English Name');
      await expect(await selectLanguage('de')).toHaveValue('Deutscher Name');
    });
  });

  test.describe('Add and remove translations', () => {
    test('can add a translation in a new language', async () => {
      await formEditor.fillMultiLangProperty('ManufacturerName', 'en', 'English Name');
      const count = manufacturer().locator('.aas-multilang-count');
      await expect(count).toContainText('1/');
      await formEditor.fillMultiLangProperty('ManufacturerName', 'fr', 'Nom français');
      await expect(count).toContainText('2/');
      await expect(manufacturer().getByRole('textbox')).toHaveValue('Nom français');
    });

    test('clearing one translation preserves the other', async () => {
      await formEditor.fillMultiLangProperty('ManufacturerName', 'en', 'English Name');
      await formEditor.fillMultiLangProperty('ManufacturerName', 'de', 'Deutscher Name');
      await manufacturer().getByRole('textbox').clear();
      await expect(manufacturer().locator('.aas-multilang-count')).toContainText('1/');
      await expect(await selectLanguage('en')).toHaveValue('English Name');
      await expect(await selectLanguage('de')).toHaveValue('');
    });
  });

  test('at least one language value is required for required fields', async ({ page }) => {
    const issue = page.locator('.validation-error').filter({ hasText: 'ManufacturerName' });
    await formEditor.validateButton.click();
    await expect(issue).toContainText(/translation is required/i);
    await formEditor.fillMultiLangProperty('ManufacturerName', 'en', 'Test Manufacturer');
    await formEditor.validateButton.click();
    await expect(issue).toHaveCount(0);
    await expect(page.locator('.validation-error').filter({ hasText: 'PostalCode' })).toBeVisible();
  });

  test.describe('Unicode Support', () => {
    for (const [description, text] of [
      ['Chinese characters', '制造商名称'],
      ['Arabic characters', 'اسم الشركة المصنعة'],
      ['mixed scripts', 'Company 会社 Firma'],
    ]) {
      test(`supports ${description}`, async () => {
        await formEditor.fillMultiLangProperty('ManufacturerName', 'en', text);
        await expect(manufacturer().getByRole('textbox')).toHaveValue(text);
      });
    }
  });

  test('multi-language values persist when navigating', async () => {
    await formEditor.fillMultiLangProperty('ManufacturerName', 'en', 'Persistent English');
    await formEditor.fillMultiLangProperty('ManufacturerName', 'de', 'Persistent German');
    await formEditor.goToStep('export');
    await formEditor.goToStep('fill-fields');
    await expect(await selectLanguage('en')).toHaveValue('Persistent English');
    await expect(await selectLanguage('de')).toHaveValue('Persistent German');
  });
});

test.describe('Export Integration', () => {
  test('all language values appear in exported JSON', async ({ request }) => {
    const api = new APIClient(request, API_BASE_URL);

    const formData = {
      ...createMinimalNameplateFormData(),
      ManufacturerName: {
        en: 'English Manufacturer Name',
        de: 'Deutscher Herstellername',
        fr: 'Nom du fabricant français',
      },
    };

    const exportedJson = await api.exportJson(TEST_TEMPLATE, formData, NAMEPLATE_V4);
    expect(exportedJson).toMatchObject({
      submodels: [{
        submodelElements: expect.arrayContaining([
          expect.objectContaining({
            idShort: 'ManufacturerName',
            value: expect.arrayContaining(
              Object.entries(formData.ManufacturerName).map(([language, text]) => ({ language, text }))
            ),
          }),
        ]),
      }],
    });
  });
});

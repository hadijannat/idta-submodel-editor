/**
 * Edit the required AddressInformation collection in Digital Nameplate v4.0.
 */

import { test, expect, type Locator } from '@playwright/test';
import { openNameplateV4 } from '../../helpers/template-editor';
import type { FormEditorPage } from '../../pages/form-editor.page';

test.describe('Collection Fields', () => {
  let formEditor: FormEditorPage;
  let address: Locator;
  let header: Locator;

  test.beforeEach(async ({ page }) => {
    formEditor = await openNameplateV4(page);
    address = formEditor.getCollectionField('AddressInformation');
    header = address.locator('.aas-collection-header');
    await expect(header).toBeVisible();
  });

  test.describe('Expand and Collapse', () => {
    test('collection can be expanded', async () => {
      await formEditor.collapseCollection('AddressInformation');
      await expect(header).toHaveAttribute('aria-expanded', 'false');
      await formEditor.expandCollection('AddressInformation');
      await expect(header).toHaveAttribute('aria-expanded', 'true');
      await expect(formEditor.getFieldInput('PostalCode')).toBeVisible();
    });

    test('collection can be collapsed', async () => {
      await formEditor.expandCollection('AddressInformation');
      await expect(formEditor.getFieldInput('PostalCode')).toBeVisible();
      await formEditor.collapseCollection('AddressInformation');
      await expect(header).toHaveAttribute('aria-expanded', 'false');
      await expect(formEditor.getFieldInput('PostalCode')).toBeHidden();
    });

    test('collection remembers expanded state when navigating', async () => {
      await formEditor.expandCollection('AddressInformation');
      await formEditor.goToStep('export');
      await formEditor.goToStep('fill-fields');
      await expect(header).toHaveAttribute('aria-expanded', 'true');
      await expect(formEditor.getFieldInput('PostalCode')).toBeVisible();
    });
  });

  test.describe('Nested Property Editing', () => {
    test('can fill property inside collection', async () => {
      await formEditor.fillProperty('PostalCode', '1010');
      await expect(formEditor.getFieldInput('PostalCode')).toHaveValue('1010');
    });

    test('nested collection values persist', async () => {
      await formEditor.fillMultiLangProperty('CityName', 'en', 'Vienna');
      await formEditor.goToStep('export');
      await formEditor.goToStep('fill-fields');
      await expect(formEditor.getFieldInput('CityName')).toHaveValue('Vienna');
    });
  });

  test.describe('Visual Indicators', () => {
    test('collection shows expand/collapse icon', async () => {
      const icon = header.locator('.aas-expand-icon');
      await expect(icon).toBeVisible();
      await expect(icon).toHaveClass(/expanded/);
      await header.click();
      await expect(icon).not.toHaveClass(/expanded/);
    });

    test('collection header shows element count or label', async () => {
      await expect(header.locator('.aas-id-short')).toHaveText('AddressInformation');
      await expect(header.locator('.aas-collection-count')).toContainText('5 fields');
    });
  });

  test('required nested fields show validation errors', async () => {
    const postalCode = formEditor.getFieldInput('PostalCode');
    await postalCode.focus();
    await postalCode.blur();
    await expect(address.getByRole('alert')).toContainText(/required/i);
  });

  test('Tab key navigates through collection fields', async ({ page }) => {
    const postalCode = formEditor.getFieldInput('PostalCode');
    await postalCode.focus();
    await page.keyboard.press('Tab');
    await expect(postalCode).not.toBeFocused();
    await expect(address.locator(':focus')).toBeVisible();
  });
});

/**
 * Client-side validation feedback for published templates.
 */

import { test, expect } from '@playwright/test';
import { openNameplateV4, openIntegerProperty } from '../../helpers/template-editor';
import type { FormEditorPage } from '../../pages/form-editor.page';

test.describe('Client-Side Validation', () => {
  let formEditor: FormEditorPage;

  test.beforeEach(async ({ page }) => {
    formEditor = await openNameplateV4(page);
  });

  async function blurEmptyPostalCode() {
    const input = formEditor.getFieldInput('PostalCode');
    await expect(input).toHaveValue('');
    await input.focus();
    await input.blur();
    return input;
  }

  test.describe('Required Field Validation', () => {
    test('shows error for empty required field on blur', async () => {
      const input = await blurEmptyPostalCode();
      await expect(input).toHaveAttribute('aria-invalid', 'true');
      await expect(formEditor.getField('PostalCode').getByRole('alert')).toContainText(/required/i);
    });

    test('clears error when valid value is entered', async () => {
      const input = await blurEmptyPostalCode();
      const error = formEditor.getField('PostalCode').getByRole('alert');
      await expect(error).toBeVisible();
      await input.fill('1010');
      await input.blur();
      await expect(input).toHaveValue('1010');
      await expect(input).not.toHaveAttribute('aria-invalid', 'true');
      await expect(error).toHaveCount(0);
    });

    test('multiple required fields show errors simultaneously', async () => {
      await blurEmptyPostalCode();
      const country = formEditor.getFieldInput('CountryCode');
      await country.focus();
      await country.blur();
      for (const id of ['PostalCode', 'CountryCode']) {
        await expect(formEditor.getField(id).getByRole('alert')).toContainText(/required/i);
      }
    });
  });

  test.describe('Type Validation', () => {
    test('date field validates date format', async () => {
      const input = formEditor.getFieldInput('DateOfManufacture');
      await expect(input).toHaveAttribute('type', 'date');
      await input.fill('2024-02-29');
      await input.blur();
      await expect(input).toHaveValue('2024-02-29');
      await expect(input).not.toHaveAttribute('aria-invalid', 'true');
    });

    test('URI field validates URL format', async () => {
      const field = formEditor.getField('UniqueProductIdentifier');
      await formEditor.fillProperty('UniqueProductIdentifier', 'not-a-valid-url');
      await field.getByRole('textbox').blur();
      await expect(field.locator('.aas-warning-message')).toContainText('URI');
      await expect(field.getByRole('alert')).toHaveCount(0);
    });
  });

  test.describe('Real-Time Validation', () => {
    test('validation runs as user types', async () => {
      const input = formEditor.getFieldInput('UniqueProductIdentifier');
      const warning = formEditor.getField('UniqueProductIdentifier').locator('.aas-warning-message');
      await input.pressSequentially('https');
      await expect(warning).toContainText('URI');
      await input.pressSequentially('://example.com/product/1');
      await expect(input).toBeFocused();
      await expect(input).toHaveValue('https://example.com/product/1');
      await expect(warning).toHaveCount(0);
    });
  });

  test.describe('Error Display', () => {
    test('error message is displayed near the field', async () => {
      await blurEmptyPostalCode();
      await expect(formEditor.getField('PostalCode').locator('input + [role=alert]')).toBeVisible();
      await expect(formEditor.getField('CountryCode').getByRole('alert')).toHaveCount(0);
    });

    test('error styling is applied to invalid fields', async () => {
      const input = await blurEmptyPostalCode();
      await expect(input).toHaveClass(/aas-input-error/);
      await input.fill('1010');
      await input.blur();
      await expect(input).not.toHaveClass(/aas-input-error/);
    });
  });

  test.describe('Form-Level Validation', () => {
    test('validate button triggers full form validation', async ({ page }) => {
      const summary = page.locator('.validation-result.invalid');
      await expect(summary).toHaveCount(0);
      await formEditor.validateButton.click();
      await expect(summary.locator('.validation-failure')).toContainText('Validation failed');
      await expect(summary).toContainText('ManufacturerName');
    });

    test('validation summary shows all errors', async ({ page }) => {
      await formEditor.validateButton.click();
      const errors = page.locator('.validation-result .validation-error');
      for (const path of [
        'ManufacturerName',
        'AddressInformation.PostalCode',
        'AddressInformation.CityName',
        'AddressInformation.CountryCode',
        'Markings[0].TypeOfConformityRegulation',
        'Markings[0].MarkingFile',
      ]) {
        await expect(errors.filter({ hasText: path })).toBeVisible();
      }
    });

    test('correcting a field clears its error in the summary', async ({ page }) => {
      const errors = page.locator('.validation-result .validation-error');
      const postalCode = errors.filter({ hasText: 'AddressInformation.PostalCode' });
      await formEditor.validateButton.click();
      await expect(postalCode).toBeVisible();
      await formEditor.fillProperty('PostalCode', '1010');
      await formEditor.validateButton.click();
      await expect(postalCode).toHaveCount(0);
      await expect(errors.filter({ hasText: 'AddressInformation.CityName' })).toBeVisible();
    });
  });

  test.describe('Validation State Persistence', () => {
    test('validation state persists when navigating steps', async () => {
      const warning = formEditor.getField('UniqueProductIdentifier').locator('.aas-warning-message');
      await formEditor.fillProperty('UniqueProductIdentifier', 'missing-scheme');
      await expect(warning).toContainText('URI');
      await formEditor.goToStep('export');
      await formEditor.goToStep('fill-fields');
      await expect(formEditor.getFieldInput('UniqueProductIdentifier')).toHaveValue('missing-scheme');
      await expect(warning).toContainText('URI');
    });
  });
});

test('integer field rejects fractional values and accepts the corrected year', async ({ page }) => {
  const { field, input } = await openIntegerProperty(page);
  await input.fill('2024.5');
  await input.blur();
  await expect(input).toHaveAttribute('aria-invalid', 'true');
  await expect(field.getByRole('alert')).toBeVisible();
  await input.fill('2024');
  await input.blur();
  await expect(input).toHaveValue('2024');
  await expect(field.getByRole('alert')).toHaveCount(0);
});

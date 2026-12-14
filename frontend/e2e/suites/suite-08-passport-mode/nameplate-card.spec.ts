/**
 * Nameplate Card Tests
 *
 * Tests for Digital Product Passport Nameplate card rendering.
 */

import { readFile } from 'node:fs/promises';
import { test, expect } from '@playwright/test';
import { openNameplateV4 } from '../../helpers/template-editor';
import { FormEditorPage } from '../../pages/form-editor.page';

function getPassportToggle(page: import('@playwright/test').Page) {
  return page
    .locator('.passport-mode-toggle')
    .getByRole('button', { name: /^Passport View$/i });
}

function getEditorToggle(page: import('@playwright/test').Page) {
  return page
    .locator('.passport-mode-toggle')
    .getByRole('button', { name: /^Editor$/i });
}

test.describe('Nameplate Passport Card', () => {
  test.beforeEach(async ({ page }) => {
    const formEditor = await openNameplateV4(page);

    // Fill some data
    await formEditor.fillProperty('UniqueProductIdentifier', 'https://example.com/passport-test');
    await formEditor.fillMultiLangProperty('ManufacturerName', 'en', 'Passport Test Manufacturer');
    await formEditor.fillProperty('SerialNumber', 'SN-PASSPORT-001');
  });

  test('passport mode toggle is visible', async ({ page }) => {
    const passportToggle = getPassportToggle(page);

    await expect(passportToggle).toBeVisible();
  });

  test('can switch to passport view', async ({ page }) => {
    const passportToggle = getPassportToggle(page);
    await passportToggle.click();

    // Passport view should be visible
    const passportView = page.locator('.passport-view, [data-testid="passport-view"]');
    await expect(passportView).toBeVisible({ timeout: 10000 });
  });

  test('nameplate card displays manufacturer name', async ({ page }) => {
    const passportToggle = getPassportToggle(page);
    await passportToggle.click();

    const passportView = page.locator('.passport-view, [data-testid="passport-view"]');
    await expect(passportView).toBeVisible({ timeout: 10000 });

    // Check for manufacturer name in passport
    const manufacturerText = passportView.getByText('Passport Test Manufacturer');
    await expect(manufacturerText).toBeVisible();
  });

  test('nameplate card displays serial number', async ({ page }) => {
    const passportToggle = getPassportToggle(page);
    await passportToggle.click();

    const passportView = page.locator('.passport-view, [data-testid="passport-view"]');
    await expect(passportView).toBeVisible({ timeout: 10000 });

    // Check for serial number
    const serialText = passportView.getByText('SN-PASSPORT-001');
    await expect(serialText).toBeVisible();
  });

  test('form changes update passport view live', async ({ page }) => {
    const passportToggle = getPassportToggle(page);
    const formEditor = new FormEditorPage(page);

    const passportView = page.locator('.passport-view, [data-testid="passport-view"]');
    await passportToggle.click();
    await expect(passportView.getByText('SN-PASSPORT-001')).toBeVisible();

    await getEditorToggle(page).click();
    await formEditor.fillProperty('SerialNumber', 'SN-UPDATED-002');
    await passportToggle.click();
    await expect(passportView.getByText('SN-UPDATED-002')).toBeVisible();
    await expect(passportView.getByText('SN-PASSPORT-001')).toHaveCount(0);
  });

  test('can export passport as PNG', async ({ page }) => {
    const passportToggle = getPassportToggle(page);
    await passportToggle.click();

    const card = page.getByTestId('passport-view').locator('.nameplate-card');
    await expect(card).toContainText('SN-PASSPORT-001');
    const bounds = await card.evaluate((element) => {
      const { width, height } = element.getBoundingClientRect();
      return { width, height };
    });
    const exportButton = page
      .locator('.passport-mode-header')
      .getByRole('button', { name: /export/i });

    await expect(exportButton).toBeVisible();
    const downloadPromise = page.waitForEvent('download');
    await exportButton.click();
    const download = await downloadPromise;

    expect(download.suggestedFilename()).toMatch(/\.png$/i);
    const png = await readFile(await download.path());
    expect(png.subarray(0, 8)).toEqual(Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]));
    // Decode the actual download. A blank canvas can have a valid PNG header and size.
    const image = await page.evaluate(async (dataUrl) => {
      const img = new Image();
      img.src = dataUrl;
      await img.decode();
      const canvas = document.createElement('canvas');
      canvas.width = canvas.height = 64;
      const ctx = canvas.getContext('2d')!;
      ctx.drawImage(img, 0, 0, 64, 64);
      const pixels = new Uint32Array(ctx.getImageData(0, 0, 64, 64).data.buffer);
      return {
        width: img.naturalWidth,
        height: img.naturalHeight,
        hasContent: pixels.some((pixel) => pixel !== pixels[0]),
      };
    }, `data:image/png;base64,${png.toString('base64')}`);
    expect(image.hasContent).toBe(true);
    expect(image.width).toBeGreaterThanOrEqual(2 * bounds.width);
    expect(image.height).toBeGreaterThanOrEqual(2 * bounds.height);
  });
});

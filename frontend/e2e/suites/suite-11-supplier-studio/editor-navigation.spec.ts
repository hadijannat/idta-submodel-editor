// SPDX-License-Identifier: MPL-2.0
import { expect, test, type Page } from '@playwright/test';
import { button, download, elements, saved } from './studio-helpers';

function section(page: Page, name: string) {
  return page
    .getByRole('navigation', { name: 'Editing sections' })
    .getByRole('button', { name: new RegExp('^' + name) });
}
async function openSample(page: Page) {
  await page.goto('/studio');
  await button(page, 'Open example').click();
  await expect(page.getByRole('heading', { name: 'Digital Nameplate' })).toBeVisible();
}
const problem = (page: Page, text: string) =>
  page.locator('.checkLine.problem').filter({ hasText: text });

test('opens a product from its address and lists products for an address that names none', async ({
  page,
  context,
}) => {
  await openSample(page);
  await section(page, 'Identifiers').click();
  await page.getByLabel('Draft label', { exact: true }).fill('Linked pump');
  await saved(page);
  const address = page.url();
  expect(address).toMatch(/\/studio#product\/.+/);

  const direct = await context.newPage();
  await direct.goto(address);
  await expect(direct.getByRole('heading', { name: 'Digital Nameplate' })).toBeVisible();
  await expect(direct.getByLabel('Switch product').locator('option:checked')).toHaveText(
    'Linked pump'
  );

  const unknown = await context.newPage();
  await unknown.goto('/studio#product/not-a-product');
  await expect(button(unknown, 'Open example')).toBeVisible();
  await expect(unknown.getByLabel('Switch product')).toHaveCount(0);
  await unknown
    .getByRole('button', { name: /Linked pump/ })
    .first()
    .click();
  await expect(unknown.getByRole('heading', { name: 'Digital Nameplate' })).toBeVisible();
  expect(unknown.url()).toBe(address);
  await unknown.goBack();
  await expect(button(unknown, 'Open example')).toBeVisible();
  await unknown.goForward();
  await expect(unknown.getByRole('heading', { name: 'Digital Nameplate' })).toBeVisible();
  // The edit made before the link was shared is part of what the link opens.
  await section(unknown, 'Identifiers').click();
  await expect(unknown.getByLabel('Draft label', { exact: true })).toHaveValue('Linked pump');
});

test('keeps focus on a marking the user adds after an earlier correction', async ({ page }) => {
  await openSample(page);
  await button(page, 'Use 52062').click();
  await button(page, 'Buyer requirements').click();
  await button(page, 'Customize').click();
  await page.getByLabel('Buyer name', { exact: true }).fill('Logo required');
  await page.getByRole('checkbox', { name: 'Company logo', exact: true }).check();
  await button(page, 'Apply request').click();
  await section(page, 'Files').click();
  await button(page, 'Remove Company logo').click();
  await section(page, 'Manufacturer').click();
  await problem(page, 'Logo required').click();
  const logo = page.locator('[data-key="CompanyLogo"]').getByRole('button', {
    name: 'Choose file',
  });
  await expect(logo).toBeFocused();

  await button(page, 'Remove group').click();
  await button(page, 'Remove markings').click();
  // The button that opened the dialog now offers to add the group again.
  await expect(button(page, 'Add marking')).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(page.locator('[data-key="MarkingFile"]')).toBeVisible();
  await expect(logo).not.toBeFocused();
  await expect(button(page, 'Remove group')).toBeFocused();

  // Asking for the same correction again still returns to its field.
  await problem(page, 'Logo required').click();
  await expect(logo).toBeFocused();
});

for (const viewport of [
  { width: 1280, height: 720 },
  { width: 390, height: 844 },
]) {
  test(`opens the collapsed group around a field and returns to it on request at ${viewport.width} px`, async ({
    page,
    browser,
  }) => {
    // Only a file from elsewhere can hold a country code the editor would not offer.
    await openSample(page);
    await saved(page);
    await button(page, 'History').click();
    const backup = JSON.parse((await download(page, 'Back up draft')).toString());
    const origin = elements(backup.environment).find((item) => item.idShort === 'CountryOfOrigin');
    expect(origin).toBeDefined();
    origin!.value = 'de';

    const fresh = await browser.newPage({ viewport });
    try {
      await fresh.goto(new URL('/studio', page.url()).href);
      await button(fresh, 'Open file').click();
      await fresh
        .getByRole('dialog')
        .locator('input[type=file]')
        .setInputFiles({
          name: 'Pump.studio.json',
          mimeType: 'application/json',
          buffer: Buffer.from(JSON.stringify(backup)),
        });
      await button(fresh, 'Restore as new draft').click();
      await saved(fresh);
      await button(fresh, 'Use 52062').click();
      const field = fresh.locator('[id="studio-CountryOfOrigin"]');
      await expect(field).toHaveCount(0);

      // The country of origin is now the only template problem left.
      const line = problem(fresh, 'Template fields');
      await expect(line).toContainText('1 to fix');
      await line.click();
      await expect(section(fresh, 'Product')).toHaveAttribute('aria-current', 'page');
      await expect(fresh.locator('details.moreFields')).toHaveAttribute('open', '');
      await expect(field).toBeFocused();
      await expect(field).toBeInViewport();

      // The same request, now from the keyboard, works after the user has moved elsewhere.
      await fresh.locator('[id="studio-SerialNumber"]').focus();
      await line.focus();
      await fresh.keyboard.press('Enter');
      await expect(field).toBeFocused();
      await expect(field).toBeInViewport();

      await expect(fresh.getByText('Use a two-letter uppercase country code.')).toBeVisible();
      await field.selectOption('DE');
      await expect(line).toHaveCount(0);
      await saved(fresh);
      await button(fresh, 'Undo').click();
      await expect(line).toContainText('1 to fix');
    } finally {
      await fresh.close();
    }
  });
}

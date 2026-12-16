import { expect, test } from '@playwright/test';
import { button, dialog, review, saved } from './published-helpers';

test('starts with the chosen release and opens all installed guides without a catalogue request', async ({
  page,
}) => {
  const requests: string[] = [];
  page.on('request', (req) => {
    if (/\/api\/studio\/(?:catalogue|guides\/)/.test(req.url())) requests.push(req.url());
  });
  await page.goto('/studio');
  const starts = page.getByRole('region', { name: 'Start with a template' });
  const selected = dialog(page).locator('.templateChoices .choice[aria-pressed=true]');
  for (const [code, version] of [
    ['02006', '4.0'],
    ['02003', '2.0.4'],
    ['02004', '2.0.3'],
    ['02034', '1.0.1'],
    ['02066', '1.0.1'],
  ]) {
    const choice = starts.getByRole('button', { name: new RegExp('IDTA ' + code) });
    await choice.focus();
    await choice.press('Enter');
    await expect(selected).toContainText('IDTA ' + code + ' · v' + version);
    await page.keyboard.press('Escape');
    await expect(choice).toBeFocused();
  }
  await starts.getByRole('button', { name: 'Browse all guides (77)' }).click();
  const choices = dialog(page).locator('.templateChoices .choice');
  await expect(choices).toHaveCount(77);
  await dialog(page).getByRole('searchbox').fill('02001@1.0.3');
  await expect(choices).toHaveCount(2);
  await button(page, 'Close').click();
  await button(page, 'New product').click();
  await expect(choices).toHaveCount(5);
  await expect(selected).toContainText('IDTA 02006 · v4.0');
  expect(requests).toEqual([]);
});

test('combines draft status with search, clears an empty result and distinguishes export checks', async ({
  page,
}) => {
  await page.goto('/studio');
  await button(page, 'Open example').click();
  await expect(page.getByRole('heading', { name: 'Digital Nameplate' })).toBeVisible();
  await button(page, 'Supplier Studio home').click();
  const filters = page.getByRole('group', { name: 'Filter products' });
  const search = page.getByRole('searchbox', { name: 'Find a product' });
  const rows = page.locator('.productOpen');
  await expect(rows).toHaveCount(2);
  await filters.getByRole('button', { name: 'Needs input 1' }).click();
  await expect(rows).toHaveCount(1);
  await expect(rows).toContainText('Pump P-402');
  await search.fill('p-403');
  await expect(rows).toHaveCount(0);
  await expect(button(page, 'Check catalogue')).toBeDisabled();
  await filters.getByRole('button', { name: 'Ready to check 1' }).click();
  await expect(rows).toHaveCount(1);
  await expect(rows).toContainText('Pump P-403');
  await button(page, 'Check catalogue').click();
  await expect(dialog(page).getByRole('checkbox')).toHaveCount(1);
  await expect(dialog(page)).toContainText('Pump P-403');
  await expect(dialog(page)).not.toContainText('Pump P-402');
  await expect(dialog(page)).toContainText('IDs are checked across all products');
  await button(page, 'Run checks').click();
  await expect(button(page, 'Download ZIP')).toBeVisible();
  await button(page, 'Close').click();
  await page.getByLabel('Hide examples').check();
  await expect(rows).toHaveCount(0);
  await button(page, 'Clear filters').click();
  await expect(search).toBeFocused();
  await expect(search).toHaveValue('');
  await expect(rows).toHaveCount(2);
  await expect(page.getByLabel('Hide examples')).not.toBeChecked();
  await search.fill('Centrifugal pump');
  await expect(rows).toHaveCount(2);
  await search.fill('https://example.com/products/pump-P402');
  await expect(rows).toHaveCount(1);
  await expect(rows).toContainText('Pump P-402');
  await search.fill('IDTA02006');
  await expect(rows).toHaveCount(2);
  await rows.filter({ hasText: 'P-402' }).click();
  await button(page, 'Use 52062').click();
  await expect(page.getByText('Saved on this device', { exact: true })).toBeVisible();
  await button(page, 'Supplier Studio home').click();
  await expect(filters.getByRole('button', { name: 'Ready to check 2' })).toBeVisible();
  await expect(page.getByText('Ready to download', { exact: true })).toHaveCount(0);
});

test('offers the same starting points and status controls on a narrow German screen', async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 780 });
  await page.goto('/studio');
  await button(page, 'Switch to German').click();
  await expect(
    page.getByRole('button', { name: /IDTA 02066 Produktionskennzahlen/ })
  ).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
  await button(page, 'Beispiel öffnen').click();
  await expect(page.locator('.workspaceGrid')).toBeVisible();
  await button(page, 'Supplier Studio Startseite').click();
  await page.getByRole('button', { name: 'Eingabe fehlt 1' }).click();
  await expect(page.locator('.productOpen')).toHaveCount(1);
  const clipped = await page
    .locator('.workbar button')
    .evaluateAll((buttons) =>
      buttons
        .filter((button) => button.scrollWidth > button.clientWidth + 1)
        .map((button) => button.textContent)
    );
  expect(clipped).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
});

test('keeps the home destination when the example finishes after a navigation', async ({
  page,
}) => {
  let release!: () => void;
  const paused = new Promise<void>((resume) => {
    release = resume;
  });
  await page.route('**/studio-assets/example-catalogue.csv', async (route) => {
    await paused;
    await route.continue();
  });
  await page.goto('/studio');
  try {
    await button(page, 'Open example').click();
    await expect(page.getByText('Preparing two example products…')).toBeVisible();
    await button(page, 'Supplier Studio home').click();
  } finally {
    release();
  }
  await expect(page.getByText('Preparing two example products…')).toHaveCount(0);
  await expect(page).toHaveURL(/\/studio$/);
  await expect(page.locator('.productOpen')).toHaveCount(2);
  await page.reload();
  await expect(page.locator('.productOpen')).toHaveCount(2);
});

test('edits a loaded product offline and checks the saved change after reconnecting', async ({
  page,
  context,
}) => {
  await page.goto('/studio');
  await button(page, 'Open example').click();
  const postcode = page.getByLabel('Postal code', { exact: true });
  const original = await postcode.inputValue();
  await saved(page);

  const requests: string[] = [];
  page.on('request', (request) => {
    const path = new URL(request.url()).pathname;
    if (path.startsWith('/api/')) requests.push(path);
  });
  await context.setOffline(true);
  await button(page, 'Supplier Studio home').click();
  await button(page, 'Needs input 1').click();
  await page.getByRole('searchbox', { name: 'Find a product' }).fill('P-402');
  await page.locator('.productOpen').filter({ hasText: 'P-402' }).click();
  await button(page, 'Use 52062').click();
  await expect(postcode).toHaveValue('52062');
  await button(page, 'Undo').click();
  await expect(postcode).toHaveValue(original);
  await button(page, 'Redo').click();
  await expect(postcode).toHaveValue('52062');
  await saved(page);
  await expect(button(page, 'Download AASX')).toHaveCount(0);
  await button(page, 'Supplier Studio home').click();
  await expect(button(page, 'Ready to check 2')).toBeVisible();
  expect(requests).toEqual([]);

  await context.setOffline(false);
  await page.reload();
  await page.locator('.productOpen').filter({ hasText: 'P-402' }).click();
  await expect(postcode).toHaveValue('52062');
  const { report } = await review(page);
  expect(report.ready).toBe(true);
  await expect(button(page, 'Download AASX')).toBeVisible();
});

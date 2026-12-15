import { readFile } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { gunzipSync } from 'node:zlib';
import { expect, test, type Page } from '@playwright/test';

const dialog = (page: Page) => page.getByRole('dialog');
const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true });
const choose = (page: Page, code: string) =>
  dialog(page)
    .getByRole('button', { name: new RegExp('^IDTA ' + code + ' ·') })
    .click();

test('opens a specific earlier patch in classic and checks source bytes locally', async ({
  page,
}) => {
  await page.goto('/studio');
  await button(page, 'IDTA catalogue').click();
  const view = dialog(page);
  const search = view.getByRole('searchbox');
  await search.fill('02004');
  await choose(page, '02004');
  await expect(view.getByRole('combobox')).toHaveValue('2.0.4');
  await expect(button(page, 'Use guided template')).toBeEnabled();
  await view.getByRole('combobox').selectOption('2.0.3');
  await expect(button(page, 'Use guided template')).toBeEnabled();
  await expect(view.getByRole('combobox')).toHaveValue('2.0.3');
  const [classic] = await Promise.all([
    page.waitForEvent('popup'),
    view.getByRole('link', { name: 'Open in classic editor' }).click(),
  ]);
  try {
    await expect(classic.locator('#template-version')).toHaveValue('2.0.3');
    await expect(classic.locator('.template-version').first()).toHaveText('v2.0.3');
  } finally {
    await classic.close();
  }
  await button(page, 'Back to results').click();
  await expect(view.getByRole('button', { name: /^IDTA 02004/ })).toBeFocused();
  await search.fill('IDTA 02004 v2.0.3');
  await expect(view.getByRole('listitem')).toHaveCount(1);
  await search.fill('02034');
  await choose(page, '02034');
  await expect(view.getByText(/ZIP blocked by/)).toContainText('Product identifiers');
  const file = gunzipSync(
    await readFile('../backend/app/services/studio/resources/02034-1.0.1.json.gz')
  );
  const traffic: string[] = [];
  page.on('request', (req) => traffic.push(req.url()));
  const input = view.locator('input[type=file]');
  await input.setInputFiles({ name: 'renamed.json', mimeType: 'application/json', buffer: file });
  await expect(view.getByRole('status')).toHaveText(
    'Exact SHA-256 match · IDTA 02034-1-0-1 Template_BackendSpecificMaterialInformation.json' +
      ' · IDTA 02034-1-0-1 Template_BackendSpecificMaterialInformation_forAASMetamodelV3.1.json'
  );
  const changed = Buffer.from(file);
  changed[0] ^= 1;
  await input.setInputFiles({
    name: 'renamed.json',
    mimeType: 'application/json',
    buffer: changed,
  });
  await expect(view.getByRole('status')).toContainText('No exact match');
  expect(traffic.filter((url) => url.includes('/api/'))).toEqual([]);
  await view.getByRole('combobox').selectOption('1.0');
  await expect(view.getByRole('status')).toBeEmpty();
});

test('finds both file names in an older patch without uploading or replacing filters', async ({
  page,
}) => {
  await page.goto('/studio');
  await button(page, 'IDTA catalogue').click();
  const view = dialog(page);
  const search = view.getByRole('searchbox');
  await search.fill('02066');
  const lookup = view.locator('.libraryToolbar input[type=file]');
  const names = view
    .locator('.libraryIdentified')
    .getByRole('button', { name: /^IDTA 02004 · v2\.0\.3/ });
  const file = gunzipSync(
    await readFile('../backend/app/services/studio/resources/02004-2.0.3.json.gz')
  );
  const traffic: string[] = [];
  page.on('request', (req) => traffic.push(req.url()));
  const input = { name: 'private.json', mimeType: 'application/json', buffer: file };
  await lookup.setInputFiles(input);
  await expect(names).toHaveCount(2);
  await expect(view).not.toContainText('private.json');
  await names.last().click();
  await expect(view.getByRole('combobox')).toHaveValue('2.0.3');
  await button(page, 'Back to results').click();
  await expect(names.last()).toBeFocused();
  await expect(search).toHaveValue('02066');
  const changed = Buffer.from(file);
  changed[0] ^= 1;
  await lookup.setInputFiles({ ...input, buffer: changed });
  await expect(view.getByText('No exact match in the catalogue.')).toBeVisible();
  await expect(names).toHaveCount(0);
  await button(page, 'Clear result').click();
  await expect(button(page, 'Find by local file')).toBeFocused();
  await lookup.setInputFiles(input);
  await expect(names).toHaveCount(2);
  await button(page, 'Reset').click();
  await expect(view.locator('.libraryIdentified')).toHaveCount(0);
  expect(traffic.filter((url) => url.includes('/api/'))).toEqual([]);
});

test('clearing a pending file check restores keyboard focus and ignores a late failure', async ({
  page,
}) => {
  await page.goto('/studio');
  await button(page, 'IDTA catalogue').click();
  const view = dialog(page);
  const picker = button(page, 'Find by local file');
  const input = view.locator('.libraryToolbar input[type=file]');
  const file = join(dirname(test.info().file), 'fixtures', '02016.aasx');
  // Delay only the first selected file. The next selection still uses the real browser reader.
  await input.evaluate((node: HTMLInputElement) => {
    node.addEventListener(
      'change',
      () => {
        node.files![0].arrayBuffer = () =>
          new Promise<ArrayBuffer>((_, reject) => {
            node.addEventListener('fail-read', () => reject(new Error('Read interrupted')), {
              once: true,
            });
          });
      },
      { once: true }
    );
  });
  await input.setInputFiles(file);
  await expect(picker).toBeDisabled();
  await expect(view.getByText('Checking…')).toBeVisible();
  await button(page, 'Clear result').press('Enter');
  await expect(picker).toBeEnabled();
  await expect(picker).toBeFocused();
  await expect(view.locator('.libraryIdentified')).toHaveCount(0);

  await input.setInputFiles(file);
  const matches = view.locator('.libraryIdentified').getByRole('button', { name: /^IDTA 02016/ });
  await expect(matches).toHaveCount(2);
  await input.dispatchEvent('fail-read');
  const earlier = matches.filter({ hasText: 'IDTA 02016 · v2.0 ·' });
  await earlier.press('Enter');
  await expect(view.getByRole('combobox')).toHaveValue('2.0');
  await button(page, 'Back to results').press('Enter');
  await expect(earlier).toBeFocused();
});

test('offers both releases with the same AASX bytes and preserves the filtered CSV', async ({
  page,
}) => {
  await page.goto('/studio');
  await button(page, 'IDTA catalogue').click();
  const view = dialog(page);
  await view.getByRole('searchbox').fill('02034');
  await view.getByRole('combobox', { name: 'Coverage' }).selectOption('guided');
  async function csv() {
    const [download] = await Promise.all([
      page.waitForEvent('download'),
      button(page, 'Save CSV').click(),
    ]);
    return readFile(await download.path(), 'utf8');
  }
  const before = await csv();
  expect(before).toContain('IDTA 02034');
  expect(before).not.toContain('IDTA 02016');
  const traffic: string[] = [];
  page.on('request', (req) => traffic.push(req.url()));
  await view
    .locator('.libraryToolbar input[type=file]')
    .setInputFiles(join(dirname(test.info().file), 'fixtures', '02016.aasx'));
  const matches = view.locator('.libraryIdentified').getByRole('button', { name: /^IDTA / });
  await expect(matches).toHaveCount(2);
  for (const version of ['2.0', '2.0.1']) {
    const result = matches.filter({ hasText: 'IDTA 02016 · v' + version + ' ·' });
    await result.click();
    await expect(view.getByRole('combobox')).toHaveValue(version);
    await button(page, 'Back to results').click();
    await expect(result).toBeFocused();
  }
  expect(traffic.filter((url) => /^https?:/.test(url))).toEqual([]);
  expect(await csv()).toEqual(before);
});

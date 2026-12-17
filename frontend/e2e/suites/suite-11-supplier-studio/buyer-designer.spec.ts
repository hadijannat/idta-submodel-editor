import { createHash } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { expect, test, type Page } from '@playwright/test';
import type { BuyerRequest } from '../../../src/studio/types';
import { button, dialog, download, review, saved } from './studio-helpers';

const step = (page: Page, name: string) =>
  dialog(page)
    .getByRole('navigation')
    .getByRole('button', { name: new RegExp(name) });
const combo = (page: Page, name: string) =>
  dialog(page).getByRole('combobox', { name, exact: true });
const field = (page: Page) => page.getByRole('searchbox', { name: 'Find a field' });
const pathOf = (page: Page) => dialog(page).locator('.designPath');
const fileInput = (page: Page) => dialog(page).locator('input[type=file]');
const width = async (page: Page) =>
  expect(await dialog(page).evaluate((n) => n.scrollWidth - n.clientWidth)).toBeLessThanOrEqual(1);

async function begin(page: Page, name = 'North plant pumps') {
  await button(page, 'Design requirements').click();
  await page.getByLabel('Request name', { exact: true }).fill(name);
  await dialog(page)
    .locator('.designResults')
    .getByRole('button', { name: /Digital Nameplate/ })
    .click();
}
async function add(page: Page, path: string, operator = 'present') {
  await field(page).fill(path);
  await expect(pathOf(page)).toHaveText(path);
  await button(page, 'Add rule').click();
  await combo(page, 'Condition').selectOption(operator);
}
async function openRequest(page: Page, buffer: Buffer) {
  await fileInput(page).setInputFiles({
    name: 'procurement.request.json',
    mimeType: 'application/json',
    buffer,
  });
}

test('authors and issues a request, preserves the first version and checks its exact bytes with a fresh supplier', async ({
  page,
  browser,
}) => {
  await page.goto('/studio');
  await begin(page);
  await button(page, 'Field rules').click();
  await add(page, 'TypeNameOfProduct', 'languages');
  await page.getByLabel('Language 1', { exact: true }).fill('en');
  await button(page, 'Add language').click();
  await page.getByLabel('Language 2', { exact: true }).fill('de');
  await page
    .getByRole('textbox', { name: 'Note for the supplier' })
    .fill('Use the published product name.');
  await add(page, 'UniqueProductIdentifier', 'https');
  await add(page, 'SerialNumber');
  await add(page, 'CompanyLogo', 'mediaTypes');
  await page.getByLabel('Media type 1', { exact: true }).fill('image/svg+xml');
  await button(page, 'Add media type').click();
  await page.getByLabel('Media type 2', { exact: true }).fill('image/png');
  await add(page, 'ManufacturerName', 'languages');
  await combo(page, 'Priority').selectOption('recommended');
  await combo(page, 'Scope').selectOption('any');
  await page.getByLabel('Language 1', { exact: true }).fill('fr');
  await button(page, 'Delivery').click();
  await page.getByLabel('Independent BaSyx read-back').check();
  await page.getByLabel('Embed all files').check();
  await button(page, 'Check request').click();
  await expect(dialog(page)).toContainText('Request checked');
  const bytes = await download(page, 'Download request');
  const request: BuyerRequest = JSON.parse(bytes.toString());
  expect(request.guides[0].rules.map((r) => r.operator)).toEqual([
    'languages',
    'https',
    'present',
    'mediaTypes',
    'languages',
  ]);
  expect(request.guides[0].rules[4]).toMatchObject({ severity: 'recommended', scope: 'any' });
  const digest = createHash('sha256').update(bytes).digest('hex');
  await expect(dialog(page)).toContainText(digest);
  await button(page, 'Save locally').click();
  await expect(button(page, 'Saved locally')).toBeDisabled();
  await button(page, 'New revision').click();
  await expect(page.getByLabel('Revision', { exact: true })).toHaveValue('1.1');
  await button(page, 'Field rules').click();
  await field(page).fill('SerialNumber');
  await button(page, 'Remove rule').click();
  await step(page, 'Review and share').click();
  const changes = dialog(page).locator('.termChanges');
  await expect(changes).toContainText('SerialNumber');
  await expect(changes).toContainText('1.1');
  await button(page, 'Save locally').click();
  await expect(button(page, 'Saved locally')).toBeDisabled();
  await button(page, 'Close').click();
  await page.reload();
  await button(page, 'Design requirements').click();
  await combo(page, 'Start from').selectOption({ label: 'North plant pumps · v1.0' });
  await step(page, 'Review and share').click();
  expect(await download(page, 'Download request')).toEqual(bytes);
  await button(page, 'Close').click();
  await expect(button(page, 'Open example')).toBeVisible();

  const supplier = await browser.newPage();
  try {
    await supplier.goto(new URL('/studio', page.url()).href);
    await button(supplier, 'Open example').click();
    await button(supplier, 'Use 52062').click();
    await saved(supplier);
    await button(supplier, 'Buyer requirements').click();
    await openRequest(supplier, bytes);
    await expect(dialog(supplier)).toContainText('Use the published product name.');
    await button(supplier, 'Apply request').click();
    await saved(supplier);
    const first = await review(supplier);
    expect(first.report.ready).toBe(false);
    await dialog(supplier)
      .getByRole('listitem')
      .filter({ hasText: 'TypeNameOfProduct' })
      .getByRole('button', { name: 'Go to field' })
      .click();
    await supplier.getByLabel('Product name · DE', { exact: true }).fill('Kreiselpumpe');
    await saved(supplier);
    const result = await review(supplier);
    expect(result.report).toMatchObject({
      ready: true,
      buyer: request,
      buyerSha256: digest,
      reader: { status: 'passed' },
    });
    expect(result.report.requirements?.[0].rules.map((r) => r.passed)).toEqual([
      true,
      true,
      true,
      true,
      false,
    ]);
    expect((await download(supplier, 'Buyer ZIP')).length).toBeGreaterThan(500);
  } finally {
    await supplier.close();
  }
});

test('rejects a conflicting saved revision and invalid imports without losing the previous terms', async ({
  page,
  context,
}) => {
  const second = await context.newPage();
  try {
    await Promise.all([page.goto('/studio'), second.goto('/studio')]);
    await begin(page);
    await begin(second);
    await step(page, 'Review and share').click();
    await button(page, 'Save locally').click();
    await expect(button(page, 'Saved locally')).toBeDisabled();
    await button(second, 'Field rules').click();
    await add(second, 'SerialNumber', 'equals');
    await second.getByRole('textbox', { name: 'Value', exact: true }).fill('000067');
    await step(second, 'Review and share').click();
    await button(second, 'Save locally').click();
    await expect(dialog(second)).toContainText('Could not save this buyer request');
    await expect(dialog(second)).toContainText('000067');
    await expect(button(second, 'Start product')).toHaveCount(0);
    await button(second, 'Check again').click();
    await button(second, 'Download request').click();
    await expect(dialog(second).getByRole('alert')).toContainText('different terms');
    await expect(button(second, 'Download request')).toHaveCount(0);
    await step(second, 'Guides').click();
    await second.getByLabel('Revision', { exact: true }).fill('1.2');

    await openRequest(second, Buffer.from('{"schemaVersion": 9}'));
    await button(second, 'Discard changes').click();
    await expect(dialog(second).getByRole('alert')).toBeVisible();
    await expect(step(second, 'Review and share')).toBeDisabled();
    await button(second, 'Return to previous request').click();
    await step(second, 'Review and share').click();
    const data = JSON.parse((await download(second, 'Download request')).toString());
    expect(data.guides[0].rules[0].values).toEqual(['000067']);
    expect(data.version).toBe('1.2');
    await button(second, 'Save locally').click();
    await expect(button(second, 'Saved locally')).toBeDisabled();
    await page.reload();
    await button(page, 'Design requirements').click();
    await combo(page, 'Start from').selectOption({ label: 'North plant pumps · v1.0' });
    await step(page, 'Review and share').click();
    expect(
      JSON.parse((await download(page, 'Download request')).toString()).guides[0].rules
    ).toHaveLength(0);
  } finally {
    await second.close();
  }
});

test('keeps the previous service result out of a different guide and refuses a changed field catalogue', async ({
  page,
}) => {
  await page.goto('/studio');
  await begin(page);
  await dialog(page)
    .locator('.designResults')
    .getByRole('button', { name: /Technical Data/ })
    .click();
  let unblock!: () => void;
  const wait = new Promise<void>((resolve) => {
    unblock = resolve;
  });
  const target = '**/requirements/fields/02006';
  const first = page.waitForRequest((r) => r.url().endsWith('/requirements/fields/02006'));
  let damage = false;
  await page.route(target, async (route) => {
    const changed = damage;
    const response = await route.fetch();
    if (!changed) {
      await wait;
      // Switching guides cancels the previous in-flight request.
      await route.fulfill({ response }).catch(() => {});
      return;
    }
    const value = await response.json();
    value.fields[0].operators = ['present'];
    await route.fulfill({ response, json: value });
  });
  await button(page, 'Field rules').click();
  await first;
  await combo(page, 'Selected guide').selectOption('02003');
  await expect(field(page)).toBeVisible();
  const path = await pathOf(page).innerText();
  unblock();
  await expect(combo(page, 'Selected guide')).toHaveValue('02003');
  await expect(pathOf(page)).toHaveText(path);
  damage = true;
  await combo(page, 'Selected guide').selectOption('02006');
  await expect(dialog(page).getByRole('alert')).toContainText('guide has changed');
  await expect(button(page, 'Add rule')).toHaveCount(0);
  await page.unroute(target);
  await button(page, 'Retry').click();
  await expect(field(page)).toBeVisible();
  await page.route('**/requirements/fields/*', (route) => route.abort());
  await combo(page, 'Selected guide').selectOption('02003');
  await expect(pathOf(page)).toHaveText(path);
  await combo(page, 'Selected guide').selectOption('02006');
  await expect(field(page)).toBeVisible();
  await add(page, 'SerialNumber');
  await page.route(
    '**/requirements/validate',
    async (route) => {
      const response = await route.fetch();
      await route.fulfill({ response, json: { ...(await response.json()), version: '8.2' } });
    },
    { times: 1 }
  );
  await step(page, 'Review and share').click();
  await expect(dialog(page).getByRole('alert')).toContainText('different terms');
  await expect(button(page, 'Download request')).toHaveCount(0);
  await button(page, 'Check again').click();
  await expect(button(page, 'Download request')).toBeEnabled();
});

test('keeps an unavailable field visible, checks numeric limits and preserves a template choice with a trailing space', async ({
  page,
}) => {
  await page.goto('/studio');
  await button(page, 'Design requirements').click();
  await page.getByLabel('Request name', { exact: true }).fill('Machine service');
  const search = page.getByRole('searchbox', { name: 'Search guides' });
  for (const key of ['02021', '02010', '02066']) {
    await search.fill(key);
    await dialog(page)
      .locator('.designResults')
      .getByRole('button', { name: new RegExp('IDTA ' + key + ' ·') })
      .first()
      .click();
  }
  await button(page, 'Field rules').click();
  await field(page).fill('TransformationMechanism.RackDrive.MovingPart');
  await expect(dialog(page)).toContainText('conflicting types');
  await expect(button(page, 'Add rule')).toHaveCount(0);
  await combo(page, 'Selected guide').selectOption('02010@1.0.3');
  await add(page, 'ServiceRequestNotification.ServiceType', 'oneOf');
  await combo(page, 'Value 1').selectOption('Service Hotline Support ');
  await combo(page, 'Selected guide').selectOption('02066');
  await add(page, 'GoodPart.currentValue', 'between');
  await page.getByLabel('Minimum', { exact: true }).fill('8.00001');
  await page.getByLabel('Maximum', { exact: true }).fill('8');
  await step(page, 'Review and share').click();
  await expect(dialog(page)).toContainText('ascending order');
  await dialog(page)
    .getByRole('button', { name: /^Edit field/ })
    .click();
  await expect(pathOf(page)).toHaveText('GoodPart.currentValue');
  await page.getByLabel('Maximum', { exact: true }).fill('9');
  await step(page, 'Review and share').click();
  const data = JSON.parse((await download(page, 'Download request')).toString());
  expect(data.guides[1].rules[0].values).toEqual(['Service Hotline Support ']);
  expect(data.guides[2].rules[0].values).toEqual(['8.00001', '9']);
});

test('copies a v1 request without losing its package conditions and blocks impossible AAS 3.0 XML reader terms', async ({
  page,
}) => {
  const original = await readFile(
    new URL('../../../../docs/features/pump-buyer.request.json', import.meta.url)
  );
  const terms = JSON.parse(original.toString());
  await page.goto('/studio');
  await button(page, 'Design requirements').click();
  await openRequest(page, original);
  await expect(dialog(page)).toContainText('original v1 terms');
  await expect(page.getByLabel('Revision', { exact: true })).toHaveValue('1.1');
  await step(page, 'Delivery').click();
  await combo(page, 'AAS model').selectOption('3.0');
  await combo(page, 'File format').selectOption('aasx-xml');
  await expect(dialog(page).getByRole('alert')).toContainText('BaSyx 2.1');
  await button(page, 'Check request').click();
  await expect(button(page, 'Download request')).toHaveCount(0);
  await button(page, 'Edit request').click();
  await expect(page.getByLabel('Independent BaSyx read-back')).toBeChecked();
  await combo(page, 'AAS model').selectOption('3.1');
  await combo(page, 'File format').selectOption('aasx-json');
  await button(page, 'Check request').click();
  const value = JSON.parse((await download(page, 'Download request')).toString());
  expect(value).toMatchObject({ ...terms, schemaVersion: 2, version: '1.1' });
  expect(value.guides[0].guide).toBe('02006');
  await button(page, 'Start product').click();
  await expect(dialog(page)).toContainText(terms.name);
  await expect(dialog(page).getByRole('button', { name: /IDTA 02006 · v4.0/ })).toHaveAttribute(
    'aria-pressed',
    'true'
  );
});

test('supports the German keyboard workflow, exact guide searches and phone layout', async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 780 });
  await page.goto('/studio');
  await button(page, 'Switch to German').click();
  const open = button(page, 'Anforderungen gestalten');
  await open.focus();
  await page.keyboard.press('Enter');
  await page.getByLabel('Name der Anfrage', { exact: true }).fill('Baureihe Nord');
  const search = page.getByRole('searchbox', { name: 'Vorlagen suchen' });
  await search.fill('02004');
  await expect(dialog(page).locator('.designResults button')).toHaveCount(2);
  await search.fill('PEA');
  await dialog(page).locator('.designResults').getByRole('button', { name: /PEA/ }).first().click();
  await width(page);
  await button(page, 'Feldregeln').click();
  await expect(page.getByRole('searchbox', { name: 'Feld suchen' })).toBeVisible();
  await width(page);
  await step(page, 'Prüfen und teilen').click();
  const file = JSON.parse((await download(page, 'Anfrage herunterladen')).toString());
  expect(file.guides[0].guide).toBe('02001@1.0.3~pea');
  await width(page);
  await page.keyboard.press('Escape');
  await button(page, 'Änderungen verwerfen').click();
  await expect(open).toBeFocused();
});

test('keeps unsaved terms on hash navigation, cancels slow checks and confirms discard in the app', async ({
  page,
}) => {
  await page.goto('/studio');
  await begin(page);
  await page.evaluate(() => {
    window.location.hash = 'product/unavailable';
  });
  await expect(page.getByLabel('Request name', { exact: true })).toHaveValue('North plant pumps');
  await page.keyboard.press('Escape');
  await button(page, 'Keep editing').click();
  await expect(page.getByLabel('Revision', { exact: true })).toHaveValue('1.0');
  let release!: () => void;
  const wait = new Promise<void>((resolve) => {
    release = resolve;
  });
  const ready = page.waitForRequest(
    (r) => r.url().endsWith('/requirements/validate') && r.method() === 'POST'
  );
  await page.route(
    '**/requirements/validate',
    async (route) => {
      const response = await route.fetch();
      await wait;
      await route.fulfill({ response }).catch(() => {});
    },
    { times: 1 }
  );
  await step(page, 'Review and share').click();
  await ready;
  await button(page, 'Cancel').click();
  await step(page, 'Guides').click();
  await page.getByLabel('Revision', { exact: true }).fill('2.5');
  release();
  await step(page, 'Review and share').click();
  expect(JSON.parse((await download(page, 'Download request')).toString()).version).toBe('2.5');
  await button(page, 'New revision').click();
  await page.keyboard.press('Escape');
  await button(page, 'Discard changes').click();
  await expect(dialog(page)).toHaveCount(0);
});

test('links oversized notes to the field and retains a downloaded revision until the designer closes', async ({
  page,
}) => {
  await page.goto('/studio');
  await begin(page);
  await button(page, 'Field rules').click();
  await add(page, 'SerialNumber');
  const note = page.getByRole('textbox', { name: 'Note for the supplier' });
  await note.fill('x'.repeat(281));
  await step(page, 'Review and share').click();
  await expect(dialog(page).getByRole('alert')).toContainText('280');
  await button(page, 'Edit field · SerialNumber').click();
  await expect(note).toHaveValue('x'.repeat(281));
  await note.fill('Keep the leading zeros');
  await step(page, 'Review and share').click();
  await download(page, 'Download request');
  await step(page, 'Field rules').click();
  await field(page).fill('SerialNumber');
  await note.fill('Include the plant prefix');
  await step(page, 'Review and share').click();
  await expect(dialog(page).getByRole('alert')).toContainText('different terms');
  await expect(button(page, 'Download request')).toHaveCount(0);
  await step(page, 'Guides').click();
  await page.getByLabel('Revision', { exact: true }).fill('1.1');
  await step(page, 'Review and share').click();
  expect(JSON.parse((await download(page, 'Download request')).toString()).version).toBe('1.1');
});

test('a blocked browser download never clears the buyer’s only unsaved copy', async ({ page }) => {
  await page.goto('/studio');
  await begin(page);
  await step(page, 'Review and share').click();
  await page.evaluate(() => {
    HTMLAnchorElement.prototype.click = function () {
      document.body.dataset.suppressed = this.download;
    };
  });
  await button(page, 'Download request').click();
  await expect(page.locator('body')).toHaveAttribute('data-suppressed', /request\.json$/);
  await page.keyboard.press('Escape');
  await expect(button(page, 'Keep editing')).toBeVisible();
  await button(page, 'Keep editing').click();
  const unloadProtected = () =>
    page.evaluate(() => !window.dispatchEvent(new Event('beforeunload', { cancelable: true })));
  expect(await unloadProtected()).toBe(true);
  await expect(dialog(page)).toContainText('North plant pumps');
  await button(page, 'Save locally').click();
  await expect(button(page, 'Saved locally')).toBeDisabled();
  expect(await unloadProtected()).toBe(false);
  await button(page, 'Close').click();
  await expect(dialog(page)).toHaveCount(0);
});

test('recovers a private draft when the local revision check is unavailable', async ({
  page,
  browser,
}) => {
  await page.addInitScript(() =>
    Object.defineProperty(window, 'indexedDB', {
      get() {
        throw new Error('Storage disabled');
      },
    })
  );
  await page.goto('/studio');
  await begin(page);
  await step(page, 'Review and share').click();
  const issued: string[] = [];
  page.on('download', (file) => issued.push(file.suggestedFilename()));
  await button(page, 'Download request').click();
  await expect(dialog(page)).toContainText('Cannot check saved revisions');
  const bytes = await download(page, 'Save recovery copy');
  expect(issued).toEqual([expect.stringMatching(/\.request-draft$/)]);
  expect(() => JSON.parse(bytes.toString())).toThrow();
  await page.keyboard.press('Escape');
  await expect(button(page, 'Keep editing')).toBeVisible();
  const fresh = await browser.newPage();
  try {
    await fresh.goto(new URL('/studio', page.url()).href);
    await button(fresh, 'Design requirements').click();
    await fileInput(fresh).setInputFiles({
      name: 'pump.request-draft',
      mimeType: 'application/octet-stream',
      buffer: bytes,
    });
    await expect(fresh.getByLabel('Request name', { exact: true })).toHaveValue(
      'North plant pumps'
    );
    await expect(dialog(fresh)).toContainText('Unsaved');
    await step(fresh, 'Review and share').click();
    const request = await download(fresh, 'Download request');
    expect(JSON.parse(request.toString())).toMatchObject({
      name: 'North plant pumps',
      version: '1.0',
    });
    expect(bytes.subarray(-request.length)).toEqual(request);
  } finally {
    await fresh.close();
  }
});

test('reads the latest revision after a failed write in a stale tab', async ({ page, context }) => {
  const other = await context.newPage();
  try {
    await Promise.all([page.goto('/studio'), other.goto('/studio')]);
    await begin(page);
    await button(other, 'Design requirements').waitFor();
    await other.evaluate(() => {
      const put = IDBObjectStore.prototype.put;
      IDBObjectStore.prototype.put = function (...args) {
        const request = put.apply(this, args);
        if (this.name === 'preferences') {
          IDBObjectStore.prototype.put = put;
          request.addEventListener('success', () => this.transaction.abort(), { once: true });
        }
        return request;
      };
    });
    await begin(other);
    await button(other, 'Field rules').click();
    await add(other, 'SerialNumber');
    await step(other, 'Review and share').click();
    await button(other, 'Save locally').click();
    await expect(dialog(other)).toContainText('Could not save this buyer request');
    await step(page, 'Review and share').click();
    await button(page, 'Save locally').click();
    await expect(button(page, 'Saved locally')).toBeDisabled();
    await button(other, 'Check again').click();
    await button(other, 'Download request').click();
    await expect(dialog(other).getByRole('alert')).toContainText('different terms');
    await expect(button(other, 'Download request')).toHaveCount(0);
  } finally {
    await other.close();
  }
});

test('mounts extra catalogue findings only while expanded', async ({ page }) => {
  await page.goto('/studio');
  await button(page, 'Open example').click();
  await saved(page);
  await button(page, 'Supplier Studio home').click();
  await button(page, 'Check catalogue').click();
  await page.route('**/review?kind=batch', async (route) => {
    const response = await route.fetch();
    const batch = await response.json();
    const blocked = batch.products.find((row: { file?: string }) => !row.file);
    blocked.report.issues = Array.from({ length: 80 }, (_, i) => ({
      severity: 'error',
      group: 'buyer',
      path: '',
      message: 'Missing field ' + i,
    }));
    await route.fulfill({ response, json: batch });
  });
  await button(page, 'Run checks').click();
  const line = dialog(page).locator('.batchLine').filter({ hasText: 'Missing field 1' });
  await expect(line.locator('.problemRow')).toHaveCount(4);
  await line.getByText('More findings (76)').click();
  await expect(line.locator('.problemRow')).toHaveCount(80);
  await expect(line).toContainText('Missing field 79');
  await line.getByText('More findings (76)').click();
  await expect(line.locator('.problemRow')).toHaveCount(4);
});

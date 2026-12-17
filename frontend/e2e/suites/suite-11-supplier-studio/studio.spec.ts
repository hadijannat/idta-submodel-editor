import { createHash } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { expect, test, type Browser, type Page } from '@playwright/test';
import {
  button,
  download,
  elements,
  members,
  review as checkPackage,
  reviewTrigger,
  saved,
} from './studio-helpers';

function section(page: Page, name: string) {
  return page
    .getByRole('navigation', { name: 'Editing sections' })
    .getByRole('button', { name: new RegExp('^' + name) });
}
async function openSample(page: Page) {
  await page.goto('/studio');
  await button(page, 'Open example').click();
  await expect(page.getByRole('heading', { name: 'Digital Nameplate' })).toBeVisible();
  await expect(page.getByText('IDTA 02006 · Version 4.0')).toBeVisible();
  await expect(page.locator('.workspaceGrid')).toHaveCSS('display', 'grid');
}
async function openFileFromProduct(page: Page) {
  // On compact screens the file picker is on the home page.
  if (!(await button(page, 'Open file').isVisible()))
    await button(page, 'Supplier Studio home').click();
  await button(page, 'Open file').click();
}
// Dialog tests also cover rejected or interrupted requests.
async function openReview(page: Page) {
  await reviewTrigger(page).click();
  await expect(page.getByRole('dialog')).toBeVisible();
}

test('confirms a supplier value, recovers the draft and reopens the exact checked download', async ({
  page,
}) => {
  await openSample(page);
  await openReview(page);
  await expect(page.getByText('1 issue to fix')).toBeVisible();
  await expect(button(page, 'Download AASX')).toHaveCount(0);
  await button(page, 'Fix').click();
  await expect(page.getByLabel('Postal code', { exact: true })).toBeFocused();
  await button(page, 'Use 52062').click();
  await saved(page);
  await page.reload();
  await expect(page.getByLabel('Postal code', { exact: true })).toHaveValue('52062');
  await openReview(page);
  await expect(page.getByText('Ready to download')).toBeVisible();
  const receipt = await download(page, 'Save report');
  const report = JSON.parse(receipt.toString());
  const file = await download(page, 'Download AASX');
  expect(report.report.sha256).toBe(createHash('sha256').update(file).digest('hex'));
  expect(report.report.reader).toMatchObject({
    status: 'passed',
    modelMatches: true,
    attachments: 2,
    identifiables: 37,
  });
  expect(report.report.definitions).toBe(35);
  expect(report.acceptedValues).toContainEqual(
    expect.objectContaining({ key: 'PostalCode.en', row: 2, value: '52062' })
  );
  await saved(page);
  await openFileFromProduct(page);
  await page
    .getByRole('dialog')
    .locator('input[type=file]')
    .setInputFiles({ name: 'pump.aasx', mimeType: 'application/octet-stream', buffer: file });
  await expect(page.getByText('Model check passed', { exact: false })).toBeVisible();
  const compare = page.getByRole('dialog').locator('input[type=file]');
  await compare.setInputFiles({
    name: 'report.json',
    mimeType: 'application/json',
    buffer: receipt,
  });
  await expect(page.getByText(/Exact match. File size and SHA-256/)).toBeVisible();
  report.report.sha256 = 'f'.repeat(64);
  await compare.setInputFiles({
    name: 'changed.json',
    mimeType: 'application/json',
    buffer: Buffer.from(JSON.stringify(report)),
  });
  await expect(page.getByText(/This file differs from the checked download/)).toBeVisible();
  await page.getByRole('checkbox', { name: /Replace this local draft/ }).check();
  await button(page, 'Replace draft').click();
  await saved(page);
  await openReview(page);
  expect((await download(page, 'Download AASX')).equals(file)).toBe(true);
});

test('keeps undo local to each visit and saves the new branch after redo', async ({ page }) => {
  await openSample(page);
  const postal = page.getByLabel('Postal code', { exact: true });
  const undo = button(page, 'Undo');
  const redo = button(page, 'Redo');
  const original = await postal.inputValue();
  await button(page, 'Use 52062').click();
  await saved(page);
  await undo.click();
  await expect(postal).toHaveValue(original);
  await redo.click();
  await expect(postal).toHaveValue('52062');
  await undo.click();
  await postal.fill('10115');
  await expect(redo).toBeDisabled();
  await saved(page);
  // A hash change queues navigation. An Undo click in the same turn still reaches
  // the old editor and must not overwrite the product we just left.
  const products = page.getByLabel('Switch product');
  const other = await products.locator('option', { hasText: 'Pump P-403' }).getAttribute('value');
  await expect(undo).toBeEnabled();
  await undo.evaluate((control: HTMLButtonElement, id) => {
    location.hash = 'product/' + id;
    control.click();
  }, other);
  await expect(products.locator('option:checked')).toHaveText('Pump P-403');
  await expect(undo).toBeDisabled();
  await expect(redo).toBeDisabled();
  await page.goBack();
  await expect(postal).toHaveValue('10115');
  await expect(undo).toBeDisabled();
  await page.reload();
  await expect(postal).toHaveValue('10115');
  await expect(redo).toBeDisabled();
});

test('keeps product link feedback consistent from editing to delivery', async ({ page }) => {
  const visits: string[] = [];
  await page.route('https://site.test/**', (route) => {
    visits.push(route.request().url());
    return route.abort();
  });
  await openSample(page);
  await button(page, 'Use 52062').click();
  await section(page, 'Product').click();
  const link = page.locator('#studio-UniqueProductIdentifier');
  const message = page.locator('#studio-UniqueProductIdentifier-error');
  await link.fill('https://site.test:bad');
  await expect(link).toHaveAttribute('aria-invalid', 'true');
  await expect(message).toHaveText('Enter an HTTPS product link.');
  await saved(page);
  await button(page, 'Supplier Studio home').click();
  const pump = page.locator('.productOpen').filter({ hasText: 'Pump P-402' });
  await expect(pump).toContainText('1 to fix');
  await pump.click();
  await section(page, 'Product').click();
  await expect(link).toHaveValue('https://site.test:bad');
  await link.fill('https://site.test/a b');
  await expect(link).toHaveAttribute('aria-invalid', 'true');
  await expect(message).toHaveText('Enter an HTTPS product link.');
  const valid = 'HTTPS://site.test/a%20b';
  await link.fill(valid);
  await expect(link).toHaveAttribute('aria-invalid', 'false');
  await expect(message).toHaveCount(0);
  await saved(page);
  await button(page, 'Supplier Studio home').click();
  await expect(pump).toContainText('Ready to check');
  await pump.click();
  const result = await checkPackage(page);
  expect(result.report.ready).toBe(true);
  const identifier = elements(result.environment).find(
    (el) => el.idShort === 'UniqueProductIdentifier'
  );
  expect(identifier?.value).toBe(valid);
  expect(visits).toEqual([]);
});

test('directs a collision and a buyer-specific language requirement to the right fields', async ({
  page,
}) => {
  await openSample(page);
  await section(page, 'Identifiers').click();
  const id = page.getByLabel('Shell ID', { exact: true });
  const first = await id.inputValue();
  await page.getByLabel('Switch product').selectOption({ label: 'Pump P-403' });
  await section(page, 'Identifiers').click();
  const other = await id.inputValue();
  expect(other).not.toEqual(first);
  await id.fill(first);
  await saved(page);
  await openReview(page);
  await button(page, 'Fix').click();
  await expect(id).toBeFocused();
  // A correction should be stationary by the time the user can act on it.
  const shift = await id.evaluate(async (input) => {
    const top = input.getBoundingClientRect().top;
    for (let frame = 0; frame < 4; frame++) {
      await new Promise(requestAnimationFrame);
    }
    return Math.abs(input.getBoundingClientRect().top - top);
  });
  expect(shift).toBeLessThan(1);
  await button(page, 'Undo').click();
  await expect(id).toHaveValue(other);
  await button(page, 'Buyer requirements').click();
  await page
    .getByRole('combobox', { name: 'Request', exact: true })
    .selectOption({ label: 'Buyer B · v1.0 (example)' });
  await button(page, 'Apply request').click();
  await openReview(page);
  await expect(page.getByText('1 issue to fix')).toBeVisible();
  await button(page, 'Fix').click();
  const german = page.getByLabel('Product name · DE', { exact: true });
  await expect(german).toBeFocused();
  await german.fill('Kreiselpumpe');
  await openReview(page);
  await expect(page.getByText('Ready to download')).toBeVisible();
  const receipt = JSON.parse((await download(page, 'Save report')).toString());
  expect(receipt.report.ids[0]).toBe(other);
  expect(receipt.report.buyer.languages).toEqual(['en', 'de']);
});

test('starts with a blank nameplate and explicitly omits an empty optional File for a 3.0 target', async ({
  page,
}) => {
  await page.goto('/studio');
  await button(page, 'New product').click();
  await page.getByRole('dialog').getByRole('searchbox').fill('02006');
  await page.getByLabel('Product label').fill('New motor');
  await button(page, 'Create product').click();
  const manufacturer = page.getByLabel('Manufacturer name', { exact: true });
  await expect(manufacturer).toHaveValue('');
  await manufacturer.fill('Example Motors');
  await page.getByLabel('Postal code', { exact: true }).fill('07743');
  await page.getByLabel('City', { exact: true }).fill('Jena');
  await page.getByLabel('Country', { exact: true }).selectOption('DE');
  await openReview(page);
  await expect(page.getByText('Ready to download')).toBeVisible();
  await page.getByRole('combobox', { name: 'Target model' }).selectOption('3.0');
  await expect(page.getByText(/AAS 3.0 requires a media type here/)).toBeVisible();
  await expect(button(page, 'Download AASX')).toHaveCount(0);
  await button(page, 'Fix').click();
  await button(page, 'Omit empty logo').click();
  await openReview(page);
  await expect(page.getByText('Ready to download')).toBeVisible();
  const result = JSON.parse((await download(page, 'Save report')).toString());
  expect(result.report.target).toBe('3.0');
  expect(result.report.parts).toEqual([]);
  expect(result.report.reader.status).toBe('passed');
});

test('accounts for every CSV row and refuses duplicate catalogue IDs', async ({ page }) => {
  await page.goto('/studio');
  await page.getByRole('button', { name: /Import a catalogue/ }).click();
  const csv = [
    'unit,manufacturer_en,city_en,postal_code,country_code,shell_id',
    'Good,Test,Bonn,00943,DE,urn:unique',
    'Duplicate1,Test,Bonn,00945,DE,urn:same',
    'Duplicate2,Test,Bonn,00944,DE,urn:same',
    'Missing,Test,Bonn,,DE,urn:other',
  ].join('\n');
  await page
    .getByRole('dialog')
    .locator('input[type=file]')
    .setInputFiles({ name: 'units.csv', mimeType: 'text/csv', buffer: Buffer.from(csv) });
  await button(page, 'Preview rows').click();
  await expect(page.getByText('1 ready for checks · 3 need attention')).toBeVisible();
  await button(page, 'Create drafts (4)').click();
  await button(page, 'Check catalogue').click();
  await button(page, 'Run checks').click();
  await expect(page.getByText('1 ready · 3 exceptions')).toBeVisible();
  await expect(page.getByRole('dialog').getByText(/already in use/)).toHaveCount(2);
  await expect(page.getByRole('dialog').getByText('Enter postal code.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Exceptions (3)' })).toHaveAttribute(
    'aria-pressed',
    'true'
  );
  await expect(page.getByRole('dialog').getByText(/Row 2 · Good/)).toHaveCount(0);
  await button(page, 'Ready (1)').click();
  await expect(page.getByRole('dialog').getByText(/Row 2 · Good/)).toBeVisible();
  await button(page, 'All (4)').click();
  const zip = await download(page, 'Download ZIP');
  await expect(
    page
      .getByRole('dialog')
      .getByText(createHash('sha256').update(zip).digest('hex'), { exact: false })
  ).toBeVisible();
  await page.getByRole('dialog').getByRole('button', { name: 'Open product' }).first().click();
  await expect(page.getByLabel('Switch product').locator('option:checked')).toHaveText(
    'Duplicate1'
  );
});

async function trackDownloads(page: Page) {
  await page.evaluate(() => {
    document.addEventListener(
      'click',
      (event) => {
        if (event.target instanceof HTMLAnchorElement && event.target.hasAttribute('download')) {
          const { dataset } = document.documentElement;
          dataset.downloads = String(Number(dataset.downloads || 0) + 1);
        }
      },
      true
    );
  });
  return () => page.evaluate(() => Number(document.documentElement.dataset.downloads || 0));
}

for (const action of ['Download AASX', 'Buyer ZIP', 'Download ZIP', 'Save report']) {
  test(
    'withdraws ' + action + ' when another tab adds a duplicate after review',
    async ({ page, context }) => {
      await openSample(page);
      await button(page, 'Use 52062').click();
      await saved(page);
      const second = await context.newPage();
      await second.goto(page.url());
      await button(second, 'History').click();
      const backup = await download(second, 'Back up draft');
      await button(second, 'Close').click();
      if (action === 'Download ZIP') {
        await button(page, 'Supplier Studio home').click();
        await button(page, 'Check catalogue').click();
        await button(page, 'Run checks').click();
      } else await openReview(page);
      await expect(button(page, action)).toBeVisible();
      const attempts = await trackDownloads(page);
      await download(page, 'Save report');
      expect(await attempts()).toBe(1);
      await openFileFromProduct(second);
      await second.getByRole('dialog').locator('input[type=file]').setInputFiles({
        name: 'duplicate.studio.json',
        mimeType: 'application/json',
        buffer: backup,
      });
      await button(second, 'Restore as new draft').click();
      await expect(second.getByRole('dialog')).toHaveCount(0);
      await saved(second);
      await button(page, action).click();
      await expect(page.getByText(/catalogue changed in another tab/)).toBeVisible();
      await expect(button(page, action)).toHaveCount(0);
      expect(await attempts()).toBe(1);
      if (action !== 'Download ZIP') {
        await button(page, 'Try again').click();
        await expect(page.getByText(/catalogue changed in another tab/)).toBeVisible();
        await page.reload();
        await openReview(page);
        await expect(
          page
            .getByRole('dialog')
            .getByText(/already in use/)
            .first()
        ).toBeVisible();
      }
      await second.close();
    }
  );
}

test('protects a newer draft when a second tab edits an outdated revision', async ({
  page,
  context,
}) => {
  await openSample(page);
  await saved(page);
  const stale = await context.newPage();
  await stale.goto(page.url());
  await expect(stale.getByLabel('City', { exact: true })).toHaveValue('Aachen');
  await page.getByLabel('City', { exact: true }).fill('Bonn');
  await saved(page);
  await stale.getByLabel('City', { exact: true }).fill('Berlin');
  await expect(stale.getByText(/Another tab changed this product/)).toBeVisible();
  const copy = JSON.parse((await download(stale, 'Back up draft')).toString());
  expect(copy.studioDraft).toBe(1);
  expect(copy.citations.map((c: { key: string }) => c.key)).not.toContain('CityName.en');
  await stale.getByLabel('City', { exact: true }).fill('Potsdam');
  await stale.getByLabel('Switch product').selectOption({ label: 'Pump P-403' });
  await stale.getByLabel('City', { exact: true }).fill('Jena');
  await saved(stale);
  await page.reload();
  await expect(page.getByLabel('City', { exact: true })).toHaveValue('Bonn');
  await page.getByLabel('Switch product').selectOption({ label: 'Pump P-403' });
  await expect(page.getByLabel('City', { exact: true })).toHaveValue('Jena');
  await stale.close();
});

async function restoreBackup(page: Page, source: string, buffer: Buffer) {
  await page.goto(new URL('/studio', source).href);
  await button(page, 'Open file').click();
  const input = page.getByRole('dialog').locator('input[type=file]');
  await input.setInputFiles({ name: 'Pump.studio.json', mimeType: 'application/json', buffer });
  await button(page, 'Restore as new draft').click();
  await saved(page);
  return input;
}

test('moves an unfinished product to another workspace and checks the restored copy from scratch', async ({
  page,
  browser,
}) => {
  await openSample(page);
  await saved(page);
  await button(page, 'History').click();
  const copy = await download(page, 'Back up draft');
  const backup = JSON.parse(copy.toString());
  expect(backup).toMatchObject({ studioDraft: 1, label: 'Pump P-402', buyer: { name: 'Buyer A' } });
  expect(backup.files).toHaveLength(2);
  expect(backup.id).toBeUndefined();
  expect(backup.baseline).toBeUndefined();
  const fresh = await browser.newPage();
  try {
    const input = await restoreBackup(fresh, page.url(), copy);
    await expect(fresh.getByLabel('Postal code', { exact: true })).toHaveValue('');
    await openReview(fresh);
    await expect(fresh.getByText('1 issue to fix')).toBeVisible();
    await button(fresh, 'Fix').click();
    await button(fresh, 'Use 52062').click();
    await openReview(fresh);
    const report = JSON.parse((await download(fresh, 'Save report')).toString());
    expect(report.acceptedValues.map((c: { key: string }) => c.key)).toEqual(['PostalCode.en']);
    expect(report.restoredNotes.length).toBe(backup.citations.length);
    expect(report.report.ids[0]).toBe(backup.environment.assetAdministrationShells[0].id);
    expect(report.report.ready).toBe(true);
    expect(report.report.reader.attachments).toBe(2);
    expect(report.restoredFrom.sha256).toBe(createHash('sha256').update(copy).digest('hex'));
    await button(fresh, 'Close').click();
    await openFileFromProduct(fresh);
    await input.setInputFiles({
      name: 'Second.studio.json',
      mimeType: 'application/json',
      buffer: copy,
    });
    await expect(fresh.getByText(/Another local product uses these IDs/)).toBeVisible();
    await expect(button(fresh, 'Replace draft')).toHaveCount(0);
  } finally {
    await fresh.close();
  }
});

// An open IndexedDB write transaction delays only the next draft changes.
// Use an event to release it instead of relying on a slow machine or a timer.
async function holdDraftWrites(page: Page) {
  await page.evaluate(
    () =>
      new Promise<void>((ready, reject) => {
        const req = indexedDB.open('idta-supplier-studio');
        req.onerror = () => reject(req.error);
        req.onsuccess = () => {
          const db = req.result;
          const tx = db.transaction('drafts', 'readwrite');
          const store = tx.objectStore('drafts');
          let hold = true;
          window.addEventListener(
            'release-draft-writes',
            () => {
              hold = false;
            },
            { once: true }
          );
          const keepOpen = () => {
            if (hold) store.count().onsuccess = keepOpen;
          };
          tx.oncomplete = tx.onabort = () => db.close();
          keepOpen();
          ready();
        };
      })
  );
  return () =>
    page.evaluate(() => {
      window.dispatchEvent(new Event('release-draft-writes'));
    });
}

test('protects a matched draft when Back is used while an import is saving', async ({ page }) => {
  await page.goto('/studio');
  async function preview(postal: string) {
    await page
      .getByRole('dialog')
      .locator('input[type=file]')
      .setInputFiles({
        name: 'order.csv',
        mimeType: 'text/csv',
        buffer: Buffer.from(
          'unit,postal_code,shell_id,global_asset_id\nPump,' + postal + ',urn:shell,urn:asset'
        ),
      });
    await button(page, 'Preview rows').click();
  }
  await page.getByRole('button', { name: /Import a catalogue/ }).click();
  await preview('10115');
  await button(page, 'Create drafts (1)').click();
  await page.locator('.productOpen').click();
  const field = page.getByLabel('Postal code', { exact: true });
  await expect(field).toHaveValue('10115');
  const product = page.url();
  await button(page, 'Supplier Studio home').click();
  await button(page, 'Import data').click();
  await preview('10117');
  await page.getByRole('checkbox', { name: /Update existing draft · Pump/ }).check();
  const release = await holdDraftWrites(page);
  try {
    await button(page, 'Update 1').click();
    await expect(page.getByText('Saving drafts…')).toBeVisible();
    await page.goBack();
    await expect(page).toHaveURL(product);
    await expect(field).toHaveValue('10115');
    await page.keyboard.press('Escape');
    await expect(page.locator('dialog:modal')).toContainText('Saving drafts…');
    await field.evaluate((input) => input.focus());
    await expect(field).not.toBeFocused();
  } finally {
    await release();
  }
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(page).toHaveURL(product);
  await expect(field).toHaveValue('10117');
  await expect(button(page, 'Undo')).toBeDisabled();
  await field.fill('10119');
  await saved(page);
  await button(page, 'Undo').click();
  await expect(field).toHaveValue('10117');
  await button(page, 'Redo').click();
  await saved(page);
  await page.reload();
  await expect(field).toHaveValue('10119');
});

test('updates a matched unit only after review without clearing blank fields or changing its IDs', async ({
  page,
}) => {
  const headers =
    'unit,manufacturer_en,city_en,postal_code,country_code,shell_id,global_asset_id,submodel_id';
  async function load(row: string) {
    await page
      .getByRole('dialog')
      .locator('input[type=file]')
      .setInputFiles({
        name: 'order.csv',
        mimeType: 'text/csv',
        buffer: Buffer.from(headers + '\n' + row),
      });
    await button(page, 'Preview rows').click();
  }
  await page.goto('/studio');
  await page.getByRole('button', { name: /Import a catalogue/ }).click();
  await load('Unit 9,Example AG,Berlin,10115,DE,urn:shell,urn:asset,urn:sub');
  await button(page, 'Create drafts (1)').click();
  await button(page, 'Import data').click();
  await load(',,,10117,,urn:shell,urn:asset,');
  const update = page.getByRole('checkbox', { name: /Update existing draft · Unit 9/ });
  await expect(update).not.toBeChecked();
  const changes = page.getByRole('dialog').locator('summary');
  await changes.click();
  await expect(page.getByRole('dialog').getByText('10115', { exact: true })).toBeVisible();
  await expect(page.getByRole('dialog').getByText('10117', { exact: true })).toBeVisible();
  await update.check();
  await button(page, 'Update 1').click();
  await expect(page.locator('.productOpen')).toHaveCount(1);
  await page.locator('.productOpen').click();
  await saved(page);
  await page.reload();
  await expect(page.getByLabel('Postal code', { exact: true })).toHaveValue('10117');
  await expect(page.getByLabel('Manufacturer name', { exact: true })).toHaveValue('Example AG');
  await expect(page.getByLabel('City', { exact: true })).toHaveValue('Berlin');
  await openReview(page);
  const record = JSON.parse((await download(page, 'Save report')).toString());
  expect(record.report.ids).toEqual(['urn:shell', 'urn:asset', 'urn:sub']);
  expect(record.report.ready).toBe(true);
});

test('a recipient can inspect the buyer ZIP and explicitly apply its request', async ({
  page,
  browser,
}) => {
  await openSample(page);
  await button(page, 'Use 52062').click();
  await openReview(page);
  const local = JSON.parse((await download(page, 'Save report')).toString());
  const zip = await download(page, 'Buyer ZIP');
  await verifyRecipient(browser, page.url(), local, zip, 'apply');
});

test('reviews the documented pump buyer request and verifies the received product', async ({
  page,
  browser,
}) => {
  const request = await readFile(
    new URL('../../../../docs/features/pump-buyer.request.json', import.meta.url)
  );
  const requirements = JSON.parse(request.toString());
  await openSample(page);
  await button(page, 'Use 52062').click();
  await saved(page);
  await button(page, 'Buyer requirements').click();
  await page.getByRole('dialog').locator('input[type=file]').setInputFiles({
    name: 'pump-buyer.request.json',
    mimeType: 'application/json',
    buffer: request,
  });
  await expect(page.getByLabel('Buyer name', { exact: true })).toHaveValue(requirements.name);
  expect(JSON.parse((await download(page, 'Save request')).toString())).toEqual(requirements);
  await button(page, 'Apply request').click();

  await openReview(page);
  await expect(page.getByText('1 issue to fix')).toBeVisible();
  await expect(button(page, 'Buyer ZIP')).toHaveCount(0);
  await button(page, 'Fix').click();
  const german = page.getByLabel('Product name · DE', { exact: true });
  await expect(german).toBeFocused();
  await german.fill('Kreiselpumpe');
  await saved(page);
  await openReview(page);
  await expect(page.getByText('Ready to download')).toBeVisible();
  const receipt = JSON.parse((await download(page, 'Save report')).toString());
  expect(receipt.report.buyer).toEqual(requirements);
  expect(receipt.report.reader).toMatchObject({ status: 'passed', attachments: 2 });
  const zip = await download(page, 'Buyer ZIP');
  await saved(page);
  await openReview(page);
  const file = await download(page, 'Download AASX');
  expect(receipt.report.sha256).toBe(createHash('sha256').update(file).digest('hex'));
  await verifyRecipient(browser, page.url(), receipt, zip, 'skip');
  await verifyRecipient(browser, page.url(), receipt, zip, 'apply');
});

async function verifyRecipient(
  browser: Browser,
  origin: string,
  local: { report: { sha256: string; buyer: unknown } },
  zip: Buffer,
  choice: 'apply' | 'skip'
) {
  const recipient = await browser.newPage();
  try {
    await recipient.goto(new URL('/studio', origin).href);
    await recipient.getByRole('button', { name: /^Check a file/ }).click();
    await recipient
      .getByRole('dialog')
      .locator('input[type=file]')
      .setInputFiles({ name: 'delivery.zip', mimeType: 'application/zip', buffer: zip });
    await expect(recipient.getByText(/Buyer ZIP matched/)).toBeVisible();
    const apply = recipient.getByRole('checkbox', { name: /Apply the enclosed request/ });
    await expect(apply).not.toBeChecked();
    if (choice === 'apply') await apply.check();
    await button(recipient, 'Open as new draft').click();
    await saved(recipient);
    await openReview(recipient);
    const fresh = JSON.parse((await download(recipient, 'Save report')).toString());
    expect(fresh.source.archiveSha256).toBe(createHash('sha256').update(zip).digest('hex'));
    expect(fresh.report.sha256).toBe(local.report.sha256);
    if (choice === 'apply') {
      expect(fresh.report.buyer).toEqual(local.report.buyer);
    } else {
      expect(fresh.report.buyer).toBeNull();
      await expect(recipient.getByText('No buyer request applied', { exact: true })).toBeVisible();
    }
    expect(fresh.acceptedValues).toHaveLength(0);
  } finally {
    await recipient.close();
  }
}

test('keeps the original IEC 61360 reference until an explicit, reversible update', async ({
  page,
}) => {
  await openSample(page);
  await button(page, 'Use 52062').click();
  await openReview(page);
  await expect(page.getByText('Ready to download')).toBeVisible();
  const original = JSON.parse((await download(page, 'Save report')).toString());
  expect(original.report.legacyIec61360).toBe(1);
  await button(page, 'Review references').click();
  await page.getByText('Review affected definitions').click();
  await expect(page.locator('.referenceEntry')).toHaveCount(1);
  await expect(page.locator('.referenceEntry')).toContainText('CertificateSupplement');
  await button(page, 'Update references').click();
  await expect(button(page, 'Restore original references')).toBeVisible();
  await button(page, 'Close').click();
  await saved(page);
  await page.reload();
  await openReview(page);
  await expect(page.getByText('Ready to download')).toBeVisible();
  const current = JSON.parse((await download(page, 'Save report')).toString());
  expect(current.report.legacyIec61360).toBe(0);
  expect(current.report.sha256).not.toBe(original.report.sha256);
  expect(current.report.ids).toEqual(original.report.ids);
  expect(current.report.parts).toEqual(original.report.parts);
  expect(current.report.reader.modelMatches).toBe(true);
  await button(page, 'Close').click();
  await button(page, 'Technical details').click();
  await button(page, 'Definitions').click();
  await button(page, 'Restore original references').click();
  await button(page, 'Close').click();
  await saved(page);
  await openReview(page);
  const restored = JSON.parse((await download(page, 'Save report')).toString());
  expect(restored.report.sha256).toBe(original.report.sha256);
});

test('finishes a pending deletion before Back can expose the deleted draft for editing', async ({
  page,
}) => {
  await openSample(page);
  await saved(page);
  const product = page.url();
  await button(page, 'Supplier Studio home').click();
  const home = page.url();
  await button(page, 'Remove Pump P-402').click();
  const release = await holdDraftWrites(page);
  try {
    await button(page, 'Delete draft').click();
    await expect(button(page, 'Delete draft')).toBeDisabled();
    await page.goBack();
    await expect(page).toHaveURL(product);
    await page.keyboard.press('Escape');
    await expect(page.locator('dialog:modal')).toContainText('Delete local draft?');
    await expect(button(page, 'Delete draft')).toBeDisabled();
  } finally {
    await release();
  }
  await expect(page).toHaveURL(home);
  await expect(button(page, 'Remove Pump P-403')).toBeVisible();
  await expect(button(page, 'Remove Pump P-402')).toHaveCount(0);
  await page.reload();
  await expect(button(page, 'Remove Pump P-403')).toBeVisible();
  await expect(button(page, 'Remove Pump P-402')).toHaveCount(0);
});

test('shows a rejected deletion after Back lands on a different product', async ({
  page,
  context,
}) => {
  await openSample(page);
  await saved(page);
  const product = page.url();
  const other = await context.newPage();
  await other.goto(product);
  await other.getByLabel('Switch product').selectOption({ label: 'Pump P-403' });
  await other.getByLabel('City', { exact: true }).fill('Dresden');
  await saved(other);
  await button(page, 'Supplier Studio home').click();
  await button(page, 'Remove Pump P-403').click();
  const release = await holdDraftWrites(page);
  try {
    await button(page, 'Delete draft').click();
    await expect(button(page, 'Delete draft')).toBeDisabled();
    await page.goBack();
    await expect(page).toHaveURL(product);
    await expect(page.getByLabel('City', { exact: true })).toHaveValue('Aachen');
  } finally {
    await release();
  }
  await expect(page.getByRole('dialog')).toHaveCount(0);
  const warning = page.getByRole('alert').filter({ hasText: 'Could not delete “Pump P-403”' });
  await expect(warning).toBeVisible();
  await expect(page.getByLabel('Switch product').locator('option:checked')).toHaveText(
    'Pump P-402'
  );
  await saved(page);
  await button(page, 'Supplier Studio home').click();
  await expect(button(page, 'Remove Pump P-403')).toBeVisible();
  await expect(warning).toBeVisible();
  await page.getByRole('button', { name: /^Pump P-402 / }).click();
  await saved(page);
  await expect(warning).toBeVisible();
  await button(page, 'Dismiss deletion warning for Pump P-403').click();
  await expect(warning).toHaveCount(0);
  await expect(page.getByRole('heading', { level: 1, name: 'Digital Nameplate' })).toBeFocused();
  await page.getByLabel('Switch product').selectOption({ label: 'Pump P-403' });
  await expect(page.getByText('Not saved', { exact: true })).toBeVisible();
  await expect(page.getByText(/Another tab changed this product/)).toBeVisible();
  await other.reload();
  await expect(other.getByLabel('City', { exact: true })).toHaveValue('Dresden');
  await other.close();
});

test('a late buyer save cannot replace a newer import after Back and Forward', async ({ page }) => {
  await openSample(page);
  await saved(page);
  const product = page.url();
  await button(page, 'Supplier Studio home').click();
  const home = page.url();
  await button(page, 'Respond to a request').click();
  await button(page, 'Customize').click();
  await page.getByLabel('Buyer name', { exact: true }).fill('Acme');
  const release = await holdDraftWrites(page);
  try {
    await button(page, 'Choose product').click();
    await expect(button(page, 'Choose product')).toBeDisabled();
    await page.goBack();
    await expect(page).toHaveURL(product);
    await expect(page.getByRole('dialog')).toHaveCount(0);
    await page.goForward();
    await expect(page).toHaveURL(home);
    await button(page, 'Import data').click();
    await page
      .getByRole('dialog')
      .locator('input[type=file]')
      .setInputFiles({
        name: 'order.csv',
        mimeType: 'text/csv',
        buffer: Buffer.from('unit,city_en\nUnit 7,Bonn'),
      });
    await expect(button(page, 'Preview rows')).toBeVisible();
    await expect(page.getByRole('option', { name: /^Acme ·/ })).toHaveCount(0);
  } finally {
    await release();
  }
  await expect(
    page.getByRole('dialog', { name: 'Map your columns' }).getByRole('option', { name: /^Acme ·/ })
  ).toHaveCount(1);
  await button(page, 'Preview rows').click();
  await button(page, 'Create drafts (1)').click();
  await expect(button(page, 'Remove Unit 7')).toBeVisible();
  await page.reload();
  await expect(button(page, 'Remove Unit 7')).toBeVisible();
  await button(page, 'Respond to a request').click();
  await expect(page.getByRole('option', { name: /^Acme ·/ })).toHaveCount(1);
});

test('keeps a stale deletion visible and retains the other tab’s saved product', async ({
  page,
  context,
}) => {
  await openSample(page);
  await saved(page);
  const stale = await context.newPage();
  await stale.goto(new URL('/studio', page.url()).href);
  await button(stale, 'Remove Pump P-402').click();
  await page.getByLabel('City', { exact: true }).fill('Dresden');
  await saved(page);
  await button(stale, 'Delete draft').click();
  await expect(stale.getByText(/Another tab changed this product/)).toBeVisible();
  await expect(stale.getByText(/Could not delete “Pump P-402”/)).toBeVisible();
  await expect(button(stale, 'Remove Pump P-402')).toBeVisible();
  await page.reload();
  await expect(page.getByLabel('City', { exact: true })).toHaveValue('Dresden');
  await stale.close();
});

test('returns focus to the dialog trigger after a click or Escape', async ({ page }) => {
  await page.goto('/studio');
  const start = button(page, 'New product');
  await start.click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(start).toBeFocused();
  await button(page, 'Open example').click();
  const history = button(page, 'History');
  await history.click();
  await button(page, 'Close').click();
  await expect(history).toBeFocused();
  const reviewButton = reviewTrigger(page);
  await reviewButton.focus();
  await page.keyboard.press('Enter');
  await expect(page.getByRole('dialog')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(reviewButton).toBeFocused();
});

test('keeps the home action and save status accessible at tablet widths', async ({ page }) => {
  await page.setViewportSize({ width: 768, height: 900 });
  await openSample(page);
  const header = page.getByRole('banner');
  await expect(header.getByRole('status')).toMatchAriaSnapshot('- status: Saved on this device');
  await header.getByRole('button', { name: 'Products', exact: true }).click();
  await expect(button(page, 'Open file')).toBeVisible();
});

test('focuses Products after removing the draft that opened the dialog', async ({ page }) => {
  await openSample(page);
  await saved(page);
  await button(page, 'Supplier Studio home').click();
  const remove = button(page, 'Remove Pump P-402');
  await remove.click();
  await button(page, 'Delete draft').click();
  await expect(remove).toHaveCount(0);
  await expect(page.getByRole('heading', { level: 1, name: 'Products' })).toBeFocused();
});

test('focuses the added submodel when the last template removes the Add button', async ({
  page,
}) => {
  // Start with an imported shell containing one submodel for each extra
  // guide, so the final quick start still exercises removal of the opener.
  const loading = page.waitForResponse(
    (r) => r.url().endsWith('/api/studio/templates?guides=v6') && r.request().method() === 'GET'
  );
  await page.goto('/studio');
  const catalogue: import('../../../src/studio/types').Catalogue = await (await loading).json();
  const submodels = Object.values(catalogue)
    .filter((entry) => ('key' in entry && entry.number !== '02004') || entry.number === '02006')
    .map((entry, i) => ({
      modelType: 'Submodel',
      id: 'urn:example:sub:' + i,
      idShort: 'Product' + i,
      kind: 'Instance',
      semanticId: 'key' in entry ? entry.reference : entry.environment.submodels![0].semanticId,
      ...('key' in entry && entry.templateId
        ? { administration: { templateId: entry.templateId } }
        : {}),
    }));
  const environment = { submodels };
  await button(page, 'Open file').click();
  await page
    .getByRole('dialog')
    .locator('input[type=file]')
    .setInputFiles({
      name: 'assembled.json',
      mimeType: 'application/json',
      buffer: Buffer.from(JSON.stringify(environment)),
    });
  await button(page, 'Open as new draft').click();
  const add = button(page, 'Add submodel');
  for (const code of ['02003', '02004', '02034', '02066']) {
    await add.click();
    const dialog = page.getByRole('dialog');
    await dialog.getByRole('searchbox').fill(code);
    if (code === '02004')
      await dialog.locator('.choice').filter({ hasText: 'IDTA 02004 · v2.0.3' }).click();
    await dialog.getByRole('button', { name: 'Add submodel' }).click();
    await expect(dialog).toHaveCount(0);
    if (code !== '02066') await expect(add).toBeFocused();
  }
  await expect(add).toHaveCount(0);
  await expect(
    page.getByRole('heading', { level: 1, name: 'Process Variables for Manufacturing KPIs' })
  ).toBeFocused();
});

test('rejects crossed source types and asks which separator to use when the CSV is ambiguous', async ({
  page,
}) => {
  await page.goto('/studio');
  await page.getByRole('button', { name: /Import a catalogue/ }).click();
  const chooser = page.getByRole('dialog').locator('input[type=file]').first();
  await chooser.setInputFiles({
    name: 'sheet.pdf',
    mimeType: 'application/pdf',
    buffer: Buffer.from('%PDF-1.6'),
  });
  await expect(page.getByText('Choose a CSV or XLSX spreadsheet.')).toBeVisible();
  const csv = {
    name: 'sheet.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from('Product;Name, model\nA;Pump, centrifugal'),
  };
  await chooser.setInputFiles(csv);
  await expect(page.getByText('CSV separator', { exact: true })).toBeVisible();
  await button(page, 'Semicolon').click();
  await expect(page.getByRole('heading', { name: 'Map your columns' })).toBeVisible();
  await expect(
    page.getByRole('dialog').locator('option', { hasText: 'Name, model' }).first()
  ).toBeAttached();
  await button(page, 'Close').click();
  await button(page, 'Open example').click();
  await button(page, 'Use a datasheet').click();
  await chooser.setInputFiles(csv);
  await expect(page.getByText('Choose a text PDF.')).toBeVisible();
  await button(page, 'Close').click();
  await expect(button(page, 'Use a datasheet')).toBeFocused();
});

test('round-trips an 80-character buyer name through Customize and Save request', async ({
  page,
}) => {
  await openSample(page);
  await button(page, 'Buyer requirements').click();
  await button(page, 'Customize').click();
  const name = page.getByLabel('Buyer name', { exact: true });
  await name.fill('X'.repeat(80));
  await button(page, 'Apply request').click();
  await saved(page);
  await button(page, 'Buyer requirements').click();
  await button(page, 'Customize').click();
  const expected = 'X'.repeat(75) + ' copy';
  await expect(name).toHaveValue(expected);
  const copy = await download(page, 'Save request');
  expect(JSON.parse(copy.toString()).name).toBe(expected);
  await name.fill('Different buyer');
  await page.getByRole('dialog').locator('input[type=file]').setInputFiles({
    name: 'long.request.json',
    mimeType: 'application/json',
    buffer: copy,
  });
  await expect(name).toHaveValue(expected);
  await expect(button(page, 'Apply request')).toBeEnabled();
  await button(page, 'Apply request').click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
});

test('searches German field names from English and keeps Print report available on mobile', async ({
  page,
}) => {
  await openSample(page);
  await button(page, 'Use 52062').click();
  await section(page, 'All fields').click();
  await page.getByLabel('Search fields').fill('Postleitzahl');
  const postal = page.getByRole('textbox', { name: 'Postal code *' });
  await expect(postal).toBeVisible();
  await expect(postal).toHaveValue('52062');
  await page.setViewportSize({ width: 390, height: 844 });
  await reviewTrigger(page).click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await expect(button(page, 'Print report')).toBeVisible();
  await page.evaluate(() => {
    window.print = () => {
      document.documentElement.dataset.printed = 'yes';
    };
  });
  await button(page, 'Print report').click();
  await expect(page.locator('html')).toHaveAttribute('data-printed', 'yes');
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true
  );
});

test('explains HTTPS requirements before using a secure-context API', async ({ page }) => {
  await page.addInitScript(() =>
    Object.defineProperty(window, 'isSecureContext', { value: false })
  );
  await page.goto('/studio');
  await expect(page.getByText(/Open Supplier Studio over HTTPS or on localhost/)).toBeVisible();
  await expect(button(page, 'Open example')).toHaveCount(0);
});

test('saves one shared logo for 100 products and reloads a smaller review after deletion', async ({
  page,
}) => {
  await openSample(page);
  await saved(page);
  await button(page, 'Supplier Studio home').click();
  await button(page, 'Import data').click();
  const csv = [
    'unit,manufacturer_en,city_en,postal_code,country_code,logo',
    ...Array.from({ length: 100 }, (_, i) => 'Motor-' + (i + 1) + ',Test,Bonn,00943,DE,motor.svg'),
  ].join('\n');
  await page
    .getByRole('dialog')
    .locator('input[type=file]')
    .setInputFiles({
      name: 'motors.csv',
      mimeType: 'text/csv',
      buffer: Buffer.from(csv),
    });
  const image = Buffer.from(
    '<svg xmlns="http://www.w3.org/2000/svg"><rect width="8" height="8"/>' +
      ' '.repeat(300 * 1024) +
      '</svg>'
  );
  await page.locator('input[accept*=".png"]').setInputFiles({
    name: 'motor.svg',
    mimeType: 'image/svg+xml',
    buffer: image,
  });
  await expect(button(page, 'motor.svg')).toBeVisible();
  async function scrollByKeyboard(name: string) {
    const region = page.getByRole('region', { name, exact: true });
    await expect(region).toHaveAttribute('tabindex', '0');
    await region.focus();
    await expect(region).toBeFocused();
    await region.press('PageDown');
    await expect.poll(() => region.evaluate((el) => el.scrollTop)).toBeGreaterThan(0);
  }
  await scrollByKeyboard('Column mapping');
  await button(page, 'Preview rows').click();
  await scrollByKeyboard('Product preview');
  await button(page, 'Create drafts (100)').click();
  await expect(button(page, 'Remove Motor-100')).toBeVisible();
  // One persisted blob and 100 references, independent of browser quota or compression.
  const stored = await page.evaluate(async () => {
    const read = <T>(req: IDBRequest<T>) =>
      new Promise<T>((resolve, reject) => {
        req.onsuccess = () => resolve(req.result);
        req.onerror = () => reject(req.error);
      });
    const db = await read(indexedDB.open('idta-supplier-studio'));
    try {
      const tx = db.transaction(['drafts', 'attachments']);
      const [products, files] = await Promise.all([
        read(tx.objectStore('drafts').getAll()),
        read(tx.objectStore('attachments').getAll()),
      ]);
      const logos = products
        .flatMap((p) => p.files)
        .filter((f) => f.path === '/aasx/files/motor.svg');
      return {
        refs: logos.length,
        embedded: logos.filter((f) => !!f.data).length,
        blobs: files.filter((f) => f.sha256 === logos[0]?.sha256).length,
      };
    } finally {
      db.close();
    }
  });
  expect(stored).toEqual({ refs: 100, embedded: 0, blobs: 1 });
  await page.reload();
  await expect(button(page, 'Remove Pump P-402')).toBeVisible();
  await expect(page.getByRole('button', { name: /^Remove Motor-/ })).toHaveCount(100);
  await button(page, 'Check catalogue').click();
  await button(page, 'Run checks').click();
  await expect(page.getByText(/36 MiB review limit/)).toBeVisible();
  await button(page, 'Clear selection').click();
  await page.getByRole('checkbox', { name: /Motor-2\b/ }).check();
  await page.getByRole('checkbox', { name: /Motor-3\b/ }).check();
  await button(page, 'Run checks').click();
  await expect(page.getByText('2 ready · 0 exceptions')).toBeVisible();
  await button(page, 'Close').click();
  await button(page, 'Remove Motor-1').click();
  await button(page, 'Delete draft').click();
  await expect(button(page, 'Remove Motor-1')).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole('button', { name: /^Remove Motor-/ })).toHaveCount(99);
  await page.getByRole('button', { name: /^Motor-2\b/ }).click();
  await openReview(page);
  const report = JSON.parse((await download(page, 'Save report')).toString()).report;
  expect(report.ready).toBe(true);
  expect(report.parts).toContainEqual(
    expect.objectContaining({
      path: '/aasx/files/motor.svg',
      sha256: createHash('sha256').update(image).digest('hex'),
    })
  );
  expect(report.reader.attachmentsMatch).toBe(true);
});

test('a concurrent buyer profile conflict leaves the request and draft unchanged', async ({
  page,
  context,
}) => {
  await openSample(page);
  await saved(page);
  const second = await context.newPage();
  await second.goto(page.url());
  await second.getByLabel('Switch product').selectOption({ label: 'Pump P-403' });
  await button(second, 'Buyer requirements').click();
  const original = JSON.parse((await download(second, 'Save request')).toString());
  await button(second, 'Customize').click();
  await second.getByLabel('Buyer name', { exact: true }).fill('Delta');
  await second.getByLabel('Version', { exact: true }).fill('2');
  await second.getByLabel('Product name languages', { exact: true }).fill('de');
  await button(page, 'Buyer requirements').click();
  await button(page, 'Customize').click();
  await page.getByLabel('Buyer name', { exact: true }).fill('Delta');
  await page.getByLabel('Version', { exact: true }).fill('2');
  await page.getByLabel('Product name languages', { exact: true }).fill('en');
  await button(page, 'Apply request').click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await saved(page);
  await button(second, 'Apply request').click();
  await expect(
    second.getByRole('dialog').getByText(/Could not save this buyer request/)
  ).toBeVisible();
  await button(second, 'Close').click();
  await button(second, 'Buyer requirements').click();
  await expect(second.getByRole('option', { name: /Delta/ })).toHaveCount(0);
  expect(JSON.parse((await download(second, 'Save request')).toString())).toEqual(original);
  await second.reload();
  await button(second, 'Buyer requirements').click();
  expect(JSON.parse((await download(second, 'Save request')).toString())).toEqual(original);
  await second
    .getByRole('combobox', { name: 'Request', exact: true })
    .selectOption({ label: 'Delta · v2' });
  const selected = JSON.parse((await download(second, 'Save request')).toString());
  expect(selected.languages).toEqual(['en']);
  await second.close();
});

for (const version of [1, 2]) {
  test(
    'upgrades version ' + version + ' inline files on edit and removes unreferenced bytes',
    async ({ page, browser }) => {
      await openSample(page);
      await saved(page);
      await button(page, 'History').click();
      const backup = JSON.parse((await download(page, 'Back up draft')).toString());
      const next = await browser.newPage();
      try {
        // Load a small static asset on this origin before the app opens its database.
        await next.goto(new URL('/studio-assets/mark.svg', page.url()).href);
        await next.evaluate(
          async ({ backup, version }) => {
            await new Promise<void>((resolve, reject) => {
              const req = indexedDB.open('idta-supplier-studio', version);
              req.onerror = () => reject(req.error);
              req.onupgradeneeded = () => {
                const store = req.result.createObjectStore('drafts', { keyPath: 'id' });
                if (version === 2) store.createIndex('revision', ['id', 'rev']);
                req.result.createObjectStore('preferences');
                store.add({ ...backup, id: 'legacy-pump', rev: 4, updated: Date.now() });
              };
              req.onsuccess = () => {
                req.result.close();
                resolve();
              };
            });
          },
          { backup, version }
        );
        await next.goto(new URL('/studio', page.url()).href);
        await next.getByRole('button', { name: /^Pump P-402/ }).click();
        await button(next, 'Use 52062').click();
        await saved(next);
        const stored = await next.evaluate(async () => {
          const read = <T>(request: IDBRequest<T>) =>
            new Promise<T>((resolve, reject) => {
              request.onsuccess = () => resolve(request.result);
              request.onerror = () => reject(request.error);
            });
          const db = await read(indexedDB.open('idta-supplier-studio'));
          try {
            const tx = db.transaction(['drafts', 'attachments']);
            const [draft, files] = await Promise.all([
              read(tx.objectStore('drafts').get('legacy-pump')),
              read(tx.objectStore('attachments').getAll()),
            ]);
            return {
              refs: draft.files.map((file: { sha256: string }) => file.sha256).sort(),
              inline: draft.files.some((file: object) => 'data' in file),
              blobs: files.map((file) => file.sha256).sort(),
            };
          } finally {
            db.close();
          }
        });
        const hashes = backup.files.map((part: { sha256: string }) => part.sha256).sort();
        expect(stored).toEqual({ refs: hashes, inline: false, blobs: hashes });
        await next.reload();
        await openReview(next);
        const report = JSON.parse((await download(next, 'Save report')).toString()).report;
        expect(report.ready).toBe(true);
        expect(report.reader.attachmentsMatch).toBe(true);
        expect(report.parts.map((part: { sha256: string }) => part.sha256).sort()).toEqual(
          backup.files.map((part: { sha256: string }) => part.sha256).sort()
        );
        await button(next, 'Close').click();
        await button(next, 'Supplier Studio home').click();
        await button(next, 'Remove Pump P-402').click();
        await button(next, 'Delete draft').click();
        await expect(button(next, 'Remove Pump P-402')).toHaveCount(0);
        const blobs = await next.evaluate(
          () =>
            new Promise<number>((resolve, reject) => {
              const req = indexedDB.open('idta-supplier-studio');
              req.onerror = () => reject(req.error);
              req.onsuccess = () => {
                const count = req.result
                  .transaction('attachments')
                  .objectStore('attachments')
                  .count();
                count.onsuccess = () => {
                  req.result.close();
                  resolve(count.result);
                };
                count.onerror = () => reject(count.error);
              };
            })
        );
        expect(blobs).toBe(0);
      } finally {
        await next.close();
      }
    }
  );
}

test('keeps a conflicting mapping in preview and commits the renamed import with its drafts', async ({
  page,
  context,
}) => {
  const other = await context.newPage();
  async function prepare(tab: Page, heading: string, unit: string) {
    await tab.goto('/studio');
    await tab.getByRole('button', { name: /Import a catalogue/ }).click();
    const modal = tab.getByRole('dialog');
    await modal.locator('input[type=file]').setInputFiles({
      name: 'order.csv',
      mimeType: 'text/csv',
      buffer: Buffer.from('unit,' + heading + '\n' + unit + ',Bonn'),
    });
    await modal.getByLabel('Save this mapping for repeat orders').check();
    await modal.getByLabel('Mapping name').fill('Pumps');
    await button(tab, 'Preview rows').click();
    await expect(button(tab, 'Create drafts (1)')).toBeVisible();
  }
  await prepare(page, 'city_en', 'P-401');
  await prepare(other, 'manufacturer_en', 'P-402');
  await button(page, 'Create drafts (1)').click();
  await expect(button(page, 'Remove P-401')).toBeVisible();
  await button(other, 'Create drafts (1)').click();
  await expect(
    other.getByRole('dialog').getByText(/different mapping with this name/)
  ).toBeVisible();
  await expect(button(other, 'Remove P-402')).toHaveCount(0);
  await button(other, 'Edit mapping').click();
  await expect(
    other.getByLabel('Saved mapping').getByRole('option', { name: 'Pumps' })
  ).toHaveCount(0);
  await expect(other.getByLabel('Mapping name')).toHaveValue('Pumps');
  await other.getByLabel('Mapping name').fill('Other pumps');
  await button(other, 'Preview rows').click();
  await button(other, 'Create drafts (1)').click();
  await expect(button(other, 'Remove P-402')).toBeVisible();
  await other.getByRole('button', { name: /^P-402/ }).click();
  await other.getByLabel('City', { exact: true }).fill('Dresden');
  await saved(other);
  await other.reload();
  await expect(other.getByLabel('City', { exact: true })).toHaveValue('Dresden');
  await button(other, 'Supplier Studio home').click();
  await expect(other.locator('.productOpen')).toHaveCount(2);
  await expect(button(other, 'Remove P-401')).toBeVisible();
  await button(other, 'Import data').click();
  await other
    .getByRole('dialog')
    .locator('input[type=file]')
    .setInputFiles({
      name: 'order.csv',
      mimeType: 'text/csv',
      buffer: Buffer.from('unit,city_en\nP-403,Bonn'),
    });
  const mappings = other.getByLabel('Saved mapping');
  await expect(mappings.locator('option:checked')).toHaveText('Pumps');
  await expect(mappings.locator('option')).toHaveCount(3);
  await expect(mappings.getByRole('option', { name: 'Other pumps' })).toHaveJSProperty(
    'disabled',
    true
  );
  await other.close();
});

test('allows an explicit separator after auto-detection and reloads a large mapping', async ({
  page,
}) => {
  await page.goto('/studio');
  await page.getByRole('button', { name: /Import a catalogue/ }).click();
  const dialog = page.getByRole('dialog');
  const sheet = dialog.locator('input[accept*=".csv"]');
  await sheet.setInputFiles({
    name: 'one.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from('unit,remarks\nPump,blue'),
  });
  await expect(dialog.getByText('1 product · 2 columns')).toBeVisible();
  await button(page, 'Semicolon').click();
  await expect(dialog.getByText('1 product · 1 column')).toBeVisible();
  await expect(dialog.locator('#mapping-unit option', { hasText: 'unit,remarks' })).toHaveCount(1);
  await button(page, 'Change sheet').click();
  const headings = [
    'unit',
    ...Array.from({ length: 17 }, (_, i) => 'X'.repeat(3998) + String(i).padStart(2, '0')),
  ];
  await sheet.setInputFiles({
    name: 'large.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from(headings.join(',') + '\nPump'),
  });
  await dialog.getByLabel('Save this mapping for repeat orders').check();
  const name = dialog.getByLabel('Mapping name');
  await name.fill('Wide sheet');
  const copy = await download(page, 'Save JSON');
  expect(copy.length).toBeGreaterThan(64000);
  await name.fill('Changed');
  await dialog.locator('#mapping-unit').selectOption('');
  const picker = dialog.locator('input[accept=".json"]');
  // Delay only this file's read so an in-flight mapping cannot be edited or replaced.
  await picker.evaluate((input: HTMLInputElement) => {
    input.addEventListener(
      'change',
      () => {
        const file = input.files![0];
        const read = file.text.bind(file);
        const resume = new Promise<void>((resolve) =>
          input.addEventListener('resume-mapping', () => resolve(), { once: true })
        );
        file.text = async () => {
          await resume;
          return read();
        };
      },
      { once: true }
    );
  });
  await picker.setInputFiles({ name: 'mapping.json', mimeType: 'application/json', buffer: copy });
  try {
    await expect(name).toBeDisabled();
    await expect(dialog.getByLabel('Save this mapping for repeat orders')).toBeDisabled();
    await expect(dialog.locator('#mapping-unit')).toBeDisabled();
    await expect(button(page, 'Change sheet')).toBeDisabled();
    await expect(button(page, 'Preview rows')).toBeDisabled();
    await expect(button(page, 'Load mapping')).toBeDisabled();
    await expect(picker).toBeDisabled();
  } finally {
    await picker.dispatchEvent('resume-mapping');
  }
  await expect(name).toBeEnabled();
  await expect(name).toHaveValue('Wide sheet');
  await expect(dialog.locator('#mapping-unit')).toHaveValue('0');
  await button(page, 'Preview rows').click();
  await expect(button(page, 'Create drafts (1)')).toBeEnabled();
});

test('keeps unsaved changes available as a backup when browser storage is unavailable', async ({
  page,
}) => {
  await page.addInitScript(() => {
    Object.defineProperty(window, 'indexedDB', {
      get() {
        throw new Error('Storage disabled');
      },
    });
  });
  await openSample(page);
  await expect(page.getByText(/Browser storage is unavailable/)).toBeVisible();
  await button(page, 'Use 52062').click();
  await expect(page.getByText('Not saved', { exact: true })).toBeVisible();
  await expect(page.getByText('Saved on this device', { exact: true })).toHaveCount(0);
  const copy = JSON.parse((await download(page, 'Back up draft')).toString());
  expect(copy.studioDraft).toBe(1);
  expect(copy.citations).toContainEqual(
    expect.objectContaining({ key: 'PostalCode.en', value: '52062' })
  );
});

test('keeps the previous revision after an aborted write and restores the unsaved backup', async ({
  page,
  context,
  browser,
}) => {
  await openSample(page);
  await saved(page);
  const oldPostcode = await page.getByLabel('Postal code', { exact: true }).inputValue();
  // Abort after the draft put succeeds, before the transaction can commit.
  await page.evaluate(() => {
    const put = IDBObjectStore.prototype.put;
    IDBObjectStore.prototype.put = function (...args) {
      const request = put.apply(this, args);
      if (this.name === 'drafts') {
        IDBObjectStore.prototype.put = put;
        request.addEventListener('success', () => this.transaction.abort(), { once: true });
      }
      return request;
    };
  });
  await button(page, 'Use 52062').click();
  await expect(page.getByText('Not saved', { exact: true })).toBeVisible();
  await expect(page.getByText(/Could not save on this device/)).toBeVisible();
  const copy = await download(page, 'Back up draft');
  const previous = await context.newPage();
  const fresh = await browser.newPage();
  try {
    await previous.goto(page.url());
    await expect(previous.getByLabel('Postal code', { exact: true })).toHaveValue(oldPostcode);
    await restoreBackup(fresh, page.url(), copy);
    await fresh.reload();
    await expect(fresh.getByLabel('Postal code', { exact: true })).toHaveValue('52062');
    await button(fresh, 'History').click();
    const restored = JSON.parse((await download(fresh, 'Back up draft')).toString());
    expect(restored.citations).toContainEqual(
      expect.objectContaining({ key: 'PostalCode.en', value: '52062', restored: true })
    );
    expect(restored.files).toHaveLength(2);
    expect(restored.files).toEqual(JSON.parse(copy.toString()).files);
  } finally {
    await previous.close();
    await fresh.close();
  }
});

test('shows how to recover from an upgrade blocked by another tab', async ({ page, context }) => {
  const previous = await context.newPage();
  await previous.goto('/studio-assets/mark.svg');
  await previous.evaluate(
    () =>
      new Promise<void>((resolve, reject) => {
        const req = indexedDB.open('idta-supplier-studio', 1);
        req.onupgradeneeded = () => {
          req.result.createObjectStore('drafts', { keyPath: 'id' });
          req.result.createObjectStore('preferences');
        };
        req.onerror = () => reject(req.error);
        req.onsuccess = () => {
          Object.assign(window, { previousStudio: req.result });
          resolve();
        };
      })
  );
  await page.goto('/studio');
  await expect(page.getByText(/Close other Supplier Studio tabs and reload/)).toBeVisible();
  await previous.close();
  await page.reload();
  await button(page, 'Open example').click();
  await saved(page);
  await page.reload();
  await expect(page.getByRole('heading', { name: 'Digital Nameplate' })).toBeVisible();
});

test('directs file requirements to the picker and keeps pending replacements separate from link edits', async ({
  page,
}) => {
  await openSample(page);
  await button(page, 'Use 52062').click();
  await button(page, 'Buyer requirements').click();
  await button(page, 'Customize').click();
  await page.getByLabel('Buyer name', { exact: true }).fill('Logo required');
  await page.getByRole('checkbox', { name: 'Company logo', exact: true }).check();
  await page.getByRole('checkbox', { name: 'Marking with file', exact: true }).check();
  await button(page, 'Apply request').click();
  await section(page, 'Files').click();
  await button(page, 'Remove Company logo').click();
  const logo = page.locator('[data-key="CompanyLogo"]');
  await section(page, 'Manufacturer').click();
  await page.locator('.checkLine.problem').filter({ hasText: 'Logo required' }).click();
  await expect(logo.getByRole('button', { name: 'Choose file' })).toBeFocused();
  await button(page, 'Undo').click();
  await button(page, 'Remove Marking file').click();
  await section(page, 'Manufacturer').click();
  await page.locator('.checkLine.problem').filter({ hasText: 'Logo required' }).click();
  await expect(
    page.locator('[data-key="MarkingFile"]').getByRole('button', { name: 'Choose file' })
  ).toBeFocused();
  await button(page, 'Undo').click();
  await logo.getByRole('button', { name: 'Use an external link' }).click();
  await logo.getByLabel('URL').fill('https://example.invalid/logo.png');
  let finish!: () => void;
  const pause = new Promise<void>((resolve) => {
    finish = resolve;
  });
  await page.route('**/studio/open?purpose=attachment', async (route) => {
    await pause;
    await route.continue();
  });
  const input = logo.locator('input[type=file]');
  await input.setInputFiles({
    name: 'logo.svg',
    mimeType: 'image/svg+xml',
    buffer: Buffer.from(
      '<svg xmlns="http://www.w3.org/2000/svg"><rect height="2" width="2"/></svg>'
    ),
  });
  try {
    await expect(button(page, 'Remove Company logo')).toBeDisabled();
    await expect(button(page, 'Apply link')).toBeDisabled();
  } finally {
    finish();
  }
  await expect(logo.getByText('logo.svg', { exact: true })).toBeVisible();
  await expect(button(page, 'Apply link')).toHaveCount(0);
  await input.setInputFiles({
    name: 'logo.png',
    mimeType: 'image/png',
    buffer: Buffer.from('Unreadable'),
  });
  await expect(logo.getByRole('alert')).toContainText('image could not be verified');
  await expect(logo.getByText('logo.svg', { exact: true })).toBeVisible();
});

test('discards an unfinished URL when the first of two markings is removed', async ({ page }) => {
  await openSample(page);
  await section(page, 'All fields').click();
  await page.getByLabel('Search fields').fill('Marking');
  await button(page, 'Add item').click();
  await button(page, 'Use an external link').first().click();
  await page
    .getByRole('textbox', { name: 'URL', exact: true })
    .fill('https://example.invalid/first.svg');
  const marking = page.getByText('test-marking.svg', { exact: true });
  await expect(marking).toBeVisible();
  await expect(button(page, 'Remove Marking')).toHaveCount(2);
  await button(page, 'Remove Marking').first().click();
  await expect(marking).toHaveCount(0);
  // The final marking cannot be removed, so count its field rather than delete controls.
  await expect(
    page.getByRole('textbox', { name: 'Marking description *', exact: true })
  ).toHaveCount(1);
  await expect(button(page, 'Apply link')).toHaveCount(0);
  await button(page, 'Use an external link').click();
  await expect(page.getByRole('textbox', { name: 'URL', exact: true })).toHaveValue('');
});

test('finds either bound of a range in an imported model', async ({ page }) => {
  await page.goto('/studio');
  await button(page, 'Open file').click();
  const environment = {
    submodels: [
      {
        modelType: 'Submodel',
        id: 'urn:example:submodel:limits',
        idShort: 'Limits',
        kind: 'Instance',
        submodelElements: [
          {
            modelType: 'Range',
            idShort: 'SpeedRange',
            valueType: 'xs:integer',
            min: '12345',
            max: '56789',
          },
        ],
      },
    ],
  };
  await page
    .getByRole('dialog')
    .locator('input[type=file]')
    .setInputFiles({
      name: 'range.json',
      mimeType: 'application/json',
      buffer: Buffer.from(JSON.stringify(environment)),
    });
  await button(page, 'Open as new draft').click();
  await section(page, 'All fields').click();
  for (const [label, bound] of [
    ['min', '12345'],
    ['max', '56789'],
  ]) {
    await page.getByLabel('Search fields').fill(bound);
    const input = page.getByRole('textbox', { name: 'Speed Range · ' + label });
    await expect(input).toBeVisible();
    await expect(input).toHaveValue(bound);
  }
  await page.getByLabel('Search fields').fill('12349');
  await expect(page.getByText('No matching fields in this submodel.')).toBeVisible();
});

test('opens the second marking file picker from the template review without changing the first', async ({
  page,
}) => {
  await openSample(page);
  await button(page, 'Use 52062').click();
  await section(page, 'All fields').click();
  await page.getByLabel('Search fields').fill('Marking');
  await button(page, 'Add item').click();
  await expect(button(page, 'Remove Marking')).toHaveCount(2);
  await section(page, 'Manufacturer').click();
  async function reviewMarkings() {
    const { environment, files, report } = await checkPackage(page);
    const rows = members(elements(environment).find((field) => field.idShort === 'Markings'));
    const markings = rows.map((row) => {
      const file = members(row).find((field) => field.idShort === 'MarkingFile');
      return { row, part: files.find((part) => part.path === file?.value) };
    });
    return { markings, report };
  }
  const before = await reviewMarkings();
  expect(before.markings[0].part).toBeDefined();
  const issue = page.locator('.problemRow').filter({
    hasText: 'submodels[0].Markings[1].MarkingFile',
  });
  await expect(issue).toContainText('Enter marking file.');
  await issue.getByRole('button', { name: 'Fix' }).click();
  const pickers = page
    .locator('[data-key="MarkingFile"]')
    .getByRole('button', { name: /Choose file|Replace/ });
  await expect(pickers).toHaveCount(2);
  await expect(pickers.nth(1)).toBeFocused();
  await expect(pickers.first()).toHaveAccessibleName(/Replace/);
  await expect(pickers.nth(1)).toHaveAccessibleName(/Choose file/);

  const [chooser] = await Promise.all([page.waitForEvent('filechooser'), pickers.nth(1).click()]);
  const buffer = Buffer.from(
    '<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"><circle cx="16" cy="16" r="13"/></svg>'
  );
  await chooser.setFiles({ name: 'second-check.svg', mimeType: 'image/svg+xml', buffer });
  await expect(page.getByText('second-check.svg', { exact: true })).toBeVisible();
  await page
    .getByRole('textbox', { name: 'Marking description *', exact: true })
    .nth(1)
    .fill('Second test');
  await saved(page);
  const after = await reviewMarkings();
  expect(after.report.ready).toBe(true);
  expect(after.markings).toHaveLength(2);
  expect(after.markings[0]).toEqual(before.markings[0]);
  expect(after.markings[1].part?.data).toEqual(buffer.toString('base64'));
});

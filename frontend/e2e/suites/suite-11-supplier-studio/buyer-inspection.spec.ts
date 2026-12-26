import { createHash } from 'node:crypto';
import { expect, test, type Browser, type Page } from '@playwright/test';
import type { BuyerRequest } from '../../../src/studio/types';
import {
  button,
  dialog,
  download,
  loadRequest,
  pumpRequest,
  review,
  saved,
} from './studio-helpers';

const digest = (bytes: Buffer) => createHash('sha256').update(bytes).digest('hex');
const original = (page: Page) => dialog(page).locator('input[type=file]').first();
const delivery = (page: Page) => dialog(page).locator('input[type=file]').last();
const upload = (name: string, buffer: Buffer) => ({
  name,
  buffer,
  mimeType: 'application/octet-stream',
});
const order = (request: BuyerRequest) =>
  upload('pumps.json', Buffer.from(JSON.stringify(request, null, 2)));

async function fulfil(browser: Browser, url: string, request: BuyerRequest) {
  const page = await browser.newPage();
  try {
    await page.goto(new URL('/studio', url).href);
    await button(page, 'Open example').click();
    await button(page, 'Use 52062').click();
    await saved(page);
    await button(page, 'Buyer requirements').click();
    await loadRequest(page, request);
    await button(page, 'Apply request').click();
    await saved(page);
    await review(page);
    await dialog(page)
      .getByRole('listitem')
      .filter({ hasText: 'TypeNameOfProduct' })
      .getByRole('button', { name: 'Go to field' })
      .click();
    await page.getByLabel('Product name · DE', { exact: true }).fill('Kreiselpumpe');
    await saved(page);
    const { report } = await review(page);
    expect(report.ready).toBe(true);
    expect(report.data).toBeTruthy();
    const product = Buffer.from(report.data!, 'base64');
    const zip = await download(page, 'Buyer ZIP');
    return { product, zip };
  } finally {
    await page.close();
  }
}

async function visibleVerdict(page: Page, name: string) {
  const heading = dialog(page).getByRole('heading', { name, exact: true });
  await expect(heading).toBeFocused();
  await expect(heading).toBeInViewport({ ratio: 1 });
  expect(
    await heading.evaluate((el) => {
      const { left, top, width, height } = el.getBoundingClientRect();
      return el.contains(document.elementFromPoint(left + width / 2, top + height / 2));
    })
  ).toBe(true);
  expect(await dialog(page).evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(
    1
  );
}

test('cancelling the delivery picker keeps the original request in the open inspection', async ({
  page,
}) => {
  await page.goto('/studio');
  const inspect = button(page, 'Inspect delivery');
  await inspect.focus();
  await page.keyboard.press('Enter');
  await original(page).setInputFiles(order(await pumpRequest()));
  await expect(dialog(page)).toContainText('pumps.json');

  // Browsers bubble a non-cancelable event from a dismissed native picker.
  await delivery(page).dispatchEvent('cancel', { bubbles: true, cancelable: false });
  await expect(dialog(page)).toBeVisible();
  await expect(dialog(page)).toContainText('pumps.json');
  await expect(button(page, 'Inspect files')).toBeDisabled();
  await page.keyboard.press('Escape');
  await expect(dialog(page)).toHaveCount(0);
  await expect(inspect).toBeFocused();
});

test('buyer checks a received ZIP against the original, catches changed terms and rechecks the bare product', async ({
  page,
  browser,
}) => {
  await page.goto('/studio');
  const request = await pumpRequest();
  const { product, zip } = await fulfil(browser, page.url(), request);
  const own = order(request);
  await button(page, 'Inspect delivery').click();
  await delivery(page).setInputFiles(upload('delivery.ZIP', zip));
  await expect(button(page, 'Inspect files')).toBeDisabled();
  await original(page).setInputFiles(own);
  await button(page, 'Inspect files').click();
  await visibleVerdict(page, 'Passed with advice');
  await expect(dialog(page)).toContainText('The enclosed request matches your original.');
  const result = JSON.parse((await download(page, 'Save inspection')).toString());
  expect(result).toMatchObject({
    passed: true,
    requestMatch: 'matched',
    buyer: request,
    originalSource: 'file',
    original: { sha256: digest(own.buffer) },
    input: { kind: 'zip', sha256: digest(zip) },
    sha256: digest(product),
    reader: { status: 'passed' },
  });
  expect(result).not.toHaveProperty('data');
  expect(result.parts.every((part: object) => !('data' in part))).toBe(true);
  request.guides[0].rules[0].note = 'Use the text from our signed contract.';
  await original(page).setInputFiles(order(request));
  await expect(button(page, 'Save inspection')).toHaveCount(0);
  await button(page, 'Inspect files').click();
  await visibleVerdict(page, 'Delivery blocked');
  await expect(dialog(page).locator('.termChanges')).toContainText('our signed contract');
  await expect(dialog(page).locator('.termChanges')).toContainText(
    'German name used on the data sheet'
  );
  await delivery(page).setInputFiles(upload('pump.aasx', product));
  await expect(dialog(page).locator('.inspectionResult')).toHaveCount(0);
  await button(page, 'Inspect files').click();
  await visibleVerdict(page, 'Passed with advice');
  await expect(dialog(page)).toContainText('Product checked against your original');
  await button(page, 'Remove pump.aasx').click();
  await expect(button(page, 'Inspect files')).toBeDisabled();
  await button(page, 'Close').click();
  await page.reload();
  await button(page, 'Inspect delivery').click();
  await expect(dialog(page).getByRole('combobox')).toHaveCount(0);
  await expect(dialog(page).locator('.inspectionResult')).toHaveCount(0);
});

test('inspects from a saved revision on a narrow German screen, with recoverable upload errors', async ({
  page,
  browser,
}) => {
  await page.goto('/studio');
  const request = await pumpRequest();
  const { zip } = await fulfil(browser, page.url(), request);
  await button(page, 'Design requirements').click();
  await original(page).setInputFiles(order(request));
  await expect(page.getByLabel('Request name', { exact: true })).toHaveValue(request.name);
  await dialog(page)
    .getByRole('navigation')
    .getByRole('button', { name: /Review and share/ })
    .click();
  await button(page, 'Save locally').click();
  await expect(button(page, 'Saved locally')).toBeDisabled();
  await button(page, 'Close').click();
  await page.reload();
  await page.setViewportSize({ width: 320, height: 780 });
  await button(page, 'Switch to German').click();
  await button(page, 'Lieferung prüfen').click();
  await dialog(page).getByRole('combobox').selectOption({ index: 1 });
  await delivery(page).setInputFiles(upload('leer.zip', Buffer.alloc(0)));
  await button(page, 'Dateien prüfen').click();
  await expect(dialog(page).getByRole('alert')).toContainText('22 MiB');
  await delivery(page).setInputFiles(upload('pumpe.zip', zip));
  await button(page, 'Dateien prüfen').click();
  await visibleVerdict(page, 'Bestanden mit Hinweisen');
  const result = JSON.parse((await download(page, 'Prüfbericht speichern')).toString());
  expect(result).toMatchObject({
    passed: true,
    buyer: request,
    originalSource: 'saved',
    input: { sha256: digest(zip) },
  });
  await dialog(page).getByRole('combobox').selectOption({ index: 0 });
  await expect(button(page, 'Dateien prüfen')).toBeDisabled();
  await expect(button(page, 'Prüfbericht speichern')).toHaveCount(0);
});

test('cancelling a slow inspection cannot restore a verdict for replaced files', async ({
  page,
  browser,
}) => {
  await page.goto('/studio');
  const request = await pumpRequest();
  const { zip } = await fulfil(browser, page.url(), request);
  await button(page, 'Inspect delivery').click();
  await original(page).setInputFiles(order(request));
  await delivery(page).setInputFiles(upload('pump.zip', zip));
  await page.evaluate(() => {
    const send = window.fetch.bind(window);
    window.fetch = async (url, options) => {
      if (!String(url).endsWith('/inspect')) return send(url, options);
      const response = await send(url, { ...options, signal: undefined });
      await response.clone().json();
      await new Promise<void>((resolve) => {
        window.addEventListener('release-inspection', () => resolve(), { once: true });
        document.documentElement.dataset.inspection = 'waiting';
      });
      window.fetch = send;
      document.documentElement.dataset.inspection = 'released';
      return response;
    };
  });
  await button(page, 'Inspect files').click();
  await expect(page.locator('html')).toHaveAttribute('data-inspection', 'waiting');
  await button(page, 'Cancel').click();
  await expect(button(page, 'Inspect files')).toBeFocused();
  await delivery(page).setInputFiles(upload('bad.zip', Buffer.from('bad archive')));
  await page.evaluate(() => window.dispatchEvent(new Event('release-inspection')));
  await expect(page.locator('html')).toHaveAttribute('data-inspection', 'released');
  await button(page, 'Inspect files').click();
  await expect(dialog(page).getByRole('alert')).toBeVisible();
  await expect(button(page, 'Save inspection')).toHaveCount(0);
  await delivery(page).setInputFiles(upload('pump.zip', zip));
  await button(page, 'Inspect files').click();
  await visibleVerdict(page, 'Passed with advice');
});

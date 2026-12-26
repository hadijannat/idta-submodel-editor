// SPDX-License-Identifier: MPL-2.0
/** Edit each controlled order in an empty author profile. Inspect it as a different user. */
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { buffer } from 'node:stream/consumers';
import { expect } from '@playwright/test';
import { browser, cfg, enterAs, labPage } from './studio-web-lab.mjs';

const witness = [];
const errors = [];
const fresh = () => labPage((name) => errors.push(name), false, witness);
const hash = (data) => createHash('sha256').update(data).digest('hex');
const button = (page, name) => page.getByRole('button', { name, exact: true });
const dialog = (page) => page.getByRole('dialog');
const upload = (name, data) => ({ name, buffer: data, mimeType: 'application/octet-stream' });
const stage = (c, action) => process.stderr.write('Checking ' + c.name + ' ' + action + '\n');

async function download(page, name) {
  const [file] = await Promise.all([page.waitForEvent('download'), button(page, name).click()]);
  return buffer(await file.createReadStream());
}

async function login(account) {
  const page = await fresh();
  const response = await enterAs(page, account);
  assert.equal(response.reply.status(), 200);
  assert.deepEqual((await response.reply.json()).roles, [account]);
  return { page, token: response.credentials };
}

async function issue() {
  const { page, token } = await login('issue');
  const orders = new Map();
  for (const c of cfg.cases) {
    const original = Buffer.from(c.original, 'base64');
    assert.equal(hash(original), c.expected.order);
    if (orders.has(c.expected.order)) continue;
    stage(c, 'issue synthetic order through API');
    const order = JSON.parse(original);
    const issued = await page.evaluate(
      async ({ order, token }) => {
        const response = await fetch('/api/studio/requirements/issue', {
          method: 'POST',
          redirect: 'error',
          credentials: 'omit',
          headers: { 'Content-Type': 'application/json', Authorization: token },
          body: JSON.stringify(order),
        });
        if (!response.ok) return null;
        return response.json();
      },
      { order, token }
    );
    assert.deepEqual(issued, order);
    orders.set(c.expected.order, original);
  }
  await page.context().close();
  return orders;
}

async function write(c) {
  stage(c, 'restore draft');
  const { page } = await login('author');
  await button(page, 'Open file').click();
  await dialog(page)
    .locator('input[type=file]')
    .setInputFiles(upload(c.name + '.studio.json', Buffer.from(c.draft, 'base64')));
  await button(page, 'Restore as new draft').click();
  const saved = page.getByText('Saved on this device', { exact: true });
  await saved.waitFor();
  stage(c, 'edit required business field');
  let field;
  if (c.code === '02006') field = page.getByLabel('Postal code', { exact: true });
  else if (c.code === '02003') field = page.getByRole('textbox', { name: /^Order code/ });
  else {
    assert.equal(c.code, '02004@2.0.4');
    await page.getByLabel('Find a field').fill('Version');
    await page
      .getByRole('button', { name: /^Document version\s*Documents\b/ })
      .first()
      .click();
    field = page.locator('[data-field="Version"] input').first();
  }
  await expect(field).toBeVisible();
  await expect(field).toHaveValue('00000');
  await field.fill(c.value);
  await field.blur();
  await expect(field).toHaveValue(c.value);
  await saved.waitFor();

  stage(c, 'review original draft');
  const [normal] = await Promise.all([
    page.waitForResponse((response) => response.url() === cfg.origin + '/api/studio/review'),
    page
      .getByRole('banner')
      .getByRole('button', { name: /^Review/ })
      .click(),
  ]);
  assert.equal(normal.status(), 200);
  const review = await normal.json();
  assert.ok(review.ready && review.roundtrip);
  assert.equal(review.reader.status, 'passed');
  assert.match(review.sha256, /^[0-9a-f]{64}$/);
  await page.getByText('Ready to download', { exact: true }).waitFor();

  stage(c, 'review explicit order flags');
  const flag = dialog(page).getByRole('checkbox', { name: /BaSyx Java/ });
  await expect(flag).not.toBeChecked();
  const [response] = await Promise.all([
    page.waitForResponse((r) => r.url() === cfg.origin + '/api/studio/review'),
    flag.check(),
  ]);
  assert.equal(response.status(), 200);
  const profiled = await response.json();
  assert.ok(profiled.ready && profiled.roundtrip);
  assert.equal(profiled.sha256, c.expected.product);
  assert.equal(profiled.reader.status, 'passed');

  stage(c, 'download delivery and receipt');
  const receipt = JSON.parse(await download(page, 'Save report'));
  assert.equal(receipt.report.sha256, c.expected.product);
  assert.deepEqual(receipt.report.buyer, JSON.parse(Buffer.from(c.original, 'base64')));
  const archive = await download(page, 'Buyer ZIP');
  await saved.waitFor();
  await page.context().close();
  return { archive, ordinary: review.sha256, explicit: profiled.explicitOrderDefaults };
}

async function inspect(c, original, archive) {
  stage(c, 'inspect in fresh buyer profile');
  const { page } = await login('inspect');
  await button(page, 'Inspect delivery').click();
  const inputs = dialog(page).locator('input[type=file]');
  await inputs.last().setInputFiles(upload('delivery.zip', archive));
  await expect(button(page, 'Inspect files')).toBeDisabled();
  await inputs.first().setInputFiles(upload('original.json', original));
  await button(page, 'Inspect files').click();
  const inspection = JSON.parse(await download(page, 'Save inspection'));
  assert.equal(inspection.originalSource, 'file');
  assert.equal(inspection.passed, true);
  assert.equal(inspection.requestMatch, 'matched');
  assert.equal(inspection.sha256, c.expected.product);
  assert.equal(inspection.reader.status, 'passed');
  assert.equal(inspection.input.sha256, hash(archive));
  assert.equal(inspection.original.sha256, c.expected.order);
  await page.context().close();
  return inspection;
}

try {
  const denied = await fresh();
  assert.equal((await enterAs(denied, 'denied')).reply.status(), 403);
  await denied.context().close();
  const orders = await issue();
  const deliveries = [];
  for (const c of cfg.cases) {
    const { archive, ordinary, explicit } = await write(c);
    const inspection = await inspect(c, orders.get(c.expected.order), archive);
    deliveries.push({
      name: c.name,
      ordinary,
      explicit,
      inspection,
      archive: archive.toString('base64'),
    });
  }
  assert.deepEqual(errors, []);
  process.stdout.write(
    JSON.stringify({ orders: orders.size, browser: browser.version(), deliveries, witness }) + '\n'
  );
} finally {
  await browser.close();
}

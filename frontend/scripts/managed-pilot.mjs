// SPDX-License-Identifier: MPL-2.0
/** Edit each controlled order in an empty author profile. Inspect it as a different user. */
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { buffer } from 'node:stream/consumers';
import { expect } from '@playwright/test';
import { checkDialog } from './studio-dialog-check.mjs';
import { browser, cfg, enterAs, labPage } from './studio-web-lab.mjs';

const witness = [];
const errors = [];
const quantityRoles = {};
const screens = [];
const fresh = (audit = false) => labPage((name) => errors.push(name), audit, witness);
const hash = (data) => createHash('sha256').update(data).digest('hex');
const button = (page, name) => page.getByRole('button', { name, exact: true });
const dialog = (page) => page.getByRole('dialog');
const upload = (name, data) => ({ name, buffer: data, mimeType: 'application/octet-stream' });
const stage = (c, action) => process.stderr.write('Checking ' + c.name + ' ' + action + '\n');

async function download(page, name) {
  const [file] = await Promise.all([page.waitForEvent('download'), button(page, name).click()]);
  return buffer(await file.createReadStream());
}

async function login(account, german = false, audit = false) {
  const page = await fresh(audit);
  if (german) {
    await button(page, 'Deutsch').click();
    await expect(button(page, 'Anmelden')).toBeEnabled();
  }
  const response = await enterAs(page, account);
  assert.equal(response.reply.status(), 200);
  assert.deepEqual((await response.reply.json()).roles, [account]);
  if (!(account in quantityRoles)) {
    const status = await page.evaluate(
      async (token) =>
        (
          await fetch('/api/studio/inspect-quantities', {
            method: 'POST',
            redirect: 'error',
            credentials: 'omit',
            headers: { Authorization: token },
          })
        ).status,
      response.credentials
    );
    assert.equal(status, account === 'inspect' ? 415 : 403);
    quantityRoles[account] = status;
  }
  if (account !== 'issue')
    await expect(
      button(page, german ? 'Werte und Einheiten festlegen' : 'Agree values and units')
    ).toHaveCount(0);
  return { page, token: response.credentials };
}

async function createAgreement(c) {
  stage(c, 'prepare buyer agreement');
  const german = ['P06', 'P08'].includes(c.name);
  const t = (en, de) => (german ? de : en);
  const { page } = await login('issue', german, true);
  const expected = Buffer.from(c.agreement, 'base64');
  const data = JSON.parse(expected);
  const [row] = data.quantities;
  const input = (field) => page.locator('#agreement-' + field);
  const check = async (state) => {
    const label = [c.name, german ? 'de' : 'en', 'issuer', state].join('-');
    const problem = await checkDialog(page, label, screens);
    if (problem) {
      process.stderr.write('Dialog check ' + problem.error + '\n');
      throw new Error('Review the accessibility results.');
    }
  };
  await button(page, t('Agree values and units', 'Werte und Einheiten festlegen')).click();
  await check('select');
  await dialog(page)
    .locator('input[type=file]')
    .setInputFiles(upload('original.json', Buffer.from(c.original, 'base64')));
  await input('asset').waitFor();
  await expect(page.getByText(c.expected.order, { exact: true })).toBeVisible();
  let requestsWhileEditing = 0;
  page.context().on('request', (request) => {
    if (/^https?:/.test(request.url())) requestsWhileEditing++;
  });
  const review = button(page, t('Review agreement', 'Vereinbarung prüfen'));
  const save = t('Download agreement', 'Vereinbarung herunterladen');
  await input('asset').fill(data.globalAssetId);
  for (const [key, value] of Object.entries(row)) await input('0-' + key).fill(value);
  await check('entered');
  // A decimal comma and a duplicate semantic property must have visible corrections.
  await input('0-value').fill('6,0');
  await review.click();
  await expect(input('0-value')).toBeFocused();
  await expect(button(page, save)).toHaveCount(0);
  await check('invalid');
  await input('0-value').fill(row.value);
  await button(page, t('Add measurement', 'Messwert hinzufügen')).click();
  await expect(input('1-submodelId')).toHaveValue(row.submodelId);
  await input('1-semanticId').fill(row.semanticId);
  await review.click();
  await expect(input('1-semanticId')).toBeFocused();
  await expect(button(page, save)).toHaveCount(0);
  await button(page, t('Remove measurement 2', 'Messwert entfernen · 2')).click();
  await page.keyboard.press('Escape');
  await button(page, t('Keep editing', 'Weiter bearbeiten')).click();
  await expect(input('0-value')).toHaveValue(row.value);
  await review.click();
  await expect(page.getByText(hash(expected), { exact: true })).toBeVisible();
  await check('review');
  await button(page, t('Edit measurements', 'Messwerte bearbeiten')).click();
  await expect(button(page, save)).toHaveCount(0);
  await review.click();
  const actual = await download(page, save);
  assert.deepEqual(actual, expected);
  await check('download');
  await button(
    page,
    t('I have saved the agreement', 'Ich habe die Vereinbarung gesichert')
  ).click();
  await expect(dialog(page)).toHaveCount(0);
  assert.equal(requestsWhileEditing, 0);
  const proof = { name: c.name, agreementSha256: hash(actual), requestsWhileEditing };
  await page.context().close();
  // Feed the real downloaded file into both fresh inspector sessions.
  c.agreement = actual.toString('base64');
  return proof;
}

async function issue() {
  process.stderr.write('Checking pilot issuer login\n');
  const { page, token } = await login('issue');
  process.stderr.write('Checking pilot issuer ready\n');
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

async function write(c, altered = false) {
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
  if (altered) assert.notEqual(profiled.sha256, c.expected.product);
  else assert.equal(profiled.sha256, c.expected.product);
  assert.equal(profiled.reader.status, 'passed');

  stage(c, 'download delivery and receipt');
  const receipt = JSON.parse(await download(page, 'Save report'));
  assert.equal(receipt.report.sha256, profiled.sha256);
  assert.deepEqual(receipt.report.buyer, JSON.parse(Buffer.from(c.original, 'base64')));
  const archive = await download(page, 'Buyer ZIP');
  await saved.waitFor();
  await page.context().close();
  return {
    archive,
    product: profiled.sha256,
    ordinary: review.sha256,
    explicit: profiled.explicitOrderDefaults,
  };
}

async function inspect(c, original, archive, product, altered = false) {
  stage(c, 'inspect in fresh buyer profile');
  const german = ['P06', 'P08'].includes(c.name);
  const t = (en, de) => (german ? de : en);
  const { page } = await login('inspect', german, Boolean(c.agreement));
  async function check(state) {
    const label = [c.name, german ? 'de' : 'en', altered ? 'changed' : 'original', state].join('-');
    const problem = await checkDialog(page, label, screens);
    if (problem) {
      process.stderr.write('Dialog check ' + problem.error + '\n');
      throw new Error('Review the accessibility results.');
    }
  }
  await button(page, t('Inspect delivery', 'Lieferung prüfen')).click();
  const inputs = dialog(page).locator('input[type=file]');
  await inputs.last().setInputFiles(upload('delivery.zip', archive));
  await expect(button(page, t('Inspect files', 'Dateien prüfen'))).toBeDisabled();
  await inputs.first().setInputFiles(upload('original.json', original));
  await button(page, t('Inspect files', 'Dateien prüfen')).click();
  const inspection = JSON.parse(
    await download(page, t('Save inspection', 'Prüfbericht speichern'))
  );
  assert.equal(inspection.originalSource, 'file');
  assert.equal(inspection.passed, true);
  assert.equal(inspection.requestMatch, 'matched');
  assert.equal(inspection.sha256, product);
  assert.equal(inspection.reader.status, 'passed');
  assert.equal(inspection.input.sha256, hash(archive));
  assert.equal(inspection.original.sha256, c.expected.order);
  let combined = null;
  if (c.agreement) {
    stage(c, altered ? 'block changed product unit' : 'verify separate agreement');
    await page
      .getByText(
        t(
          'No separate agreement for values and units was checked.',
          'Es wurde keine separate Vereinbarung zu Werten und Einheiten geprüft.'
        )
      )
      .waitFor();
    const toggle = page.getByRole('checkbox', {
      name: t('Check agreed values and units', 'Vereinbarte Werte und Einheiten prüfen'),
    });
    await toggle.focus();
    await toggle.press('Space');
    await expect(toggle).toBeChecked();
    await check('select');
    await expect(button(page, t('Save inspection', 'Prüfbericht speichern'))).toHaveCount(0);
    await expect(button(page, t('Inspect files', 'Dateien prüfen'))).toBeDisabled();
    const terms = Buffer.from(c.agreement, 'base64');
    await inputs.last().setInputFiles(upload('terms.json', terms));
    await check('selected');
    await button(page, t('Inspect files', 'Dateien prüfen')).click();
    const result = page.locator('.inspectionResult');
    if (altered) {
      await result
        .getByRole('heading', { name: t('Delivery blocked', 'Lieferung gesperrt'), exact: true })
        .waitFor();
      await result.getByText(t(/Unit identifier differs/, /Einheitenkennung weicht ab/)).waitFor();
    } else
      await result
        .getByText(
          t(
            'All agreed values and units match.',
            'Alle vereinbarten Werte und Einheiten stimmen überein.'
          )
        )
        .waitFor();
    await expect(result.locator('.receiptHeader h3')).toBeFocused();
    await check('result');
    combined = JSON.parse(await download(page, t('Save inspection', 'Prüfbericht speichern')));
    assert.equal(combined.originalSource, 'file');
    assert.equal(combined.studioQuantityInspection, 1);
    assert.equal(combined.passed, !altered);
    assert.equal(combined.inspection.passed, true);
    assert.equal(combined.inspection.sha256, product);
    assert.equal(combined.quantity.passed, !altered);
    assert.equal(combined.quantity.agreementSha256, hash(terms));
    assert.deepEqual(
      combined.quantity.failures,
      altered ? [{ index: 0, reason: 'unit-mismatch' }] : []
    );
    await button(page, t('Remove terms.json', 'Entfernen · terms.json')).click();
    await expect(button(page, t('Save inspection', 'Prüfbericht speichern'))).toHaveCount(0);
    await expect(button(page, t('Inspect files', 'Dateien prüfen'))).toBeDisabled();
  }
  await page.context().close();
  return { inspection, combined };
}

try {
  process.stderr.write('Checking pilot denied page\n');
  const denied = await fresh();
  process.stderr.write('Checking pilot denied sign-in\n');
  const deniedResult = await enterAs(denied, 'denied');
  process.stderr.write('Checking pilot denied response\n');
  assert.equal(deniedResult.reply.status(), 403);
  await denied.context().close();
  const orders = await issue();
  const issuedTerms = [];
  for (const c of cfg.cases) if (c.agreement) issuedTerms.push(await createAgreement(c));
  const deliveries = [];
  for (const c of cfg.cases) {
    const { archive, product, ordinary, explicit } = await write(c);
    const original = orders.get(c.expected.order);
    const { inspection, combined } = await inspect(c, original, archive, product);
    let changedUnit = null;
    if (c.changedUnitDraft) {
      const wrong = await write({ ...c, draft: c.changedUnitDraft }, true);
      const proof = await inspect(c, original, wrong.archive, wrong.product, true);
      changedUnit = { archive: wrong.archive.toString('base64'), combined: proof.combined };
    }
    deliveries.push({
      name: c.name,
      ordinary,
      explicit,
      inspection,
      combined,
      changedUnit,
      archive: archive.toString('base64'),
    });
  }
  assert.deepEqual(errors, []);
  process.stdout.write(
    JSON.stringify({
      orders: orders.size,
      quantityRoles,
      issuedTerms,
      screens,
      browser: browser.version(),
      deliveries,
      witness,
    }) + '\n'
  );
} finally {
  await browser.close();
}

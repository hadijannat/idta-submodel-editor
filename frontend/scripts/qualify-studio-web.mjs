// SPDX-License-Identifier: MPL-2.0
/** Three isolated user journeys on the loopback lab. Credentials only arrive over stdin. */
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { expect } from '@playwright/test';
import {
  cfg,
  browser,
  checkRecoveredDenials,
  enterAs,
  labPage,
  press,
  receive,
} from './studio-web-lab.mjs';
import { keys, reach, chooseFile, typeValue } from './studio-keyboard.mjs';

const german = cfg.language === 'de';
const t = (en, de) => (german ? de : en);
const proof = {
  language: t('en', 'de'),
  roles: {},
  screens: [],
  errors: [],
};
if (cfg.auditWitness) proof.witness = [];
if (cfg.keys) {
  proof.keys = keys;
  proof.appearance = cfg.appearance ?? 'normal';
}
const digest = (data) => createHash('sha256').update(data).digest('hex');
const button = (page, name) => page.getByRole('button', { name, exact: true });
const dialog = (page) => page.getByRole('dialog');
const upload = (name, buffer) => ({ name, buffer, mimeType: 'application/octet-stream' });
const progress = (label) => process.stderr.write('Checking ' + label + '\n');

async function jump(page, action, step) {
  if (!cfg.keys) return;
  const heading = page.locator('#studio-heading');
  await expect(heading).toBeFocused();
  const shortcut = button(
    page,
    action === 'review'
      ? t('Go to package review', 'Zur Paketprüfung')
      : t('Go to buyer requirements', 'Zu den Kundenanforderungen')
  );
  const before = keys.tabs;
  await press(shortcut);
  await expect(page.locator('#studio-' + action)).toBeFocused();
  keys.jumps[step] = keys.tabs - before;
  assert.ok(keys.jumps[step] <= 2, 'Too many stops before the product shortcut.');
}

async function uploadTo(field, file) {
  if (cfg.keys) return chooseFile(field, file);
  await field.setInputFiles(file);
}

async function editField(field, text) {
  if (cfg.keys) return typeValue(field, text);
  await field.fill(text);
}

async function enable(option) {
  if (!cfg.keys) return option.check();
  await reach(option);
  if (!(await option.isChecked())) await option.page().keyboard.press('Space');
  await expect(option).toBeChecked();
}

async function download(page, name) {
  const [file] = await Promise.all([page.waitForEvent('download'), press(button(page, name))]);
  return readFile(await file.path());
}
async function screen(page, label) {
  await page.evaluate(() => document.fonts.ready);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  if (cfg.appearance === 'forced')
    assert.ok(await page.evaluate(() => matchMedia('(forced-colors: active)').matches));
  if (cfg.appearance === 'spaced') {
    const spaces = await page.evaluate(() => {
      const body = getComputedStyle(document.body);
      const size = parseFloat(body.fontSize);
      return [
        parseFloat(body.letterSpacing) / size,
        parseFloat(body.wordSpacing) / size,
        parseFloat(body.lineHeight) / size,
      ];
    });
    assert.ok(spaces[0] >= 0.119 && spaces[1] >= 0.159 && spaces[2] >= 1.49);
  }
  assert.ok(overflow <= 1, label + ' horizontal overflow ' + overflow);
  const dialogOverflow = await page
    .getByRole('dialog')
    .evaluateAll((elements) =>
      Math.max(0, ...elements.map((el) => el.scrollWidth - el.clientWidth))
    );
  assert.ok(dialogOverflow <= 1, label + ' dialog overflow ' + dialogOverflow);
  const checks = { label, ...page.viewportSize(), overflow, dialogOverflow };
  if (cfg.axe) {
    checks.violations = await page.evaluate(async () => {
      const audit = await window.axe.run(document, {
        runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'] },
        resultTypes: ['violations'],
      });
      return audit.violations.map((v) => ({
        id: v.id,
        impact: v.impact,
        count: v.nodes.length,
        summary: v.nodes[0]?.failureSummary,
        targets: v.nodes.slice(0, 4).map((n) => n.target.join(' ')),
      }));
    });
  }
  if (cfg.screens) await page.screenshot({ path: join(cfg.screens, label + '.png') });
  proof.screens.push(checks);
}

function newPage() {
  return labPage((name) => proof.errors.push(name), true, proof.witness);
}

async function login(page, account, mode = 'start') {
  if (german && mode === 'start') {
    await dialog(page).waitFor();
    if (await button(page, 'Deutsch').isVisible()) await press(button(page, 'Deutsch'));
    await expect(button(page, 'Anmelden')).toBeEnabled();
  }
  const { reply, credentials } = await enterAs(page, account, mode);
  const routes = await page.evaluate(async (token) => {
    const results = {};
    for (const [name, path] of Object.entries({
      issue: '/api/studio/requirements/issue',
      author: '/api/studio/review',
      inspect: '/api/studio/inspect',
      monitor: '/ops/metrics',
    })) {
      const response = await fetch(path, {
        method: name === 'monitor' ? 'GET' : 'POST',
        headers: { Authorization: token },
        redirect: 'error',
        credentials: 'omit',
      });
      results[name] = response.status;
    }
    return results;
  }, credentials);
  for (const [role, code] of Object.entries(routes)) {
    if (role === account)
      assert.ok(
        role === 'monitor' ? code === 200 : [400, 415, 422].includes(code),
        role + ' access, received ' + code
      );
    else assert.equal(code, 403, account + ' must not access ' + role);
  }
  proof.permissions ??= {};
  proof.permissions[account] = routes;
  if (account === 'denied' || account === 'monitor') {
    assert.equal(reply.status(), 403);
    await page.getByRole('alert').waitFor();
    assert.equal(await button(page, t('Open example', 'Beispiel öffnen')).count(), 0);
    proof.roles[account] = 403;
    return;
  }
  assert.equal(reply.status(), 200);
  const { roles } = await reply.json();
  assert.deepEqual(roles, [account]);
  if (mode === 'different') {
    await page
      .getByRole('alert')
      .filter({
        hasText: t(
          'The account or permissions changed',
          'Konto oder Berechtigungen wurden geändert'
        ),
      })
      .waitFor();
    await page
      .getByRole('heading', { name: t('Workspace locked', 'Arbeitsbereich gesperrt') })
      .waitFor();
    return;
  }
  await page
    .getByRole('dialog', {
      name: /Sign in to your workspace|Workspace locked|Im Arbeitsbereich anmelden|Arbeitsbereich gesperrt/,
    })
    .waitFor({ state: 'hidden' });
  if (mode === 'resume') return;
  await page
    .getByRole('heading', {
      name: t(/^(Products|Orders and deliveries)$/, /^(Produkte|Anfragen und Lieferungen)$/),
    })
    .waitFor();
  for (const [role, action] of [
    ['author', t('Open example', 'Beispiel öffnen')],
    ['issue', t('Design requirements', 'Anforderungen gestalten')],
    ['inspect', t('Inspect delivery', 'Lieferung prüfen')],
  ]) {
    assert.equal(
      await button(page, action).count(),
      Number(role === account),
      role + ' visibility for ' + account
    );
  }
  proof.roles[account] = roles;
}

async function issue() {
  progress('buyer issuance');
  const page = await newPage();
  await page.keyboard.press('Escape');
  await expect(dialog(page)).toBeVisible();
  if (cfg.keys) await reach(button(page, 'Deutsch'));
  else await button(page, 'Deutsch').focus();
  await expect(button(page, 'Sign in')).toBeEnabled();
  await page.keyboard.press('Tab');
  await expect(button(page, 'Sign in')).toBeFocused();
  await page.keyboard.press('Shift+Tab');
  await expect(button(page, 'Deutsch')).toBeFocused();
  if (german) await press(button(page, 'Deutsch'));
  await screen(page, '01-sign-in');
  if (!cfg.viewport) await page.setViewportSize({ width: 320, height: 680 });
  if (!cfg.viewport) await screen(page, '01b-sign-in-narrow');
  if (!cfg.viewport) await page.setViewportSize({ width: 1440, height: 900 });
  await login(page, 'issue');
  await screen(page, '02-buyer');
  await press(button(page, t('Design requirements', 'Anforderungen gestalten')));
  await editField(
    page.getByLabel(t('Request name', 'Name der Anfrage'), { exact: true }),
    'P-402 buyer trial'
  );
  await press(
    dialog(page)
      .locator('.designResults')
      .getByRole('button', { name: /IDTA 02006 .*v4[.]0$/ })
  );
  if (cfg.keys) await screen(page, '02b-guide-selection');
  await press(button(page, t('Field rules', 'Feldregeln')));
  await editField(
    page.getByRole('searchbox', { name: t('Find a field', 'Feld suchen') }),
    'SerialNumber'
  );
  await dialog(page)
    .locator('.designPath')
    .filter({ hasText: /^SerialNumber$/ })
    .waitFor();
  if (cfg.keys) await screen(page, '02c-field-rule');
  await press(button(page, t('Add rule', 'Regel hinzufügen')));
  await press(button(page, t('Delivery', 'Lieferung')));
  await enable(page.getByLabel(t('Independent BaSyx read-back', 'Unabhängige BaSyx-Prüfung')));
  if (cfg.keys) await screen(page, '02d-delivery');
  await press(button(page, t('Check request', 'Anfrage prüfen')));
  await button(page, t('Download request', 'Anfrage herunterladen')).waitFor();
  assert.equal(await button(page, t('Start product', 'Produkt anlegen')).count(), 0);
  await screen(page, '03-issued-request');
  if (!cfg.viewport) await page.setViewportSize({ width: 720, height: 450 });
  if (!cfg.viewport) await screen(page, '03b-issued-request-compact');
  if (!cfg.viewport) await page.setViewportSize({ width: 1440, height: 900 });
  const original = await download(page, t('Download request', 'Anfrage herunterladen'));
  assert.equal(JSON.parse(original).guides[0].guide, '02006');
  await page.context().close();
  return original;
}

async function author(original) {
  progress('supplier authoring, postal correction and backup');
  const page = await newPage();
  await login(page, 'author');
  await screen(page, '04-supplier');
  if (!cfg.viewport) await page.setViewportSize({ width: 320, height: 740 });
  if (!cfg.viewport) await screen(page, '04b-supplier-narrow');
  if (!cfg.viewport) await page.setViewportSize({ width: 1440, height: 900 });
  await press(button(page, t('Open example', 'Beispiel öffnen')));
  await button(page, t('Use 52062', 'Übernehmen 52062')).waitFor();
  await jump(page, 'review', 'opened');
  await press(
    page.getByRole('banner').getByRole('button', { name: t(/^Review/, /^Paket prüfen|^Prüfen/) })
  );
  await page.getByText(t('1 issue to fix', '1 Problem zu beheben')).waitFor();
  assert.equal(await button(page, t('Download AASX', 'Herunterladen AASX')).count(), 0);
  if (cfg.keys) await screen(page, '04d-review-error');
  await press(button(page, t('Fix', 'Ändern')));
  await page.waitForFunction(() => document.activeElement?.tagName === 'INPUT');
  assert.ok(
    await page
      .getByLabel(t('Postal code', 'Postleitzahl'), { exact: true })
      .evaluate((el) => el === document.activeElement)
  );
  await press(button(page, t('Use 52062', 'Übernehmen 52062')));
  await page.getByText(t('Saved on this device', 'Lokal gespeichert'), { exact: true }).waitFor();
  progress('workspace lock, account change and reauthentication');
  await press(button(page, t('Lock workspace', 'Arbeitsbereich sperren')));
  await page
    .getByRole('heading', { name: t('Workspace locked', 'Arbeitsbereich gesperrt') })
    .waitFor();
  await expect(page.getByLabel(t('Postal code', 'Postleitzahl'), { exact: true })).toBeHidden();
  await page.keyboard.press('Escape');
  await expect(dialog(page)).toBeVisible();
  await screen(page, '04c-locked');
  // Simulate a change of identity at the external service, retaining all local drafts.
  await page.context().clearCookies();
  await login(page, 'inspect', 'different');
  await page.context().clearCookies();
  await login(page, 'author', 'resume');
  assert.equal(
    await page.getByLabel(t('Postal code', 'Postleitzahl'), { exact: true }).inputValue(),
    '52062'
  );
  proof.workspace = { differentAccount: 'refused', originalAccount: 'restored' };
  await jump(page, 'buyer', 'unlocked');
  await press(button(page, t('Buyer requirements', 'Kundenanforderungen')));
  await uploadTo(dialog(page).locator('input[type=file]'), upload('original.json', original));
  await dialog(page).getByRole('heading', { name: 'P-402 buyer trial' }).waitFor();
  if (cfg.keys) await screen(page, '04e-accept-request');
  await press(button(page, t('Apply request', 'Anfrage anwenden')));
  await page.getByText(t('Saved on this device', 'Lokal gespeichert'), { exact: true }).waitFor();
  await press(button(page, t('History', 'Verlauf')));
  const backup = await download(page, t('Back up draft', 'Entwurf sichern'));
  assert.equal(JSON.parse(backup).files.length, 2);
  await page.context().close();

  return backup;
}

async function restore(backup) {
  progress('restore into empty browser storage');
  const fresh = await newPage();
  await login(fresh, 'author');
  await press(button(fresh, t('Open file', 'Datei öffnen')));
  await uploadTo(dialog(fresh).locator('input[type=file]'), upload('pump.studio.json', backup));
  if (cfg.keys) await screen(fresh, '05a-backup');
  await press(button(fresh, t('Restore as new draft', 'Als neuen Entwurf wiederherstellen')));
  await fresh.getByText(t('Saved on this device', 'Lokal gespeichert'), { exact: true }).waitFor();
  assert.equal(
    await fresh.getByLabel(t('Postal code', 'Postleitzahl'), { exact: true }).inputValue(),
    '52062'
  );
  await screen(fresh, '05-restored');
  if (!cfg.viewport) await fresh.setViewportSize({ width: 375, height: 740 });
  if (!cfg.viewport) await screen(fresh, '05b-restored-narrow');
  if (!cfg.viewport) await fresh.setViewportSize({ width: 1440, height: 900 });
  await jump(fresh, 'review', 'restored');
  await press(
    fresh.getByRole('banner').getByRole('button', { name: t(/^Review/, /^Paket prüfen|^Prüfen/) })
  );
  await fresh.getByText(t('Ready to download', 'Bereit zum Download')).waitFor();
  if (cfg.keys) await screen(fresh, '05c-ready');
  const report = JSON.parse(
    (await download(fresh, t('Save report', 'Bericht speichern'))).toString()
  );
  const product = await download(fresh, t('Download AASX', 'Herunterladen AASX'));
  assert.equal(report.report.sha256, digest(product));
  assert.equal(report.report.reader.status, 'passed');
  await fresh.getByText(t('Saved on this device', 'Lokal gespeichert'), { exact: true }).waitFor();
  await press(
    fresh.getByRole('banner').getByRole('button', { name: t(/^Review/, /^Paket prüfen|^Prüfen/) })
  );
  await fresh.getByText(t('Ready to download', 'Bereit zum Download')).waitFor();
  const zip = await download(fresh, t('Buyer ZIP', 'Kunden-ZIP'));
  proof.backupBytes = backup.length;
  proof.productSha256 = digest(product);
  await fresh.context().close();
  return zip;
}

async function inspect(original, zip) {
  progress('incoming inspection and digest comparison');
  const page = await newPage();
  await login(page, 'inspect');
  if (!cfg.viewport) await page.setViewportSize({ width: 720, height: 700 });
  await press(button(page, t('Inspect delivery', 'Lieferung prüfen')));
  const fields = dialog(page).locator('input[type=file]');
  await uploadTo(fields.last(), upload('delivery.zip', zip));
  assert.ok(await button(page, t('Inspect files', 'Dateien prüfen')).isDisabled());
  await uploadTo(fields.first(), upload('original.json', original));
  if (cfg.keys) await screen(page, '06a-both-files');
  await press(button(page, t('Inspect files', 'Dateien prüfen')));
  await button(page, t('Save inspection', 'Prüfbericht speichern')).waitFor();
  const report = JSON.parse(
    (await download(page, t('Save inspection', 'Prüfbericht speichern'))).toString()
  );
  assert.equal(report.passed, true);
  assert.equal(report.requestMatch, 'matched');
  assert.equal(report.original.sha256, digest(original));
  assert.equal(report.input.sha256, digest(zip));
  assert.equal(report.sha256, proof.productSha256);
  assert.equal(report.reader.status, 'passed');
  await screen(page, '06-inspection');
  proof.requestSha256 = digest(original);
  proof.deliverySha256 = digest(zip);
  proof.reader = report.reader.status;
  await page.context().close();
}

async function signedInAuthor(page) {
  // A session response precedes the catalogue load. Closing this context
  // immediately can discard a response that the server has already audited.
  const [catalogue, signedIn] = await Promise.all([
    page.waitForResponse((response) =>
      response.url().startsWith(cfg.origin + '/api/studio/templates?')
    ),
    enterAs(page, 'author'),
  ]);
  assert.equal(catalogue.status(), 200);
  assert.equal(await catalogue.finished(), null);
  await page.getByRole('heading', { name: 'Products', exact: true }).waitFor();
  return signedIn;
}

async function rotate() {
  progress('signing key replacement in the synthetic realm');
  const first = await newPage();
  const original = await signedInAuthor(first);
  assert.equal(original.reply.status(), 200);
  const old = await original.reply.json();
  await first.context().close();
  process.stdout.write(JSON.stringify({ event: 'replace-identity' }) + '\n');
  const next = await receive();
  assert.equal(next.event, 'identity-ready');
  const second = await newPage();
  const replacement = await signedInAuthor(second);
  assert.equal(replacement.reply.status(), 200);
  assert.equal((await replacement.reply.json()).workspace, old.workspace);
  const previous = await second.evaluate(
    async (token) =>
      (
        await fetch('/api/session', {
          headers: { Authorization: token },
          credentials: 'omit',
          redirect: 'error',
        })
      ).status,
    original.credentials
  );
  assert.equal(previous, 401);
  proof.rotation = {
    oldCredentialAfterRefresh: previous,
    replacement: replacement.reply.status(),
    sameWorkspace: true,
  };
  await second.context().close();
}

try {
  if (cfg.rotate) await rotate();
  if (cfg.recovery) {
    progress('disabled accounts after identity restore');
    proof.disabledAccountsRefused = 0;
    for (const fixture of ['trial-00', 'trial-01']) {
      const page = await newPage();
      await checkRecoveredDenials(page, fixture);
      await page.context().close();
      proof.disabledAccountsRefused++;
    }
  }
  for (const role of ['denied', 'monitor']) {
    progress(role === 'denied' ? 'account without a role' : 'monitor account');
    const denied = await newPage();
    await login(denied, role);
    await denied.context().close();
  }
  if (cfg.replay) {
    const { backup, original, delivery, productSha256 } = cfg.replay;
    const rebuilt = await restore(Buffer.from(backup, 'base64'));
    assert.equal(proof.productSha256, productSha256);
    await inspect(Buffer.from(original, 'base64'), Buffer.from(delivery, 'base64'));
    proof.recovered = { originalDelivery: proof.deliverySha256, regenerated: digest(rebuilt) };
    await inspect(Buffer.from(original, 'base64'), rebuilt);
  } else {
    const original = await issue();
    const backup = await author(original);
    const delivery = await restore(backup);
    await inspect(original, delivery);
    if (cfg.capture)
      proof.archive = {
        original: original.toString('base64'),
        backup: backup.toString('base64'),
        delivery: delivery.toString('base64'),
        productSha256: proof.productSha256,
      };
  }
  proof.browser = browser.version();
  assert.deepEqual(proof.errors, []);
  for (const screen of proof.screens) {
    if (cfg.axe) assert.deepEqual(screen.violations, [], screen.label + ' accessibility');
  }
  process.stdout.write(JSON.stringify(proof, null, 2) + '\n');
} finally {
  await browser.close();
}

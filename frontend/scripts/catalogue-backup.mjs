// SPDX-License-Identifier: MPL-2.0
/** Move an entire synthetic catalogue to a different browser profile. */
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { expect } from '@playwright/test';
import { readProfile } from './catalogue-undo.mjs';
import { cfg, enterAs, labPage, press } from './studio-web-lab.mjs';

const button = (root, name) => root.getByRole('button', { name, exact: true });
const dialog = (page) => page.getByRole('dialog');
const hash = (bytes) => createHash('sha256').update(bytes).digest('hex');
const rows = (state) => state.drafts.slice().sort((a, b) => a.sourceRow.row - b.sourceRow.row);

async function checkDialog(page, label, screens) {
  const prior = page.viewportSize();
  for (const [width, height] of [
    [1440, 900],
    [320, 225],
  ]) {
    await page.setViewportSize({ width, height });
    await page.evaluate(() => document.fonts.ready);
    const result = await page.evaluate(async () => {
      const current = document.querySelector('dialog[open]');
      const layout = Math.max(
        document.documentElement.scrollWidth - innerWidth,
        current.scrollWidth - current.clientWidth
      );
      const audit = await window.axe.run(document, {
        runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'] },
        resultTypes: ['violations'],
      });
      return { overflow: layout, violations: audit.violations.map((v) => v.id) };
    });
    if (result.overflow > 1 || result.violations.length)
      return {
        error:
          label + '-' + width + '-overflow-' + result.overflow + '-' + result.violations.join('-'),
      };
    screens.push({ label, width, height, ...result });
  }
  await page.setViewportSize(prior);
}

async function download(page, label) {
  const [file] = await Promise.all([
    page.waitForEvent('download'),
    press(button(dialog(page), label)),
  ]);
  return { name: file.suggestedFilename(), buffer: await readFile(await file.path()) };
}

async function start(page, account, mode) {
  await enterAs(page, account, mode);
  await button(page, 'Restore products…').waitFor();
  await press(button(page, 'Restore products…'));
}

async function select(page, backup, receipt, german = false) {
  const label = (en, de) => (german ? de : en);
  const form = dialog(page);
  await form
    .getByLabel(label('Choose product backup', 'Produktsicherung wählen'))
    .setInputFiles(backup);
  await form.getByLabel(label('Choose checksum', 'Prüfsumme wählen')).setInputFiles(receipt);
  await expect(form.getByLabel(label('SHA-256 checksum', 'SHA-256-Prüfsumme'))).toHaveValue(
    receipt.buffer.toString().trim()
  );
  await press(button(form, label('Check all products', 'Alle Produkte prüfen')));
}

function comparable(product) {
  const { id, updated, rev, restoredFrom, ...data } = product;
  assert.ok(id && updated && rev);
  if (restoredFrom) assert.match(restoredFrom.sha256, /^[a-f0-9]{64}$/);
  // Missing example flags on early drafts and false have the same meaning.
  return JSON.parse(JSON.stringify({ ...data, example: data.example ?? false }));
}

export async function recoverProducts(source, count, stage, faults) {
  const screens = [];
  const screen = async (target, label) => {
    stage('check-dialog-' + label);
    const issue = await checkDialog(target, label, screens);
    if (issue) {
      stage('dialog-' + issue.error);
      throw new Error('Review dialog accessibility.');
    }
  };
  stage('download-product-backup');
  const before = await readProfile(source);
  const started = performance.now();
  const german = count === 8;
  const label = (en, de) => (german ? de : en);
  if (german) await press(button(source, 'Switch to German'));
  await press(button(source, label('Back up products…', 'Produkte sichern…')));
  await screen(source, 'prepare');
  await press(button(dialog(source), label('Prepare backup', 'Sicherung vorbereiten')));
  await button(dialog(source), label('Download backup', 'Sicherung herunterladen')).waitFor();
  await screen(source, 'prepared');
  const check = await download(source, label('Download checksum', 'Prüfsumme herunterladen'));
  const data = await download(source, label('Download backup', 'Sicherung herunterladen'));
  await press(button(dialog(source), label('Cancel', 'Abbrechen')));
  if (german) await press(button(source, 'Auf Englisch wechseln'));
  const backup = { ...data, mimeType: 'application/json' };
  const receipt = { ...check, mimeType: 'text/plain' };
  const digest = hash(backup.buffer);
  assert.equal(receipt.buffer.toString().trim(), digest);
  const set = JSON.parse(backup.buffer);
  assert.equal(set.items.length, count);
  for (const entry of set.items) assert.equal(hash(entry.data), entry.sha256);
  const backupMs = Math.round(performance.now() - started);
  const onError = (reason) => faults.push(reason);
  if (count === 8) {
    stage('refuse-other-account');
    const other = await labPage(onError);
    let uploads = 0;
    other.on('request', (r) => {
      if (r.url().includes('purpose=draft')) uploads++;
    });
    await start(other, 'full');
    await select(other, backup, receipt);
    await expect(dialog(other).getByRole('alert')).toContainText('original Studio account');
    assert.equal(uploads, 0);
    assert.deepEqual((await readProfile(other)).drafts, []);
    await other.context().close();
  }
  stage('open-empty-profile');
  const page = await labPage(onError, true);
  await enterAs(page, 'author');
  if (german) await press(button(page, 'Switch to German'));
  await press(button(page, label('Restore products…', 'Produkte wiederherstellen…')));
  await screen(page, 'empty');
  assert.deepEqual((await readProfile(page)).drafts, []);
  let uploads = 0;
  page.on('request', (r) => {
    if (r.url().includes('purpose=draft')) uploads++;
  });
  stage('refuse-wrong-checksum');
  await select(page, backup, { ...receipt, buffer: Buffer.from('0'.repeat(64)) }, german);
  await expect(dialog(page).getByRole('alert')).toContainText(
    label('do not match', 'stimmen nicht überein')
  );
  await screen(page, 'refusal');
  assert.equal(uploads, 0);
  let stale;
  if (count === 8) {
    stage('refuse-late-damage');
    const changed = JSON.parse(backup.buffer);
    changed.items.at(-1).data += ' ';
    const bad = Buffer.from(JSON.stringify(changed));
    await select(
      page,
      { ...backup, buffer: bad },
      { ...receipt, buffer: Buffer.from(hash(bad)) },
      german
    );
    await expect(dialog(page).getByRole('alert')).toContainText('Produkt 8');
    assert.equal(uploads, 0);
    stage('prepare-competing-tab');
    stale = await page.context().newPage();
    stale.on('pageerror', (err) => faults.push(err.name));
    await stale.goto(cfg.origin + '/studio');
    await enterAs(stale, 'author', 'resume');
    await press(button(stale, 'Produkte wiederherstellen…'));
    await select(stale, backup, receipt, true);
    await button(dialog(stale), 'Alle Produkte wiederherstellen').waitFor();
  }
  stage('verify-every-draft');
  const checkedAt = performance.now();
  await select(page, backup, receipt, german);
  await button(
    dialog(page),
    label('Restore all products', 'Alle Produkte wiederherstellen')
  ).waitFor({ timeout: 90000 });
  await screen(page, 'ready');
  assert.equal(uploads, count);
  const untouched = await readProfile(page);
  assert.deepEqual(untouched.drafts, []);
  assert.deepEqual(untouched.files, []);
  stage('commit-backup');
  await press(
    button(dialog(page), label('Restore all products', 'Alle Produkte wiederherstellen'))
  );
  await button(dialog(page), label('View products', 'Produkte anzeigen')).waitFor();
  await screen(page, 'restored');
  await press(button(dialog(page), label('View products', 'Produkte anzeigen')));
  if (stale) {
    stage('refuse-competing-restore');
    const saved = await readProfile(page);
    await press(button(dialog(stale), 'Alle Produkte wiederherstellen'));
    await expect(dialog(stale).getByRole('alert')).toContainText('Wiederherstellung gestoppt');
    assert.deepEqual(await readProfile(page), saved);
    await stale.close();
  }
  stage('confirm-restored-product-history');
  await page.reload();
  await enterAs(page, 'author', 'resume');
  if (german) await press(button(page, 'Auf Englisch wechseln'));
  await button(page, 'Back up products…').waitFor();
  const after = await readProfile(page);
  assert.equal(after.drafts.length, count);
  assert.equal(after.links.length, count);
  assert.deepEqual(after.files, before.files);
  assert.ok(!after.head && !after.previous);
  assert.ok(!after.drafts.some((d) => before.drafts.some((x) => x.id === d.id)));
  const originals = rows(before);
  for (const [index, product] of rows(after).entries()) {
    assert.equal(product.rev, 1);
    assert.equal(product.restoredFrom.sha256, set.items[index].sha256);
    const original = comparable(originals[index]);
    // The existing draft reader deliberately distinguishes restored notes
    // from original evidence. Compare all fields including each locator.
    for (const note of original.citations) note.restored = true;
    assert.deepEqual(comparable(product), original);
  }
  const proof = {
    products: count,
    language: german ? 'de' : 'en',
    screens,
    sourceNotesMarkedRestored: after.drafts.reduce((n, d) => n + d.citations.length, 0),
    files: after.files.length,
    references: after.drafts.reduce((n, d) => n + d.files.length, 0),
    historyEntries: after.drafts.reduce((n, d) => n + d.history.length, 0),
    verifiedBeforeWriting: uploads,
    sourceProfileUnchanged: true,
    wrongChecksumRefusedBeforeUpload: true,
    separateProfiles: true,
    backupBytes: backup.buffer.length,
    backupMs,
    verifiedRestoreMs: Math.round(performance.now() - checkedAt),
    ...(stale
      ? {
          otherAccountRefusedBeforeUpload: true,
          changedLastItemRefusedBeforeUpload: true,
          concurrentRestoreRefused: true,
        }
      : {}),
  };
  stage('source-unchanged');
  assert.deepEqual(await readProfile(source), before);
  return { page, proof };
}

// SPDX-License-Identifier: MPL-2.0
/** Inspect only the isolated test profile. All changes go through the product UI. */
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { expect } from '@playwright/test';
import { cfg, enterAs, press } from './studio-web-lab.mjs';

const button = (page, name) => page.getByRole('button', { name, exact: true });
const undo = (page) => button(page, 'Undo last import…');
const dialog = (page) => page.getByRole('dialog');
const digest = (data) => createHash('sha256').update(data).digest('hex');
const csv = (name, buffer) => ({ name, buffer, mimeType: 'text/csv' });

export async function readProfile(page) {
  const snapshot = await page.evaluate(async () => {
    const names = (await indexedDB.databases()).filter((db) =>
      db.name.startsWith('idta-supplier-studio-')
    );
    if (names.length !== 1) throw Error('Expected one synthetic author profile.');
    const read = (op) =>
      new Promise((ok, fail) => {
        op.onsuccess = () => ok(op.result);
        op.onerror = () => fail(op.error);
      });
    const db = await read(indexedDB.open(names[0].name));
    try {
      const tx = db.transaction(['drafts', 'attachments', 'preferences'], 'readonly');
      const preferences = tx.objectStore('preferences');
      const [drafts, files, head, previous, links] = await Promise.all([
        read(tx.objectStore('drafts').getAll()),
        read(tx.objectStore('attachments').getAll()),
        read(preferences.get('last-import')),
        read(preferences.get('pre-import-drafts')),
        read(preferences.get('attachment-links')),
      ]);
      return {
        drafts,
        files,
        head,
        previous,
        links: Array.from(links ?? []).sort(([a], [b]) => a.localeCompare(b)),
      };
    } finally {
      db.close();
    }
  });
  for (const file of snapshot.files)
    assert.equal(digest(Buffer.from(file.data, 'base64')), file.sha256);
  return snapshot;
}

async function resume(page) {
  await page.reload();
  await enterAs(page, 'author', 'resume');
  await page.getByRole('heading', { name: 'Products', exact: true }).waitFor();
}

export async function undoNewProducts(page, count, stage) {
  stage('undo-checkpoint');
  if (await dialog(page).isVisible()) await page.keyboard.press('Escape');
  await dialog(page).waitFor({ state: 'hidden' });
  const saved = await readProfile(page);
  assert.equal(saved.drafts.length, count);
  assert.equal(saved.head.rows.length, count);
  assert.equal(saved.previous.length, 0);
  assert.equal(saved.files.length, 2);
  await press(undo(page));
  await press(button(dialog(page), 'Cancel'));
  assert.deepEqual(await readProfile(page), saved);
  stage('undo-committed-import');
  await press(undo(page));
  await press(button(dialog(page), 'Undo this import'));
  await dialog(page).waitFor({ state: 'hidden' });
  await page.getByRole('button', { name: /Import a catalogue/ }).waitFor();
  await resume(page);
  await expect(undo(page)).toHaveCount(0);
  const empty = await readProfile(page);
  assert.deepEqual(empty.drafts, []);
  assert.deepEqual(empty.files, []);
  assert.deepEqual(empty.links, []);
  assert.ok(!empty.head && !empty.previous);
  return {
    removed: count,
    cancelledUndoPreservedAllRows: true,
    remainingFiles: 0,
    verifiedAfterReload: true,
  };
}

async function importRows(page, sheet, update = false) {
  const popup = dialog(page);
  if (update || sheet.name === 'another.csv') await press(button(page, 'Import data'));
  else await press(page.getByRole('button', { name: /Import a catalogue/ }));
  await popup
    .locator('input[type=file]')
    .setInputFiles(csv(sheet.name, Buffer.from(sheet.contents, 'base64')));
  await popup
    .getByRole('combobox', { name: 'Buyer request' })
    .selectOption({ label: 'Buyer A · v1.0' });
  const names = ['company-logo.svg', 'test-marking.svg'];
  const files = await Promise.all(
    names.map(async (name) => {
      const data = await readFile(resolve('frontend/public/studio-assets', name));
      return {
        name,
        mimeType: 'image/svg+xml',
        buffer: update ? Buffer.concat([data, Buffer.from('\n')]) : data,
      };
    })
  );
  await popup.locator('input[type=file][multiple]').setInputFiles(files);
  for (const name of names) await button(popup, name).waitFor();
  await press(button(popup, 'Preview rows'));
  if (update) await popup.getByRole('checkbox', { name: /Update existing draft/ }).check();
  await press(button(popup, update ? 'Update 1 · Create 1' : 'Create drafts (1)'));
  await popup.waitFor({ state: 'hidden' });
  await undo(page).waitFor();
}

export async function undoUpdates(page, stage, errors) {
  stage('create-revision-one');
  const [first, changed, third] = cfg.updateSheets;
  await importRows(page, first);
  const prior = await readProfile(page);
  assert.equal(prior.drafts.length, 1);
  assert.equal(prior.files.length, 2);
  const older = await page.context().newPage();
  older.on('pageerror', (err) => errors.push(err.name));
  await older.goto(cfg.origin + '/studio');
  await enterAs(older, 'author', 'resume');
  await press(undo(older));
  stage('update-and-add');
  await importRows(page, changed, true);
  const updated = await readProfile(page);
  assert.equal(updated.drafts.length, 2);
  assert.equal(updated.files.length, 4);
  assert.deepEqual(updated.previous, prior.drafts);
  const original = prior.drafts[0];
  const next = updated.drafts.find((d) => d.id === original.id);
  assert.equal(next.rev, original.rev + 1);
  assert.notDeepEqual(next.files, original.files);
  assert.notDeepEqual(next.environment, original.environment);
  assert.notEqual(updated.head.token, prior.head.token);
  stage('refuse-superseded-import');
  await press(button(dialog(older), 'Undo this import'));
  await older.getByText(/The import or a product changed/).waitFor();
  assert.deepEqual(await readProfile(page), updated);
  await older.close();
  stage('restore-previous-files');
  await resume(page);
  await press(undo(page));
  await press(button(dialog(page), 'Undo this import'));
  await dialog(page).waitFor({ state: 'hidden' });
  await resume(page);
  const after = await readProfile(page);
  assert.equal(after.drafts.length, 1);
  assert.deepEqual(after.files, prior.files);
  assert.deepEqual(after.links, prior.links);
  assert.ok(!after.head && !after.previous);
  const restored = after.drafts[0];
  assert.equal(restored.rev, next.rev + 1);
  assert.equal(restored.history.at(-1).action, 'Spreadsheet import undone');
  assert.deepEqual(restored, {
    ...original,
    rev: restored.rev,
    updated: restored.updated,
    history: restored.history,
  });
  await expect(undo(page)).toHaveCount(0);
  const proof = {
    unchangedOnStaleTab: true,
    addedDraftsRemoved: 1,
    revisions: [original.rev, next.rev, restored.rev],
    originalDraftRestored: true,
    originalFiles: prior.files.map((f) => f.sha256),
    restoredFiles: after.files.map((f) => f.sha256),
    physicalFileCounts: [prior.files.length, updated.files.length, after.files.length],
  };
  stage('keep-and-discard-recovery-data');
  await importRows(page, changed, true);
  const retained = await readProfile(page);
  await press(undo(page));
  await press(button(dialog(page), 'Keep products and discard undo data…'));
  await press(button(dialog(page), 'Discard undo data'));
  await dialog(page).waitFor({ state: 'hidden' });
  await resume(page);
  const kept = await readProfile(page);
  assert.deepEqual(kept.drafts, retained.drafts);
  assert.equal(kept.files.length, 2);
  assert.ok(!kept.head && !kept.previous);
  assert.deepEqual(
    kept.files.map((f) => f.sha256).sort(),
    [...new Set(kept.drafts.flatMap((d) => d.files.map((f) => f.sha256)))].sort()
  );
  stage('invalidate-undo-after-edit');
  await importRows(page, third);
  const untouched = await readProfile(page);
  assert.equal(untouched.drafts.length, 3);
  assert.equal(untouched.head.rows.length, 1);
  const stale = await page.context().newPage();
  stale.on('pageerror', (err) => errors.push(err.name));
  await stale.goto(cfg.origin + '/studio');
  await enterAs(stale, 'author', 'resume');
  await press(undo(stale));
  await press(page.getByRole('button', { name: /^P-403/ }));
  await page.getByLabel('Postal code', { exact: true }).fill('52063');
  await page.getByText('Saved on this device', { exact: true }).waitFor();
  await press(button(page, 'Products'));
  await expect(undo(page)).toHaveCount(0);
  const edited = await readProfile(page);
  assert.ok(!edited.head && !edited.previous);
  assert.equal(edited.drafts.length, 3);
  assert.deepEqual(edited.files, untouched.files);
  assert.deepEqual(edited.links, untouched.links);
  const updatedId = untouched.head.rows[0].id;
  assert.equal(edited.drafts.find((d) => d.id === updatedId).rev, 2);
  assert.deepEqual(
    edited.drafts.filter((d) => d.id !== updatedId),
    kept.drafts
  );
  await press(button(dialog(stale), 'Undo this import'));
  await stale.getByText(/The import or a product changed/).waitFor();
  await stale.close();
  await resume(page);
  await expect(undo(page)).toHaveCount(0);
  assert.deepEqual(await readProfile(page), edited);
  return {
    ...proof,
    editExpiredUndo: true,
    editSurvivedStaleUndo: true,
    keptDrafts: kept.drafts.length,
    releasedOldFiles: retained.files.length - kept.files.length,
  };
}

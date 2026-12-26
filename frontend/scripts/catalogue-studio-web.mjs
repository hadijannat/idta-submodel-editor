// SPDX-License-Identifier: MPL-2.0
/** End-to-end spreadsheet exercise for the disposable, loopback-only Studio lab. */
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { expect } from '@playwright/test';
import { recoverProducts } from './catalogue-backup.mjs';
import { undoNewProducts, undoUpdates } from './catalogue-undo.mjs';
import { browser, cfg, enterAs, labPage, press } from './studio-web-lab.mjs';

const assets = resolve('frontend/public/studio-assets');
const button = (page, name) => page.getByRole('button', { name, exact: true });
const faults = [];
let step = 'startup';
const stage = (value) => {
  step = value;
};
async function run(sheet) {
  step = 'sign-in';
  const page = await labPage((name) => faults.push(name), true);
  const { reply } = await enterAs(page, 'author');
  assert.deepEqual((await reply.json()).roles, ['author']);
  await page.getByRole('heading', { name: 'Products', exact: true }).waitFor();
  const dialog = page.getByRole('dialog');
  const started = performance.now();
  step = 'open-import';
  await press(page.getByRole('button', { name: /Import a catalogue/ }));
  step = 'select-sheet';
  await dialog.locator('input[type=file]').setInputFiles({
    name: sheet.name,
    buffer: Buffer.from(sheet.contents, 'base64'),
    mimeType: sheet.name.endsWith('csv')
      ? 'text/csv'
      : 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  });
  step = 'select-buyer';
  await dialog
    .getByRole('combobox', { name: 'Buyer request' })
    .selectOption({ label: 'Buyer A · v1.0' });
  step = 'add-files';
  const names = ['company-logo.svg', 'test-marking.svg'];
  await dialog
    .locator('input[type=file][multiple]')
    .setInputFiles(names.map((name) => resolve(assets, name)));
  for (const name of names) await button(dialog, name).waitFor();
  step = 'preview';
  await press(button(dialog, 'Preview rows'));
  const save = button(dialog, 'Create drafts (' + sheet.rows + ')');
  await save.waitFor();
  const previewMs = Math.round(performance.now() - started);
  step = 'persist';
  await press(save);
  await dialog.waitFor({ state: 'hidden' });
  await button(page, 'Check catalogue').waitFor();
  const savedMs = Math.round(performance.now() - started);
  step = 'cancel-new-preview';
  await press(button(page, 'Import data'));
  await dialog.locator('input[type=file]').setInputFiles({
    name: 'discard.csv',
    buffer: Buffer.from('unit,serial_number\nDiscarded,DISCARD-01\n'),
    mimeType: 'text/csv',
  });
  await press(button(dialog, 'Preview rows'));
  await button(dialog, 'Create drafts (1)').waitFor();
  await press(button(dialog, 'Cancel'));
  await dialog.waitFor({ state: 'hidden' });
  step = 'reopen';
  await page.reload();
  await enterAs(page, 'author', 'resume');
  await expect(
    page.getByText(sheet.rows + ' of ' + sheet.rows + ' products', { exact: true })
  ).toBeVisible();
  const recovered = await recoverProducts(page, sheet.rows, stage, faults);
  const restored = recovered.page;
  await press(button(restored, 'Check catalogue'));
  step = 'selection';
  const batch = restored.getByRole('dialog');
  await expect(batch.getByText(sheet.rows + ' selected', { exact: true })).toBeVisible();
  step = 'batch';
  const begin = performance.now();
  await press(button(batch, 'Run checks'));
  const download = button(batch, 'Download ZIP');
  await download.waitFor({ timeout: 90000 });
  const reviewMs = Math.round(performance.now() - begin);
  step = 'download';
  const [file] = await Promise.all([restored.waitForEvent('download'), press(download)]);
  assert.equal(file.suggestedFilename(), 'supplier-catalogue.zip');
  const archive = await readFile(await file.path());
  await restored.context().close();
  const undo = await undoNewProducts(page, sheet.rows, stage);
  const updates = sheet.rows === 100 ? await undoUpdates(page, stage, faults) : undefined;
  assert.deepEqual(faults, []);
  await page.context().close();
  return {
    name: sheet.name,
    previewMs,
    savedMs,
    reviewMs,
    cancelledPreviewDiscarded: true,
    recovery: recovered.proof,
    undo,
    updates,
    archive: archive.toString('base64'),
  };
}

try {
  const cases = [];
  for (const sheet of cfg.sheets) cases.push(await run(sheet));
  process.stdout.write(JSON.stringify({ browser: browser.version(), cases }));
} catch (error) {
  // Avoid OAuth redirect URLs and browser diagnostics in the saved result.
  process.stderr.write(
    'Catalogue exercise failed at ' +
      step +
      (error?.name === 'TimeoutError' ? ' (timeout)' : '') +
      '\n'
  );
  process.exitCode = 1;
} finally {
  await browser.close();
}

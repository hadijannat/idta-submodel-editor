// SPDX-License-Identifier: MPL-2.0
/** Keep one real signed-in draft open through an identity service interruption. */
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { buffer } from 'node:stream/consumers';
import { expect } from '@playwright/test';
import { browser, cfg, enterAs, labPage, receive } from './studio-web-lab.mjs';

const witness = [];
const errors = [];
const fresh = () => labPage((name) => errors.push(name), false, witness);
const hash = (data) => createHash('sha256').update(data).digest('hex');
const button = (page, name) => page.getByRole('button', { name, exact: true });
const trigger = (page) => page.getByRole('banner').getByRole('button', { name: /^Review/ });

async function notify(event, next) {
  process.stdout.write(JSON.stringify({ event }) + '\n');
  assert.equal((await receive()).event, next);
}

async function download(page, name) {
  const [file] = await Promise.all([page.waitForEvent('download'), button(page, name).click()]);
  return buffer(await file.createReadStream());
}

async function closeDialog(page) {
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).toHaveCount(0);
}

async function backup(page) {
  await button(page, 'History').click();
  const data = await download(page, 'Back up draft');
  assert.equal(JSON.parse(data).files.length, 2);
  await closeDialog(page);
  return hash(data);
}

async function review(page, click, status) {
  const [response] = await Promise.all([
    page.waitForResponse(
      (response) =>
        response.url() === cfg.origin + '/api/studio/review' &&
        response.request().method() === 'POST'
    ),
    click.click(),
  ]);
  assert.equal(response.status(), status);
  if (status === 503) {
    await button(page, 'Try again').waitFor();
    await expect(button(page, 'Download AASX')).toHaveCount(0);
    await expect(button(page, 'Save report')).toHaveCount(0);
    await expect(page.getByText('Ready to download', { exact: true })).toHaveCount(0);
    return;
  }
  await page.getByText('Ready to download', { exact: true }).waitFor();
  const receipt = JSON.parse((await download(page, 'Save report')).toString());
  assert.equal(receipt.report.reader.status, 'passed');
  assert.equal(receipt.report.reader.attachments, 2);
  assert.match(receipt.report.sha256, /^[a-f0-9]{64}$/);
  return receipt.report.sha256;
}

try {
  const refused = await fresh();
  assert.equal((await enterAs(refused, 'denied')).reply.status(), 403);
  await refused.context().close();
  const page = await fresh();
  assert.equal((await enterAs(page, 'author')).reply.status(), 200);
  await button(page, 'Open example').click();
  await button(page, 'Use 52062').click();
  await page.getByText('Saved on this device', { exact: true }).waitFor();
  const original = await backup(page);
  const product = await review(page, trigger(page), 200);
  await closeDialog(page);
  await notify('baseline', 'disconnected');
  // The verifier can still use the cached keys for a limited time.
  assert.equal(await review(page, trigger(page), 200), product);
  await closeDialog(page);
  await notify('cached', 'unavailable');
  await review(page, trigger(page), 503);
  await closeDialog(page);
  assert.equal(await backup(page), original);
  await review(page, trigger(page), 503);
  await notify('blocked', 'restored');
  assert.equal(await review(page, button(page, 'Try again'), 200), product);
  assert.equal(hash(await download(page, 'Download AASX')), product);
  await page.getByText('Saved on this device', { exact: true }).waitFor();
  await page.context().close();
  assert.deepEqual(errors, []);
  process.stdout.write(
    JSON.stringify({
      browser: browser.version(),
      witness,
      productSha256: product,
      backupSha256: original,
      unchangedDraft: true,
      downloadsWithheld: true,
      sameTabRetry: true,
    }) + '\n'
  );
} finally {
  await browser.close();
}

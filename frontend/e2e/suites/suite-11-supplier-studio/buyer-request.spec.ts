import { createHash } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { expect, test, type Page } from '@playwright/test';
import type { BuyerRequest } from '../../../src/studio/types';
import { button, dialog, download, review, reviewTrigger, saved } from './studio-helpers';

async function pump(): Promise<BuyerRequest> {
  return JSON.parse(
    await readFile(
      new URL('../../../../docs/features/pump-v2.request.json', import.meta.url),
      'utf8'
    )
  );
}
async function load(page: Page, request: BuyerRequest) {
  await dialog(page)
    .locator('input[type=file]')
    .setInputFiles({
      name: 'buyer.request.json',
      mimeType: 'application/json',
      buffer: Buffer.from(JSON.stringify(request)),
    });
  await expect(dialog(page).getByRole('heading', { name: request.name })).toBeVisible();
}

test('fulfils a multilingual v2 request and rechecks the exact request in a fresh browser', async ({
  page,
  browser,
}) => {
  const request = await pump();
  await page.goto('/studio');
  await button(page, 'Open example').click();
  await button(page, 'Use 52062').click();
  await saved(page);
  await button(page, 'Buyer requirements').click();
  await load(page, request);
  const checklist = page.getByRole('region', { name: 'Request checklist' });
  await expect(checklist.getByRole('listitem')).toHaveCount(5);
  await expect(checklist).toContainText('German name used on the data sheet');
  const portable = await download(page, 'Save request');
  expect(JSON.parse(portable.toString())).toEqual(request);
  await button(page, 'Apply request').click();
  await saved(page);
  await page.reload();
  const first = await review(page);
  expect(first.report.ready).toBe(false);
  expect(first.report.buyer).toEqual(request);
  await expect(button(page, 'Buyer ZIP')).toHaveCount(0);
  await page.getByLabel('Unmet only').check();
  await expect(checklist.getByRole('listitem')).toHaveCount(2);
  await checklist
    .getByRole('listitem')
    .filter({ hasText: 'TypeNameOfProduct' })
    .getByRole('button', { name: 'Go to field' })
    .click();
  const german = page.getByLabel('Product name · DE', { exact: true });
  await expect(german).toBeFocused();
  await german.fill('Kreiselpumpe');
  await saved(page);
  const checked = await review(page);
  expect(checked.report.buyerSha256).toBe(createHash('sha256').update(portable).digest('hex'));
  expect(checked.report.requirements?.[0].rules.map((r) => r.passed)).toEqual([
    true,
    true,
    true,
    true,
    false,
  ]);
  expect(checked.report.ready).toBe(true);
  await expect(dialog(page)).toContainText('Ready with warnings');
  await expect(checklist).toContainText('4/5');
  const archive = await download(page, 'Buyer ZIP');
  const recipient = await browser.newPage();
  try {
    await recipient.goto(new URL('/studio', page.url()).href);
    await button(recipient, 'Open file').click();
    await dialog(recipient)
      .locator('input[type=file]')
      .setInputFiles({ name: 'delivery.zip', mimeType: 'application/zip', buffer: archive });
    await expect(recipient.getByRole('region', { name: 'Request checklist' })).toContainText(
      'Pump procurement'
    );
    const apply = recipient.getByRole('checkbox', { name: /Apply the enclosed request/ });
    await expect(apply).not.toBeChecked();
    await apply.check();
    await button(recipient, 'Open as new draft').click();
    await saved(recipient);
    const reopened = await review(recipient);
    expect(reopened.report.ready).toBe(true);
    expect(reopened.report.sha256).toBe(checked.report.sha256);
    expect(reopened.report.buyerSha256).toBe(checked.report.buyerSha256);
    expect(reopened.report.requirements).toEqual(checked.report.requirements);
    await dialog(recipient).getByRole('button', { name: 'Go to field' }).click();
    await expect(recipient.getByLabel('Manufacturer name · FR', { exact: true })).toBeFocused();
  } finally {
    await recipient.close();
  }
});

test('redirection selects the exact published guide and never reuses a saved version for altered rules', async ({
  page,
}) => {
  const buyer = await pump();
  const guide = '02010@1.0.3';
  const release = JSON.parse(
    await readFile(new URL('../../../src/studio/clientRelease.json', import.meta.url), 'utf8')
  );
  buyer.guides.unshift({
    guide,
    version: '1.0.3',
    releaseHash: release.buyerReleases[guide],
    rules: [],
  });
  await page.goto('/studio');
  await page.getByRole('button', { name: /^Respond to a request/ }).click();
  await load(page, buyer);
  await button(page, 'Choose product').click();
  await expect(dialog(page).getByRole('button', { name: /IDTA 02010 · v1\.0\.3/ })).toHaveAttribute(
    'aria-pressed',
    'true'
  );
  await button(page, 'Close').click();
  await button(page, 'Open example').click();
  await button(page, 'Buyer requirements').click();
  const different = structuredClone(buyer);
  different.guides[1].rules[0].severity = 'recommended';
  await load(page, different);
  await button(page, 'Apply request').click();
  await expect(dialog(page)).toContainText('Use a new buyer name or version');
  await dialog(page)
    .getByRole('combobox', { name: 'Request', exact: true })
    .selectOption({ label: 'Pump procurement · v2.1' });
  await button(page, 'Apply request').click();
  await reviewTrigger(page).click();
  await dialog(page).getByRole('button', { name: 'Add guide' }).click();
  await expect(dialog(page).getByRole('button', { name: /IDTA 02010 · v1\.0\.3/ })).toHaveAttribute(
    'aria-pressed',
    'true'
  );
});

test('keeps German request details usable at phone width, including long supplier notes', async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 780 });
  await page.goto('/studio');
  await button(page, 'Switch to German').click();
  const open = page.getByRole('button', { name: /^Anfrage bearbeiten/ });
  await open.focus();
  await page.keyboard.press('Enter');
  const sample = await pump();
  sample.guides[0].rules[0].note = 'Bauteil_' + 'X'.repeat(260);
  await load(page, sample);
  await expect(dialog(page)).toContainText('Pflichtregeln');
  await expect(dialog(page)).toContainText(sample.guides[0].rules[0].note);
  const original = await download(page, 'Anfrage herunterladen');
  const stale = structuredClone(sample);
  stale.guides[0].releaseHash = '0'.repeat(64);
  await dialog(page)
    .locator('input[type=file]')
    .setInputFiles({
      name: 'rejected.request.json',
      mimeType: 'application/json',
      buffer: Buffer.from(JSON.stringify(stale)),
    });
  await expect(dialog(page).getByRole('alert')).toContainText('Version und Prüfsumme prüfen');
  await expect(button(page, 'Anfrage herunterladen')).toBeDisabled();
  await button(page, 'Bisherige Auswahl behalten').click();
  expect((await download(page, 'Anfrage herunterladen')).equals(original)).toBe(true);
  expect(await dialog(page).evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(
    1
  );
  await page.keyboard.press('Escape');
  await expect(open).toBeFocused();
});

test('preserves the version 3 attachment store and refuses old clients access to v2 rules', async ({
  page,
}) => {
  await page.goto('/studio-assets/mark.svg');
  await page.evaluate(async () => {
    const make = indexedDB.open('idta-supplier-studio', 3);
    await new Promise<void>((resolve, reject) => {
      make.onupgradeneeded = () => {
        const items = make.result.createObjectStore('drafts', { keyPath: 'id' });
        items.createIndex('revision', ['id', 'rev']);
        items.put({
          id: 'motor',
          rev: 3,
          label: 'Motor 48',
          updated: 1,
          buyer: null,
          format: 'aasx-json',
          target: '3.1',
          environment: {},
          files: [
            {
              path: '/aasx/files/sample.bin',
              size: 1,
              media: 'application/octet-stream',
              role: 'file',
              sha256: 'legacy',
            },
          ],
          citations: [],
          history: [],
        });
        make.result
          .createObjectStore('preferences')
          .put(
            {
              locale: 'de',
              buyers: [],
              mappings: [
                { name: 'Motoren', columns: ['Hersteller'], mapping: { ManufacturerName: 0 } },
              ],
            },
            'current'
          );
        make.result
          .createObjectStore('attachments', { keyPath: 'sha256' })
          .put({ sha256: 'legacy', data: 'AA==' });
      };
      make.onsuccess = () => {
        make.result.close();
        resolve();
      };
      make.onerror = () => reject(make.error);
    });
  });
  await page.goto('/studio');
  await expect(page.getByRole('heading', { name: 'Produkte' })).toBeVisible();
  await expect(page.getByText('Motor 48', { exact: true }).first()).toBeVisible();
  const state = await page.evaluate(async () => {
    const read = <T>(q: IDBRequest<T>) =>
      new Promise<T>((resolve, reject) => {
        q.onsuccess = () => resolve(q.result);
        q.onerror = () => reject(q.error);
      });
    const db = await read(indexedDB.open('idta-supplier-studio'));
    try {
      const motor = await read(db.transaction('drafts').objectStore('drafts').get('motor'));
      const prefs = await read(
        db.transaction('preferences').objectStore('preferences').get('current')
      );
      const file = await read(
        db.transaction('attachments').objectStore('attachments').get(motor.files[0].sha256)
      );
      const legacy = await read(indexedDB.open('idta-supplier-studio', 3)).then(
        () => 'opened',
        (e) => e.name
      );
      return {
        data: file.data,
        version: db.version,
        legacy,
        rev: motor.rev,
        mappings: prefs.mappings,
      };
    } finally {
      db.close();
    }
  });
  expect(state).toEqual({
    data: 'AA==',
    version: 4,
    legacy: 'VersionError',
    rev: 3,
    mappings: [{ name: 'Motoren', columns: ['Hersteller'], mapping: { ManufacturerName: 0 } }],
  });
});

test('a rejected request cannot leave a previous selection ready to apply', async ({ page }) => {
  await page.goto('/studio');
  await page.getByRole('button', { name: /^Respond to a request/ }).click();
  const input = dialog(page).locator('input[type=file]');
  const buyer = await pump();
  buyer.guides[0].releaseHash = '0'.repeat(64);
  await input.setInputFiles({
    name: 'invalid.request.json',
    mimeType: 'application/json',
    buffer: Buffer.from(JSON.stringify(buyer)),
  });
  await expect(dialog(page)).toContainText('does not match an installed release');
  await expect(button(page, 'Choose product')).toBeDisabled();
  await expect(button(page, 'Save request')).toBeDisabled();
  await load(page, await pump());
  await expect(button(page, 'Choose product')).toBeEnabled();
});

test('keeps unsaved legacy edits when a supplier declines a rejected replacement', async ({
  page,
}) => {
  await page.goto('/studio');
  await page.getByRole('button', { name: /^Respond to a request/ }).click();
  await button(page, 'Customize').click();
  const languages = page.getByLabel('Product name languages', { exact: true });
  await languages.fill('en, de-DE, fr');
  await dialog(page)
    .locator('input[type=file]')
    .setInputFiles({
      name: 'rejected.request.json',
      mimeType: 'application/json',
      buffer: Buffer.from('{}'),
    });
  const keep = button(page, 'Keep previous selection');
  await expect(keep).toBeVisible();
  await expect(button(page, 'Save request')).toBeDisabled();
  await keep.click();
  await expect(keep).toHaveCount(0);
  await expect(languages).toHaveValue('en, de-DE, fr');
  const request = JSON.parse((await download(page, 'Save request')).toString());
  expect(request.languages).toEqual(['en', 'de-DE', 'fr']);
  expect(request.schemaVersion).toBe(1);
});

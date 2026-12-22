// SPDX-License-Identifier: MPL-2.0
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import { expect, test } from '@playwright/test';
import { button, dialog, download, review } from './studio-helpers';

const fixtures = path.resolve(process.cwd(), '..', 'backend/tests/fixtures');
const type = 'urn:uuid:5f2c1a34-9b0e-4d57-8a61-0c3d7e9f4b20'; // fictional

test('turns a checked pump into a Catena-X part type once a person names its type', async ({
  page,
}) => {
  await page.goto('/studio');
  await button(page, 'Open file').click();
  await dialog(page)
    .locator('input[type=file]')
    .setInputFiles(path.join(fixtures, 'p402/five-json.aasx'));
  await button(page, 'Open as new draft').click();

  await review(page);
  const box = dialog(page).locator('details.changes', { hasText: 'CX-0126' });
  await box.getByText('Catena-X part type', { exact: true }).click();
  await expect(box.getByText('Missing. Add it under Identifiers.')).toBeVisible();
  await expect(button(page, 'Download part type')).toBeDisabled();
  await dialog(page).getByRole('button', { name: 'Close' }).click();

  await page
    .getByRole('navigation', { name: 'Editing sections' })
    .getByRole('button', { name: /^Identifiers/ })
    .click();
  await page.getByLabel('Product type ID', { exact: true }).fill(type);

  const { report } = await review(page);
  await box.getByText('Catena-X part type', { exact: true }).press('Enter');
  await expect(box.getByText(type)).toBeVisible();
  const mapping = JSON.parse((await download(page, 'Save mapping')).toString());
  expect(mapping.sha256).toBe(report.sha256); // from the very file that was checked
  await expect(
    box.getByText(mapping.notCarried.length + ' values of the product are left out')
  ).toBeVisible();
  expect(mapping.notCarried.length).toBeGreaterThan(20);

  const payload = JSON.parse((await download(page, 'Download part type')).toString());
  expect(payload.globalAssetId).toBe(type);
  const schema = JSON.parse(
    await readFile(path.join(fixtures, 'part-type/PartType-schema.json'), 'utf8')
  );
  expect(Object.keys(payload).sort()).toEqual([...schema.required].sort());
});

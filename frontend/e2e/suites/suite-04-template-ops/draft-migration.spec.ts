// SPDX-License-Identifier: MPL-2.0
import { expect, test, type Page } from '@playwright/test';

const source = '/?template=Digital+Battery+Passport~1_Digital+Nameplate&status=published&version=1.0';
const declaration = (page: Page, index: number) =>
  page.locator(`input[name="elements.EUDeclarationOfConformity.items.${index}.value"]`);

async function preview(page: Page) {
  await page.goto(source);
  await expect(page.locator('.template-source .template-version')).toHaveText('v1.0');
  await page.getByRole('button', { name: /Fill Required Fields/i }).first().click();
  await declaration(page, 0).fill('EU-DRAFT-A');
  await page.locator('.aas-list[data-id-short="EUDeclarationOfConformity"]')
    .getByRole('button', { name: 'Add item' }).click();
  await declaration(page, 1).fill('EU-DRAFT-B');
  await page.locator('input[name="elements.ResultsOfTestReportsProvingCompliance.items.0.value"]')
    .fill('REPORT-TEST-1');
  await page.getByRole('button', { name: /Template Operations/ }).click();
  await page.getByRole('button', { name: 'Migrate Artifacts' }).click();
  await page.getByText('Current Form Data').click();
  await page.getByText('v1.0.1', { exact: true }).click();
  const response = page.waitForResponse('**/api/template-ops/migrate-form');
  await page.getByRole('button', { name: 'Compute Migration' }).click();
  const result = await (await response).json();
  expect(result.can_apply, JSON.stringify(result.warnings)).toBe(true);
  await expect(page.getByRole('button', { name: 'Apply Migration' })).toBeDisabled();
  await page.locator('.migration-check').getByRole('checkbox').check();
}

test('reopens both declaration IDs on the new release and restores the original revision', async ({ page }) => {
  await preview(page);
  await expect(page.getByText(/The inherited Template ID will change/)).toBeVisible();
  const download = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Download migration report' }).click();
  const report = await (await download).createReadStream();
  let body = '';
  for await (const chunk of report) body += chunk;
  expect(JSON.parse(body).target_verified).toBe(true);
  expect(body).toContain('EUDeclarationOfConformity[1]');
  expect(body).not.toContain('EU-DRAFT-A');
  await page.getByRole('button', { name: 'Apply Migration' }).click();
  await expect(page.locator('.submodel-template-id .template-version')).toHaveText('v1.0.1');
  await expect(declaration(page, 0)).toHaveValue('EU-DRAFT-A');
  await expect(declaration(page, 1)).toHaveValue('EU-DRAFT-B');
  await page.getByRole('button', { name: /Configure Instance/ }).first().click();
  await expect(page.locator('input[name="metadata.administration.templateId"]'))
    .toHaveValue('https://admin-shell.io/idta-02035-1');
  await page.getByRole('button', { name: /Fill Required Fields/i }).first().click();
  await declaration(page, 0).fill('TARGET-ONLY');
  await page.getByText(/Saved migration drafts/).click();
  await page.getByRole('button', { name: 'Restore v1.0', exact: true }).click();
  await expect(page.locator('.submodel-template-id .template-version')).toHaveText('v1.0');
  await expect(declaration(page, 0)).toHaveValue('EU-DRAFT-A');
  await expect(declaration(page, 1)).toHaveValue('EU-DRAFT-B');
  await page.reload();
  await page.getByText(/Saved migration drafts/).click();
  await page.getByRole('button', { name: 'Restore v1.0.1', exact: true }).first().click();
  await expect(page.locator('.template-source .template-version')).toHaveText('v1.0.1');
  await page.getByRole('button', { name: /Fill Required Fields/i }).first().click();
  await expect(declaration(page, 0)).toHaveValue('TARGET-ONLY');
});

test('refuses a stale release before switching the draft', async ({ page }) => {
  await preview(page);
  await page.route('**/api/editor/templates/*/schema*', async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...await response.json(), templateSha256: '0'.repeat(64) } });
  });
  await page.getByRole('button', { name: 'Apply Migration' }).click();
  await expect(page.getByText(/The target release changed/)).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.locator('.submodel-template-id .template-version')).toHaveText('v1.0');
  await expect(declaration(page, 1)).toHaveValue('EU-DRAFT-B');
});

test('closing a pending migration leaves subsequent edits on the old release', async ({ page }) => {
  await preview(page);
  let release!: () => void;
  const held = new Promise<void>((resolve) => { release = resolve; });
  const url = '**/api/editor/templates/*/schema*';
  await page.route(url, async (route) => {
    await held;
    await route.continue();
  });
  const requested = page.waitForRequest(url);
  await page.getByRole('button', { name: 'Apply Migration' }).click();
  await requested;
  await page.keyboard.press('Escape');
  await declaration(page, 0).fill('EDIT-AFTER-CLOSE');
  const response = page.waitForResponse(url);
  release();
  await (await response).finished();
  await page.getByRole('button', { name: /Configure Instance/ }).first().click();
  await expect(page.locator('.template-source .template-version')).toHaveText('v1.0');
  await page.getByRole('button', { name: /Fill Required Fields/i }).first().click();
  await expect(declaration(page, 0)).toHaveValue('EDIT-AFTER-CLOSE');
  await expect(page.getByText(/Saved migration drafts/)).toHaveCount(0);
});

test('keeps new files through a Technical Data patch, rollback and export', async ({ page }) => {
  const logo = {
    name: 'supplier-private.png',
    mimeType: 'image/png',
    buffer: Buffer.from(
      'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=',
      'base64'
    ),
  };
  const button = (name: string) => page.getByRole('button', { name, exact: true });
  const input = (path: string) => page.locator(`[name="elements.${path}.value"]`);
  const info = 'GeneralInformation.elements.';
  const compute = async () => {
    await page.getByRole('button', { name: /Template Operations/ }).click();
    await button('Migrate Artifacts').click();
    await page.getByText('Current Form Data').click();
    await page.getByText('v2.0.4', { exact: true }).click();
    await expect(page.getByText(/Computing the preview sends/)).toBeVisible();
    const response = page.waitForResponse('**/api/template-ops/migrate-form');
    await button('Compute Migration').click();
    return response;
  };

  await page.goto('/?template=Technical_Data&status=published&version=2.0.3');
  await page.getByRole('button', { name: /Fill Required Fields/i }).first().click();
  await input(info + 'ManufacturerName').fill('Example');
  await input(info + 'ManufacturerArticleNumber').fill('P-402');
  await input(info + 'ManufacturerOrderCode').fill('O-432');
  await page.locator(`[name="elements.${info}ManufacturerProductDesignation.value.en"]`).fill('Pump');
  await page.getByLabel('Attach a file for Company logo').setInputFiles(logo);
  const incomplete = await (await compute()).json();
  expect(incomplete.can_apply).toBe(false);
  expect(incomplete.migrated_form_data).toBeNull();
  expect(incomplete.verified_attachments).toEqual([]);
  expect(incomplete.warnings.join(' ')).toContain('FurtherInformation.ValidDate');
  await page.keyboard.press('Escape');
  await expect(page.getByText(logo.name, { exact: true })).toBeVisible();

  const images = page.locator('[data-id-short="ProductImages"]').first();
  await images.getByText('Product image', { exact: true }).click();
  await images.locator('input[type="file"]').first().setInputFiles({ ...logo, name: 'product.png' });
  for (const [field, value] of Object.entries({
    ClassificationSystem: 'Internal', ProductClassId: '07', ProductClassCodedName: 'Pumps',
  })) {
    await input('ProductClassifications.items.0.elements.' + field).fill(value);
  }
  await input('FurtherInformation.elements.ValidDate').fill('2026-12-24');
  const response = await compute();
  const result = await response.json();
  expect(result.can_apply, JSON.stringify(result.warnings)).toBe(true);
  const sent = response.request().postDataJSON();
  expect(sent.attachments).toHaveLength(2);
  expect(sent.form_data).not.toHaveProperty('attachments');
  expect(JSON.stringify(sent)).not.toContain(logo.name);
  expect(result.verified_attachments).toEqual(sent.attachments.map(
    ({ path, sha256, contentType }: Record<string, string>) => ({ path, sha256, contentType })
  ));
  expect(JSON.stringify(result)).not.toContain(logo.buffer.toString('base64'));
  await page.locator('.migration-check').getByRole('checkbox').check();
  await button('Apply Migration').click();
  const version = page.locator('.submodel-template-id .template-version');
  await expect(version).toHaveText('v2.0.4');
  await expect(page.getByText(logo.name, { exact: true })).toBeVisible();
  await page.getByText(/Saved migration drafts/).click();
  await page.getByText('Review v2.0.3 → v2.0.4', { exact: true }).first().click();
  await expect(page.locator('.migration-history')).toContainText(result.verified_attachments[0].sha256);
  await button('Restore v2.0.3').first().click();
  await expect(version).toHaveText('v2.0.3');
  await expect(page.getByText(logo.name, { exact: true })).toBeVisible();
  const exported = page.waitForResponse(/\/api\/export\/Technical_Data\?/);
  const download = page.waitForEvent('download');
  await button('Export AASX').click();
  const responseAfterRollback = await exported;
  expect(responseAfterRollback.ok()).toBe(true);
  expect(responseAfterRollback.request().postDataJSON().attachments).toEqual(sent.attachments);
  expect(await (await download).failure()).toBeNull();
});

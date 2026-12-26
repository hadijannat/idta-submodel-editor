// SPDX-License-Identifier: MPL-2.0
import { buffer } from 'node:stream/consumers';
import { expect, test, type Page } from '@playwright/test';

const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true });
const selectDecision = (page: Page) => page.getByLabel('Check a saved decision');

async function preview(page: Page, version: string) {
  await page.getByRole('button', { name: /Template Operations/ }).click();
  await button(page, 'Migrate Artifacts').click();
  await page.getByText('Current Form Data').click();
  await page.getByText('v' + version, { exact: true }).click();
  const response = page.waitForResponse('**/api/template-ops/migrate-form');
  await button(page, 'Compute Migration').click();
  const result = await (await response).json();
  expect(result.can_apply).toBe(false);
  expect(result.migrated_form_data).toBeNull();
  expect(result.review.sha256).toMatch(/^[a-f0-9]{64}$/);
  await expect(button(page, 'Apply Migration')).toBeDisabled();
  await expect(page.getByRole('heading', { name: 'Record a decision' })).toBeVisible();
  return result.review;
}

test('recorded decisions cover every issue and leave the original draft and files intact', async ({
  page,
}) => {
  const logo = {
    name: 'fixture-logo.png',
    mimeType: 'image/png',
    buffer: Buffer.from(
      'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=',
      'base64'
    ),
  };
  const sent: string[] = [];
  page.on('request', (request) => {
    if (request.method() === 'POST') sent.push(request.postData() || '');
  });
  await page.goto('/?template=Technical_Data&status=published&version=2.0.1');
  await page
    .getByRole('button', { name: /Fill Required Fields/i })
    .first()
    .click();
  const name = page.locator('[name="elements.GeneralInformation.elements.ManufacturerName.value"]');
  await name.fill('Reserved Test Name');
  await page.getByLabel('Attach a file for Company logo').setInputFiles(logo);
  const review = await preview(page, '2.0.2');
  expect(review.selected_file_sha256s).toHaveLength(1);
  const save = button(page, 'Download decision');
  const action = page.getByRole('combobox', { name: /Action for group/ });
  await expect(action).toHaveCount(review.groups.length);
  expect(review.groups.length).toBeGreaterThan(1);
  const dimensions = page.viewportSize()!;
  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 480 });
    const panel = page.locator('.template-ops-panel');
    await expect
      .poll(() =>
        panel.evaluate((container) =>
          [container, ...container.querySelectorAll<HTMLElement>('*')]
            .filter(
              (el) =>
                el.clientWidth &&
                !['INPUT', 'SELECT'].includes(el.tagName) &&
                el.scrollWidth > el.clientWidth + 2
            )
            .map((el) => el.className)
        )
      )
      .toEqual([]);
  }
  await page.setViewportSize(dimensions);
  await page.getByLabel('Decision reference').fill('REV-2147');
  for (let i = 0; i < review.groups.length; i++) {
    await expect(save).toBeDisabled();
    await action.nth(i).selectOption(i ? 'refer' : 'retain');
  }
  await expect(save).toBeEnabled();
  const [file] = await Promise.all([page.waitForEvent('download'), save.click()]);
  const raw = await buffer(await file.createReadStream());
  const text = raw.toString();
  const decision = JSON.parse(text);
  expect(decision).toMatchObject({
    applied: false,
    state: 'held',
    reference: 'REV-2147',
    previewSha256: review.sha256,
    selectedFileSha256s: review.selected_file_sha256s,
  });
  expect(decision.decisions).toHaveLength(review.groups.length);
  expect(text).not.toContain('Reserved Test Name');
  expect(text).not.toContain(logo.name);
  expect(text).not.toContain(logo.buffer.toString('base64'));
  const original = { name: file.suggestedFilename(), mimeType: 'application/json', buffer: raw };
  await selectDecision(page).setInputFiles(original);
  await expect(page.getByText(/Record matches this held draft/)).toBeVisible();
  await expect(page.getByText('Checked record · REV-2147')).toBeVisible();
  await selectDecision(page).setInputFiles({
    ...original,
    buffer: Buffer.from(text.replace('retain', 'reenter')),
  });
  await expect(page.getByText(/record is damaged/i)).toBeVisible();
  await expect(page.getByText('Checked record · REV-2147')).toHaveCount(0);
  await expect(button(page, 'Apply Migration')).toBeDisabled();
  await page.keyboard.press('Escape');
  await expect(name).toHaveValue('Reserved Test Name');
  await expect(page.getByText(logo.name, { exact: true })).toBeVisible();
  await name.fill('Other Example');
  const updated = await preview(page, '2.0.2');
  expect(updated.sha256).not.toBe(review.sha256);
  await selectDecision(page).setInputFiles(original);
  await expect(page.getByText(/record is damaged/i)).toBeVisible();
  await expect(button(page, 'Apply Migration')).toBeDisabled();
  await page.keyboard.press('Escape');
  await expect(name).toHaveValue('Other Example');
  await expect(page.getByText(/Saved migration drafts/)).toHaveCount(0);
  expect(sent.join('')).not.toContain('REV-2147');
  expect(sent.join('')).not.toContain(decision.recordSha256);
});

for (const [family, original, target] of [
  ['Technical_Data', '1.2.1', '2.0.4'],
  ['Carbon Footprint', '0.9', '1.0.3'],
]) {
  test(
    'compare a deprecated ' + family + ' draft with the published major release',
    async ({ page }) => {
      await page.goto(
        '/?template=' + encodeURIComponent(family) + '&status=deprecated&version=' + original
      );
      await page
        .getByRole('button', { name: /Fill Required Fields/i })
        .first()
        .click();
      const review = await preview(page, target);
      await page.getByLabel('Decision reference').fill('QUAL-190');
      const actions = page.getByRole('combobox', { name: /Action for group/ });
      for (let i = 0; i < review.groups.length; i++) await actions.nth(i).selectOption('reenter');
      let downloads = 0;
      page.on('download', () => downloads++);
      await page.route('**/api/template-ops/migrate-form', async (route) => {
        const response = await route.fetch();
        const body = await response.json();
        await route.fulfill({ response, json: { ...body, target_sha256: '0'.repeat(64) } });
      });
      await button(page, 'Download decision').click();
      await expect(page.getByText(/releases, attachments or findings changed/)).toBeVisible();
      await expect(button(page, 'Apply Migration')).toBeDisabled();
      await page.keyboard.press('Escape');
      await expect(page.locator('.submodel-template-id .template-version')).toHaveText(
        'v' + original
      );
      expect(downloads).toBe(0);
    }
  );
}

import { expect, test, type Page } from '@playwright/test';
import type { Element, Report } from '../../../src/studio/types';

const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true });
const field = (page: Page, id: string) => page.locator('[data-field="' + id + '"]');
const submit = (page: Page) => button(page, 'Create product');
const start = async (page: Page, query: string, type = false) => {
  await page.goto('/studio');
  await button(page, 'New product').click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel('Product label').fill('Flow sensor FS-200');
  if (type) await dialog.getByRole('searchbox').pressSequentially(query, { delay: 100 });
  else await dialog.getByRole('searchbox').fill(query);
  await expect(dialog.locator('.templateChoices .choice[aria-pressed=true]')).toContainText(query);
};
const saved = (page: Page) =>
  expect(page.getByText('Saved on this device', { exact: true })).toBeVisible();
async function review(page: Page) {
  const [response] = await Promise.all([
    page.waitForResponse(
      (r) => r.url().endsWith('/api/studio/review') && r.request().method() === 'POST'
    ),
    page
      .getByRole('banner')
      .getByRole('button', { name: /^Review(?: package)?$/ })
      .click(),
  ]);
  expect(response.ok()).toBe(true);
  return {
    report: (await response.json()) as Report,
    sm: response.request().postDataJSON().environment.submodels[0] as Element,
  };
}

test('loads only the selected guide, retries a corrupt plan and verifies the saved measurement', async ({
  page,
}) => {
  const downloaded: string[] = [];
  let corrupt = true;
  await page.route('**/api/studio/guides/*', async (route) => {
    if (route.request().method() !== 'GET') return route.continue();
    downloaded.push(decodeURIComponent(route.request().url().split('/').pop()!));
    if (corrupt) return route.fulfill({ json: { root: {} } });
    await route.continue();
  });
  await start(page, '02029-1', true);
  await expect(page.getByText(/downloaded guide has changed/)).toBeVisible();
  expect(downloaded).toEqual(['02029-1@1.0.2']);
  await expect(submit(page)).toBeDisabled();
  corrupt = false;
  await button(page, 'Retry').click();
  await submit(page).click();
  await expect(page.locator('.guideStart')).toContainText('0 / 5');
  await button(page, 'Next missing field').click();
  const value = field(page, 'Value').locator('input');
  await expect(value).toBeFocused();
  await expect(value).toHaveAttribute('aria-required', 'true');
  await value.fill('0');
  await button(page, 'Overview').click();
  await expect(field(page, 'MeasuredValue')).toContainText('1 value entered');
  await field(page, 'MeasuredValue').locator('.guideJump').click();
  await field(page, 'Unit').locator('input').fill('L/min');
  await field(page, 'Kind').locator('input').fill('Volume flow');
  await button(page, 'Next missing field').click();
  await field(page, 'MeasurementTimestamp').locator('input').fill('2026-03-16T08:30:00+00:00');
  const incomplete = await review(page);
  expect(incomplete.report.ready).toBe(false);
  await button(page, 'Fix').click();
  const quality = field(page, 'Quality').locator('select');
  await expect(quality).toBeFocused();
  await expect(quality).toHaveAttribute('aria-required', 'true');
  await quality.selectOption('good');
  await expect(page.locator('.guideStart')).toContainText('5 / 5');
  await saved(page);
  corrupt = true;
  await page.reload();
  await expect(page.getByText(/downloaded guide has changed/)).toBeVisible();
  await expect(page.locator('.guideStart')).toHaveCount(0);
  corrupt = false;
  await button(page, 'Retry').click();
  await expect(page.locator('.guideStart')).toContainText('5 / 5');
  await button(page, 'All fields').click();
  await page.getByLabel('Search fields').fill('L/min');
  await expect(page.getByRole('textbox', { name: 'Unit', exact: true })).toHaveValue('L/min');
  await button(page, 'Guided fields').click();
  // BaSyx serializes the entered xs:float "0" as "0.0". Retain the
  // supplier's exact text and surface the stricter reader difference.
  const different = await review(page);
  expect(different.report.reader.status).toBe('different');
  expect(different.report.reader.firstDifference).toContain('submodelElements[0].value[0].value');
  await button(page, 'Close').click();
  await field(page, 'MeasuredValue').locator('.guideJump').click();
  await expect(value).toHaveValue('0');
  await value.fill('0.0');
  const { report } = await review(page);
  expect(report.ready).toBe(true);
  expect(report.reader.status).toEqual('passed');
  expect(report.templateSources?.[0]).toMatchObject({
    number: '02029-1',
    version: '1.0.2',
    submodel: 0,
  });
  expect(new Set(downloaded)).toEqual(new Set(['02029-1@1.0.2']));
});

test('enters an optional DPP list through field search, preserves the code and leaves list members anonymous', async ({
  page,
}) => {
  await start(page, '02099-1');
  await submit(page).click();
  await field(page, 'granularity').locator('select').selectOption('Item');
  await page.getByLabel('Find a field').fill('contentSpecificationIds');
  await page
    .locator('.guideBody .guideJump')
    .filter({ hasText: 'Content Specification IDs' })
    .click();
  await field(page, 'contentSpecificationIds').locator('.guideJump').click();
  await field(page, 'contentSpecificationIds').locator('input').fill('urn:example:spec:1');
  await button(page, 'Add another').click();
  const ids = field(page, 'contentSpecificationIds').locator('input');
  await ids.last().fill('urn:example:spec:2');
  await saved(page);
  const { sm, report } = await review(page);
  expect(report.ready).toBe(false);
  const rows = sm.submodelElements as Element[];
  const granularity = rows.find((x) => x.idShort === 'granularity')!;
  expect(granularity.value).toBe('Item');
  expect(granularity.valueId).toBeTruthy();
  const values = rows.find((x) => x.idShort === 'contentSpecificationIds')!.value as Element[];
  expect(values.map((x) => x.value)).toEqual(['urn:example:spec:1', 'urn:example:spec:2']);
  expect(values.every((x) => !('idShort' in x))).toBe(true);
});

test('adds supplier-defined parameters inside the correct process and blocks duplicate names', async ({
  page,
}) => {
  await start(page, '02031-1');
  await submit(page).click();
  await page.getByLabel('Find a field').fill('ProcessParameters');
  await page
    .locator('.guideBody .guideJump')
    .filter({ hasText: /Process Parameters/i })
    .first()
    .click();
  await field(page, 'ProcessParameters').locator('.guideJump').click();
  const name = page.getByLabel(/Property name/);
  const add = button(page, 'Add property');
  await name.fill('12-invalid');
  await expect(add).toBeDisabled();
  await name.fill('FeedRate');
  await page.getByRole('combobox', { name: 'Data type' }).selectOption('decimal');
  await page.getByLabel('Semantic identifier (optional)').fill('urn:example:feedrate');
  await add.click();
  await page.getByLabel('FeedRate', { exact: true }).fill('12.5');
  await name.fill('FeedRate');
  await expect(add).toBeDisabled();
  await saved(page);
  const { sm } = await review(page);
  const groups = sm.submodelElements as Element[];
  const process = (groups.find((x) => x.idShort === 'Processes')!.value as Element[]).find(
    (x) => x.idShort === 'Process01'
  )!;
  const parameters = (process.value as Element[]).find((x) => x.idShort === 'ProcessParameters')!;
  expect(parameters.value).toEqual([
    {
      modelType: 'Property',
      valueType: 'xs:decimal',
      idShort: 'FeedRate',
      value: '12.5',
      semanticId: {
        type: 'ExternalReference',
        keys: [{ type: 'GlobalReference', value: 'urn:example:feedrate' }],
      },
    },
  ]);
});

test('describes a required translation or bound without requiring every input', async ({
  page,
}) => {
  for (const [guide, key, description] of [
    ['02007', 'ManufacturerName', 'Required · at least one language'],
    ['02022', 'FrequencyRange', 'Required · at least one bound'],
  ]) {
    await start(page, guide);
    await submit(page).click();
    await page.getByLabel('Find a field').fill(key);
    await page.locator('.guideBody .guideJump').first().click();
    const row = field(page, key).first();
    await expect(row).toHaveAccessibleDescription(description);
    const controls = row.locator('input:not([aria-label])');
    if (key === 'ManufacturerName') {
      await row.getByPlaceholder('en-GB').fill('de');
      await row.getByRole('button', { name: 'Add language' }).click();
    }
    await expect(controls).toHaveCount(2);
    for (const input of await controls.all()) {
      await expect(input).toHaveAccessibleDescription(description);
      await expect(input).not.toHaveAttribute('aria-required', 'true');
    }
    await button(page, 'Supplier Studio home').click();
  }
});

test('keeps repeated runs independent and navigable on a small German screen', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 800 });
  const plans: string[] = [];
  page.on('request', (request) => {
    if (request.method() === 'GET' && request.url().includes('/studio/guides/'))
      plans.push(decodeURIComponent(request.url().split('/').pop()!));
  });
  await start(page, '02031-2', true);
  await expect(submit(page)).toBeEnabled();
  await page.locator('.templateChoices .choice[aria-pressed=true]').click();
  await submit(page).click();
  const runs = field(page, 'Run__00__');
  await runs.getByRole('button', { name: 'Add another' }).click();
  await expect(runs).toHaveCount(2);
  await runs.last().locator('.guideJump').click();
  await field(page, 'RunResult').locator('input').fill('0');
  await button(page, 'Switch to German').click();
  await button(page, 'Übersicht').click();
  await runs.first().locator('.guideJump').click();
  await expect(field(page, 'RunResult').locator('input')).toHaveValue('');
  await expect(page.getByRole('searchbox', { name: 'Feld suchen' })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
  await button(page, 'Übersicht').click();
  await runs.last().locator('.guideJump').click();
  await expect(field(page, 'RunResult').locator('input')).toHaveValue('0');
  expect(plans).toEqual(['02031-2@1.0']);
});

test('pages repeated runs and jumps directly to a missing value beyond the first page', async ({
  page,
}) => {
  const response = page.waitForResponse(
    (r) => r.url().endsWith('/api/studio/templates?guides=v3') && r.request().method() === 'GET'
  );
  await page.goto('/studio');
  const api = await response;
  const meta = (await api.json())['02031-2@1.0'];
  const source = await page.request.get(new URL('/api/studio/guides/' + meta.key, api.url()).href);
  const { root } = await source.json();
  const run = root.children[0];
  const rows = Array.from({ length: 82 }, (_, i) => ({
    ...run.element,
    idShort: 'Run' + String(i + 1).padStart(2, '0'),
    value: [
      {
        ...run.children[0].element,
        ...(i === 81 ? {} : { value: '0' }),
      },
    ],
  }));
  const environment = {
    submodels: [{ ...root.element, id: 'urn:example:sub', submodelElements: rows }],
  };
  await button(page, 'Open file').click();
  await page
    .getByRole('dialog')
    .locator('input[type=file]')
    .setInputFiles({
      name: 'runs.json',
      mimeType: 'application/json',
      buffer: Buffer.from(JSON.stringify(environment)),
    });
  await button(page, 'Open as new draft').click();
  const groups = field(page, 'Run__00__');
  await expect(groups).toHaveCount(40);
  await button(page, 'Next fields').click();
  await expect(groups.first().locator('.guideJump')).toBeFocused();
  await button(page, 'Next fields').click();
  await expect(groups).toHaveCount(2);
  await button(page, 'Previous fields').click();
  await button(page, 'Next missing field').click();
  const value = field(page, 'RunResult').locator('input');
  await expect(value).toBeFocused();
  await expect(value).toHaveAttribute('aria-required', 'true');
  await value.fill('1');
  await button(page, 'Overview').click();
  await expect(groups).toHaveCount(2);
  await expect(page.locator('.guideStart')).toContainText('82 / 82');
  await page.getByLabel('Find a field').fill('Run41');
  await page.locator('.guideBody .guideJump').click();
  await expect(groups.first().locator('.guideJump')).toBeFocused();
  await groups.first().locator('.guideJump').click();
  await expect(value).toHaveValue('0');
});

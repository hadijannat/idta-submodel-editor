import { expect, test } from '@playwright/test';
import {
  button,
  dialog,
  elements,
  find,
  locate,
  members,
  review,
  saved,
  select,
  start,
} from './published-helpers';

test('combines all seven battery parts, keeping shared definitions only after individual confirmation', async ({
  page,
}) => {
  await start(page, '02035-1');
  for (const part of [2, 3, 4, 5, 6, 7]) {
    await button(page, 'Add submodel').click();
    const panel = dialog(page);
    const add = panel.getByRole('button', { name: 'Add submodel', exact: true });
    await select(page, '02035-' + part);
    await expect(add).toBeEnabled();
    if (part === 4) {
      const choices = panel.getByRole('checkbox');
      await expect(choices).toHaveCount(2);
      await panel.locator('summary').first().click();
      const comparison = panel.locator('.definitionChanges').first();
      await expect(comparison).toContainText('In this product');
      await expect(comparison).toContainText('In the template');
      await expect(comparison).toContainText('displayName[0].text');
      await panel.getByText('Show complete definitions').first().click();
      const original = panel.getByRole('region', { name: 'In this product' });
      await original.focus();
      await expect(original).toBeFocused();
      await original.press('Tab');
      await expect(panel.getByRole('region', { name: 'In the template' })).toBeFocused();
      await choices.first().check();
      await add.click();
      await expect(panel).toBeVisible();
      await expect(choices.last()).toBeFocused();
      await select(page, '02035-7');
      await expect(choices).toHaveCount(0);
      await select(page, '02035-4');
      await expect(choices.first()).not.toBeChecked();
      for (const choice of await choices.all()) await choice.check();
    }
    if (part === 6) await expect(panel).toContainText('inside the pinned AASX');
    await add.click();
    await expect(panel).toHaveCount(0);
    await expect(page.getByLabel('Switch submodel')).toHaveValue(String(part - 1));
  }
  await saved(page);
  let fail = true;
  const fetched: string[] = [];
  await page.route('**/api/studio/guides/*', async (route) => {
    if (route.request().method() !== 'GET') return route.continue();
    const url = decodeURIComponent(route.request().url());
    if (fail && url.includes('02035-4@')) return route.fulfill({ json: {} });
    if (!fail) fetched.push(url.slice(url.lastIndexOf('/') + 1));
    await route.continue();
  });
  await page.reload();
  await expect(page.getByText(/downloaded guide has changed/)).toBeVisible();
  await expect(page.getByLabel('Switch submodel')).toHaveCount(0);
  await expect(
    page.getByRole('banner').getByRole('button', { name: /^Review(?: package)?$/ })
  ).toBeDisabled();
  fail = false;
  await button(page, 'Retry').click();
  await expect(page.getByLabel('Switch submodel').locator('option')).toHaveCount(7);
  expect(fetched).toHaveLength(7);
  expect(new Set(fetched).size).toEqual(7);
  const { environment, report } = await review(page);
  expect(environment.assetAdministrationShells?.[0].submodels).toHaveLength(7);
  const definitions = environment.conceptDescriptions;
  if (!definitions?.length) throw new Error('Review did not include the expected definitions');
  expect(new Set(definitions.map((cd) => cd.id)).size).toBe(definitions.length);
  const manufacturer = definitions.find((cd) => cd.id.endsWith('#manufacturerIdentifier'));
  expect(manufacturer?.displayName?.[0].text).toBe('manufacturer identifier');
  expect(report.templateSources?.map((row) => row.number)).toEqual(
    [1, 2, 3, 4, 5, 6, 7].map((n) => '02035-' + n)
  );
  expect(report.issues.some((issue) => issue.message.includes('stateOfCharge'))).toBe(true);
  expect(report.issues.some((issue) => issue.message.includes('MaterialComposition'))).toBe(true);
});

test('saves ordered reference keys in a handover patch without visiting the target', async ({
  page,
}) => {
  const targets: string[] = [];
  await page.route('https://supplier.example/**', async (route) => {
    targets.push(route.request().url());
    await route.abort();
  });
  await start(page, '02004', '2.0.4');
  const group = await find(page, 'DocumentedEntities');
  await group.locator('.guideJump').click();
  const row = group.first();
  await row.getByLabel('Key value 1').fill('https://supplier.example/id');
  await row.getByLabel('Reference type').selectOption('ModelReference');
  await row.getByRole('button', { name: 'Add key' }).click();
  await expect(
    row.getByLabel('Key type 2').locator('option[value="FragmentReference"]')
  ).toHaveCount(0);
  await row.getByLabel('Key type 2').selectOption('SubmodelElementList');
  await row.getByLabel('Key value 2').fill('Equipment');
  await row.getByRole('button', { name: 'Add key' }).click();
  await row.getByLabel('Key value 3').fill('First');
  await expect(row.getByLabel('Key value 3')).toHaveAttribute('aria-invalid', 'true');
  await row.getByLabel('Key value 3').fill('0');
  await expect(row.getByLabel('Key value 3')).not.toHaveAttribute('aria-invalid', 'true');
  await row.getByRole('button', { name: 'Remove key 3' }).click();
  await row.getByLabel('Key type 2').selectOption('Entity');
  await row.getByLabel('Key value 2').fill('Drive');
  await saved(page);
  await page.reload();
  await find(page, 'DocumentedEntities');
  await group.locator('.guideJump').click();
  await expect(row.getByLabel('Key value 2')).toHaveValue('Drive');
  const { environment, report } = await review(page);
  expect(report.templateSources?.[0]).toMatchObject({ number: '02004', version: '2.0.4' });
  const refs = members(locate(elements(environment), 'DocumentedEntities'));
  expect(refs[0].value).toEqual({
    type: 'ModelReference',
    keys: [
      { type: 'Submodel', value: 'https://supplier.example/id' },
      { type: 'Entity', value: 'Drive' },
    ],
  });
  expect(refs[0].idShort).toBeUndefined();
  expect(targets).toEqual([]);
});

test('keeps only one steel profile and redirects a search to the selected alternative', async ({
  page,
}) => {
  await start(page, '02032');
  const round = await find(page, 'RoundBar');
  await round.locator('.guideJump').click();
  const hex = await find(page, 'HexagonalBar');
  await expect(hex).toContainText('Remove the selected alternative');
  await hex.getByRole('button', { name: /Go to/ }).click();
  await expect(round.locator('.guideJump')).toBeFocused();
  await round.getByRole('button', { name: /^Remove / }).click();
  await hex.locator('.guideJump').click();
  await saved(page);
  const { environment } = await review(page);
  const rows = elements(environment);
  expect(locate(rows, 'HexagonalBar')).toBeDefined();
  expect(locate(rows, 'RoundBar')).toBeUndefined();
});

test('flags out-of-range recycled content including fractions too small for a double', async ({
  page,
}) => {
  await start(page, '02080');
  const row = await find(page, 'RecycledContent');
  const input = row.getByRole('textbox');
  await expect(row).toContainText('0 – 100');
  for (const value of ['-0.01', '145', '100.000000000000000001']) {
    await input.fill(value);
    await expect(input).toHaveAttribute('aria-invalid', 'true');
    await expect(row).toContainText('inclusive range');
  }
  for (const value of ['0', '62.5', '100.00']) {
    await input.fill(value);
    await expect(input).toHaveAttribute('aria-invalid', 'false');
  }
  await saved(page);
  const { environment } = await review(page);
  expect(locate(elements(environment), 'RecycledContent')?.value).toBe('100.00');
});

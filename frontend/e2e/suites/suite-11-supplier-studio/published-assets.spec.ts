import { expect, test } from '@playwright/test';
import type { Element } from '../../../src/studio/types';
import {
  button,
  dialog,
  elements,
  field,
  find,
  locate,
  members,
  review,
  saved,
  start,
} from './published-helpers';

test('chooses the PEA template from the shared MTP source and preserves both endpoints', async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 780 });
  await page.goto('/studio');
  await button(page, 'IDTA catalogue').click();
  const panel = dialog(page);
  await panel.getByRole('searchbox').fill('02001');
  await panel.getByRole('button', { name: /^IDTA 02001 ·/ }).click();
  await panel.getByRole('button', { name: 'Process equipment assembly', exact: true }).click();
  await panel
    .getByLabel('Product label')
    .fill('Cooling module · XA-81 with temperature controller and pressure measurement');
  await button(page, 'Create product').click();
  const row = await find(page, 'M0013_FAT_Protocol');
  const keys = row.getByLabel('Key value 1', { exact: true });
  await expect(keys).toHaveCount(2);
  await expect(keys.first()).toHaveValue('');
  await expect(keys.last()).toHaveValue('');
  await keys.first().fill('urn:example:asset:XA-81');
  await keys.last().fill('urn:example:test:acceptance:17');
  await saved(page);
  await page.reload();
  await find(page, 'M0013_FAT_Protocol');
  await expect(keys.last()).toHaveValue('urn:example:test:acceptance:17');
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  ).toBeLessThanOrEqual(1);
  const { environment } = await review(page);
  expect(environment.submodels).toHaveLength(1);
  expect(environment.submodels?.[0]?.idShort).toBe('ProcessEquipmentAssembly');
  const link = locate(elements(environment), 'M0013_FAT_Protocol');
  expect(link).toMatchObject({
    first: { keys: [{ value: 'urn:example:asset:XA-81' }] },
    second: { keys: [{ value: 'urn:example:test:acceptance:17' }] },
  });
});

test('directs a missing entity to either its global ID or specific IDs', async ({ page }) => {
  await start(page, '02011', '1.0.3');
  await button(page, 'Next missing field').click();
  const global = page.getByLabel('Global asset ID', { exact: true });
  await expect(global).toBeFocused();
  await global.fill('urn:example:assets:HB-211');
  await expect(button(page, 'Add specific ID')).toBeDisabled();
  await button(page, 'Next missing field').click();
  await button(page, 'Add specific ID').click();
  await expect(global).toBeDisabled();
  await page.getByLabel('Specific ID name 1', { exact: true }).fill('Tag');
  await page.getByLabel('Specific ID value 1', { exact: true }).fill('TR-350');
  await saved(page);
  const { environment } = await review(page);
  const rows = elements(environment);
  const entry = locate(rows, 'IEC81346EntryNode');
  expect(entry?.globalAssetId).toBe('urn:example:assets:HB-211');
  expect(entry?.specificAssetIds).toBeUndefined();
  function identities(items: Element[]): Element[] {
    return items.flatMap((row) => [
      row,
      ...identities(
        row.statements ??
          (Array.isArray(row.value) ? row.value.filter((v): v is Element => 'modelType' in v) : [])
      ),
    ]);
  }
  expect(
    identities(rows)
      .filter((row) => row.specificAssetIds)
      .map((row) => row.specificAssetIds)
  ).toEqual([[{ name: 'Tag', value: 'TR-350' }]]);
});

test('requires a supplier choice for the observed path, event direction and state', async ({
  page,
}) => {
  await start(page, '02036');
  const event = field(page, 'PcnEventsOutgoing');
  for (const label of ['Direction', 'Event state']) {
    const choice = event.getByLabel(label);
    await expect(choice).toHaveValue('');
    await expect(choice).toHaveAttribute('aria-required', 'true');
    await expect(choice).toHaveJSProperty('required', false);
  }
  await event.getByLabel('Key value 1').fill('urn:example:submodel:pcn:43');
  await event.getByLabel('Direction').selectOption('output');
  await event.getByLabel('Event state').selectOption('on');
  await saved(page);
  const { environment } = await review(page);
  const change = locate(elements(environment), 'PcnEventsOutgoing');
  expect(change).toMatchObject({
    modelType: 'BasicEventElement',
    direction: 'output',
    state: 'on',
    observed: {
      type: 'ModelReference',
      keys: [{ type: 'Submodel', value: 'urn:example:submodel:pcn:43' }],
    },
  });
});

test('chooses a capability role and keeps exactly one homogeneous property representation', async ({
  page,
}) => {
  await start(page, '02020');
  await find(page, 'Capability');
  await page.getByLabel('Capability role').selectOption('Offered');
  await expect(page.locator('.guidedPreview')).toContainText('Offered');
  await find(page, 'PropertySubmodelList');
  await field(page, 'PropertySubmodelList').locator('.guideJump').first().click();
  const shape = page.getByLabel('List item type');
  await shape.selectOption('Range');
  const inputs = page.locator('.guideBody .guideRow').first().locator('input');
  await inputs.first().fill('120');
  await inputs.nth(1).fill('280');
  await expect(shape).toBeDisabled();
  await saved(page);
  await find(page, 'PropertyRange');
  await expect(field(page, 'PropertyRange')).toContainText('Remove the selected alternative');
  const { environment } = await review(page);
  const fields = elements(environment);
  const capability = locate(fields, 'Capability');
  expect(capability?.qualifiers).toMatchObject([
    { type: 'Offered', kind: 'ValueQualifier', valueType: 'xs:boolean', value: 'true' },
  ]);
  const list = locate(fields, 'PropertySubmodelList');
  expect(list?.typeValueListElement).toBe('Range');
  expect(members(list)).toEqual([
    { modelType: 'Range', valueType: 'xs:string', min: '120', max: '280' },
  ]);
  expect(locate(fields, 'PropertyRange')).toBeUndefined();
});

test('waits for a specific part while an ambiguous template number is typed slowly', async ({
  page,
}) => {
  const plans: string[] = [];
  page.on('request', (req) => {
    if (req.method() === 'GET' && req.url().includes('/studio/guides/'))
      plans.push(decodeURIComponent(req.url().split('/').pop() ?? ''));
  });
  await page.clock.install();
  await page.goto('/studio');
  await button(page, 'New product').click();
  const panel = dialog(page);
  await panel.getByLabel('Product label').fill('Test run');
  const search = panel.getByRole('searchbox');
  await search.fill('02031');
  await expect(panel.locator('.templateChoices .choice')).toHaveCount(2);
  await expect(panel.locator('.templateChoices .choice[aria-pressed=true]')).toHaveCount(0);
  await expect(button(page, 'Create product')).toBeDisabled();
  await page.clock.fastForward(1000);
  expect(plans).toEqual([]);
  await search.fill('02031-2');
  await expect(button(page, 'Create product')).toBeEnabled();
  expect(plans).toEqual(['02031-2@1.0']);
});

test('explains excessive leading zeros without rewriting the field', async ({ page }) => {
  await start(page, '02011', '1.0.3');
  const input = (await find(page, 'AspectNumber')).first().getByRole('textbox');
  const padded = '0'.repeat(5000) + '1';
  await input.fill(padded);
  await expect(input).toHaveAttribute('aria-invalid', 'true');
  await expect(input).toHaveAccessibleDescription(/leading zeros/);
  await expect(input).toHaveValue(padded);
  await input.fill('+001');
  await expect(input).toHaveAttribute('aria-invalid', 'false');
  await expect(input).not.toHaveAccessibleDescription(/leading zeros/);
  await saved(page);
  const { environment } = await review(page);
  expect(locate(elements(environment), 'AspectNumber')).toMatchObject({ value: '+001' });
});

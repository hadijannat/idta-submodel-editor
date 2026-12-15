import { expect, test, type Page } from '@playwright/test';
import type { Element, Plan } from '../../../src/studio/types';
import { button, dialog, field, find, locate, review, saved, start } from './published-helpers';

async function openPlan(page: Page, code: string): Promise<Plan> {
  const response = page.waitForResponse(
    (r) => r.url().includes('/api/studio/templates?guides=') && r.request().method() === 'GET'
  );
  await page.goto('/studio');
  const api = await response;
  const meta = (await api.json())[code];
  const source = await page.request.get(new URL('/api/studio/guides/' + meta.key, api.url()).href);
  expect(source.ok()).toBe(true);
  return source.json();
}

async function openFields(page: Page, plan: Plan, rows: Element[]) {
  const sm = { ...plan.root.element, id: 'urn:example:sub', submodelElements: rows };
  await button(page, 'Open file').click();
  await dialog(page)
    .locator('input[type=file]')
    .setInputFiles({
      name: 'equipment.json',
      mimeType: 'application/json',
      buffer: Buffer.from(JSON.stringify({ submodels: [sm] })),
    });
  await button(page, 'Open as new draft').click();
}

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
  const sm = environment.submodels![0];
  expect(sm.idShort).toBe('ProcessEquipmentAssembly');
  const link = locate(sm.submodelElements!, 'M0013_FAT_Protocol')!;
  expect(link.first?.keys[0].value).toBe('urn:example:asset:XA-81');
  expect(link.second?.keys[0].value).toBe('urn:example:test:acceptance:17');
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
  const rows = environment.submodels![0].submodelElements!;
  const entry = locate(rows, 'IEC81346EntryNode')!;
  expect(entry.globalAssetId).toBe('urn:example:assets:HB-211');
  expect(entry.specificAssetIds).toBeUndefined();
  function identities(items: Element[]): Element[] {
    return items.flatMap((row) => [
      row,
      ...identities(row.statements ?? (Array.isArray(row.value) ? (row.value as Element[]) : [])),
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
  await expect(event.getByLabel('Direction')).toHaveValue('');
  await expect(event.getByLabel('Event state')).toHaveValue('');
  await expect(event.getByLabel('Direction')).toHaveAttribute('aria-required', 'true');
  await expect(event.getByLabel('Event state')).toHaveAttribute('aria-required', 'true');
  await event.getByLabel('Key value 1').fill('urn:example:submodel:pcn:43');
  await event.getByLabel('Direction').selectOption('output');
  await event.getByLabel('Event state').selectOption('on');
  await saved(page);
  const { environment } = await review(page);
  const change = locate(environment.submodels![0].submodelElements!, 'PcnEventsOutgoing');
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
  const fields = environment.submodels![0].submodelElements!;
  const capability = locate(fields, 'Capability')!;
  expect(capability.qualifiers).toMatchObject([
    { type: 'Offered', kind: 'ValueQualifier', valueType: 'xs:boolean', value: 'true' },
  ]);
  const list = locate(fields, 'PropertySubmodelList')!;
  expect(list.typeValueListElement).toBe('Range');
  expect(list.value as Element[]).toEqual([
    { modelType: 'Range', valueType: 'xs:string', min: '120', max: '280' },
  ]);
  expect(locate(fields, 'PropertyRange')).toBeUndefined();
});

test('announces conflicting imported roles until the supplier chooses one', async ({ page }) => {
  const plan = await openPlan(page, '02020@1.0.3');
  const set = plan.root.children?.find((c) => c.element.idShort === 'CapabilitySet');
  const container = set?.children?.find((c) => c.element.idShort === 'CapabilityContainer');
  const capability = container?.children?.find((c) => c.element.idShort === 'Capability');
  if (!set || !container || !capability?.roles) throw new Error('Missing capability');
  const qualifiers = capability.roles.slice(0, 2).map((role) => ({
    ...role,
    kind: 'ValueQualifier',
    valueType: 'xs:boolean',
    value: 'true',
  }));
  await openFields(page, plan, [
    {
      ...set.element,
      value: [{ ...container.element, value: [{ ...capability.element, qualifiers }] }],
    },
  ]);
  await find(page, 'Capability');
  const role = page.getByLabel('Capability role');
  await expect(role).toHaveValue('invalid');
  await expect(role).toHaveAttribute('aria-invalid', 'true');
  await expect(role).toHaveAccessibleName(/imported roles are inconsistent/i);
  await role.selectOption('Required');
  await expect(role).toHaveValue('Required');
  await expect(role).not.toHaveAttribute('aria-invalid', 'true');
  await saved(page);
  const { environment } = await review(page);
  expect(
    locate(environment.submodels![0].submodelElements!, 'Capability')?.qualifiers
  ).toMatchObject([{ type: 'Required', value: 'true' }]);
});

test('waits for a specific part while an ambiguous template number is typed slowly', async ({
  page,
}) => {
  const plans: string[] = [];
  page.on('request', (req) => {
    if (req.method() === 'GET' && req.url().includes('/studio/guides/'))
      plans.push(decodeURIComponent(req.url().split('/').pop()!));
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

test('opens the missing specific ID directly and preserves ordered IDs beyond the first page', async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 780 });
  const plan = await openPlan(page, '02011@1.0.3');
  const ids = Array.from({ length: 42 }, (_, i) => ({
    name: 'Tag' + (i + 1),
    value: i === 40 ? '   ' : 'Position' + (i + 1),
  }));
  const root = plan.root.children?.find((r) => r.element.idShort === 'IEC81346EntryNode');
  if (!root) throw new Error('Missing IEC entry');
  await openFields(page, plan, [{ ...root.element, specificAssetIds: ids }]);
  await button(page, 'Next missing field').click();
  const target = page.getByLabel('Specific ID value 41', { exact: true });
  await expect(target).toBeFocused();
  await page.getByRole('combobox', { name: 'Specific IDs', exact: true }).selectOption('0');
  await expect(page.getByLabel('Specific ID name 1', { exact: true })).toBeFocused();
  await expect(target).toHaveCount(0);
  await page.getByLabel('Specific ID name 1', { exact: true }).fill('Edited tag');
  ids[0].name = 'Edited tag';
  await expect(target).toHaveCount(0);
  await button(page, 'Next missing field').click();
  await expect(target).toBeFocused();
  await page.getByRole('combobox', { name: 'Specific IDs', exact: true }).selectOption('0');
  await button(page, 'Go to incomplete entry 41').click();
  await expect(target).toBeFocused();
  await target.fill('Replaced');
  await expect(page.locator('.guidedPreview')).toContainText('42 specific asset IDs');
  await saved(page);
  const { environment } = await review(page);
  ids[40].value = 'Replaced';
  expect(
    locate(environment.submodels![0].submodelElements!, 'IEC81346EntryNode')?.specificAssetIds
  ).toEqual(ids);
});

test('returns to an incomplete reference after the supplier checks another page', async ({
  page,
}) => {
  const plan = await openPlan(page, '02053@1.0.3');
  const field = plan.root.children?.find((c) => c.element.idShort === 'DigitalNameplate');
  if (!field) throw new Error('Missing nameplate reference');
  const keys = Array.from({ length: 22 }, (_, i) => ({
    type: i === 0 ? 'Submodel' : 'SubmodelElementCollection',
    value: i === 0 ? 'urn:example:sensors' : i === 21 ? ' ' : 'Sensor' + i,
  }));
  await openFields(page, plan, [{ ...field.element, value: { type: 'ModelReference', keys } }]);
  const missing = button(page, 'Next missing field');
  const target = page.getByLabel('Key value 22', { exact: true });
  await missing.click();
  await expect(target).toBeFocused();
  await page
    .getByLabel(/^Reference keys ·/)
    .first()
    .selectOption('0');
  await expect(target).toHaveCount(0);
  await missing.click();
  await expect(target).toBeFocused();
  await target.fill('Sensor21');
  await saved(page);
  const { environment } = await review(page);
  keys[21].value = 'Sensor21';
  expect(locate(environment.submodels![0].submodelElements!, 'DigitalNameplate')?.value).toEqual({
    type: 'ModelReference',
    keys,
  });
});

test('preserves a blank imported probability for explicit correction', async ({ page }) => {
  const plan = await openPlan(page, '02019@1.0.4');
  const group = plan.root.children?.find((c) => c.element.idShort === 'GeneralInformation');
  const probability = group?.children?.find((c) => c.element.idShort === 'FailureProbability');
  if (!group || !probability) throw new Error('Missing probability field');
  const blank = ' \ufeff ';
  await openFields(page, plan, [
    { ...group.element, value: [{ ...probability.element, value: blank }] },
  ]);
  const row = await find(page, 'FailureProbability');
  const choice = row.getByRole('combobox');
  await expect(choice).toHaveAttribute('aria-invalid', 'true');
  await expect(choice).toHaveValue(blank);
  await expect(row).toContainText('outside the list');
  await choice.selectOption('low');
  await expect(choice).toHaveAttribute('aria-invalid', 'false');
  await saved(page);
  const { environment } = await review(page);
  expect(locate(environment.submodels![0].submodelElements!, 'FailureProbability')?.value).toBe(
    'low'
  );
});

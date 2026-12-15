import { expect, test, type Page } from '@playwright/test';
import type { Element, Plan } from '../../../src/studio/types';
import { button, dialog, find, locate, review, saved } from './published-helpers';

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

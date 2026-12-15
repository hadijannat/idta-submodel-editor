import { expect, test } from '@playwright/test';
import type { Environment } from '../../../src/studio/types';
import {
  button,
  dialog,
  elements,
  field,
  find,
  locate,
  members,
  openFields,
  openPlan,
  review,
  saved,
  start,
} from './published-helpers';

test('accepts a calendar only after structural checks and keeps each extension distinct', async ({
  page,
}) => {
  await start(page, '02067');
  const calendar = field(page, 'calendar');
  const picker = calendar.locator('input[type=file]');
  const file = {
    name: 'shift.ics',
    mimeType: 'text/calendar',
    buffer: Buffer.from(
      [
        'BEGIN:VCALENDAR',
        'VERSION:2.0',
        'PRODID:-//Test//EN',
        'BEGIN:VEVENT',
        'UID:day@example.org',
        'DTSTAMP:20261010T100000Z',
        'DTSTART:20261011T120000Z',
        'END:VEVENT',
        'END:VCALENDAR',
        '',
      ].join('\r\n')
    ),
  };
  await picker.setInputFiles({ ...file, buffer: Buffer.from('BEGIN:VCALENDAR\r\n') });
  await expect(calendar.getByRole('alert')).toContainText('complete calendar');
  await picker.setInputFiles(file);
  await expect(calendar).toContainText('shift.ics');
  await field(page, 'specificationExtensionVariables').locator('.guideJump').click();
  const names = field(page, 'specificationExtensionVariables');
  await expect(names).toHaveCount(3);
  await names.first().locator('.guideJump').click();
  await field(page, 'variableName').locator('input').fill('X_BREAK');
  await page.getByRole('button', { name: /^Back to / }).click();
  await names.nth(1).locator('.guideJump').click();
  await field(page, 'variableName').locator('input').fill('X_BREAK');
  await page.getByRole('button', { name: /^Back to / }).click();
  await expect(page.locator('.guideBody')).toContainText('Use each name only once.');
  await names.nth(1).locator('.guideJump').click();
  await field(page, 'variableName').locator('input').fill('X_MAINTENANCE');
  await page.getByRole('button', { name: /^Back to / }).click();
  await expect(page.locator('.guideBody')).not.toContainText('Use each name only once.');
  await expect(page.locator('.guideBody')).toContainText('X_PRODUCTION_DAY');
  await saved(page);
  const { environment } = await review(page);
  expect(locate(elements(environment), 'calendar')).toMatchObject({
    contentType: 'text/calendar',
    value: '/aasx/files/shift.ics',
  });
});

test('builds case-sensitive AutomationML references from the actual attachment only on confirmation', async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 780 });
  await start(page, '02075');
  const host = 'a92241fa-7bb0-4b2a-8f2f-ef7e0d27f300';
  const owner = 'a92241fa-7bb0-4b2a-8f2f-ef7e0d27f301';
  const project =
    '<CAEXFile xmlns="http://www.dke.de/CAEX" SchemaVersion="3.0" FileName="transfer.aml">' +
    '<InstanceHierarchy Name="Equipment"><InternalElement Name="Station" ID="' +
    host +
    '">' +
    '<InternalElement Name="Connector" ID="' +
    owner +
    '"><Attribute Name="onOff"/><Attribute Name="ArticleNumber"/>' +
    '<Attribute Name="nominalVoltage"/><Attribute Name="VendorOnly"/></InternalElement></InternalElement></InstanceHierarchy></CAEXFile>';
  await field(page, 'AutomationMLData')
    .locator('input[type=file]')
    .setInputFiles({
      name: 'transfer.aml',
      mimeType: 'application/octet-stream',
      buffer: Buffer.from(project),
    });
  await button(page, 'Find IDs in this file').click();
  await page.getByRole('combobox', { name: 'Asset element', exact: true }).selectOption(host);
  await page.getByRole('combobox', { name: 'Attribute owner', exact: true }).selectOption(owner);
  const apply = button(page, 'Link attributes · 2');
  await expect(apply).toBeVisible();
  await expect(page.locator('.plantLinks').getByText(host, { exact: true })).toBeVisible();
  await expect(page.locator('.plantLinks').getByText(owner, { exact: true })).toBeVisible();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  ).toBeLessThanOrEqual(1);
  await expect(field(page, 'AutomationMLVersion').getByRole('combobox')).toHaveValue('');
  await expect(page.locator('.plantLinks')).not.toContainText(/VendorOnly|nominalVoltage/i);
  await button(page, 'Technical details').click();
  await dialog(page).getByRole('button', { name: 'JSON', exact: true }).click();
  const before = JSON.parse(await dialog(page).locator('.jsonViewer').innerText()) as Environment;
  const original = elements(before);
  const reference = locate(original, 'AutomationMLElementReference');
  expect(reference?.modelType).toBe('ReferenceElement');
  expect(reference?.value).toBeUndefined();
  const groups = members(locate(original, 'AutomationMLAttributeAndInterfaceList'));
  expect(groups).toHaveLength(21);
  for (const group of groups) {
    const relation = locate([group], 'RelationBetweenPropertyAndAttribute');
    expect(relation?.modelType).toBe('RelationshipElement');
    expect(relation?.first).toBeUndefined();
    expect(relation?.second).toBeUndefined();
  }
  await dialog(page).getByRole('button', { name: 'Close', exact: true }).click();
  await apply.click();
  await expect(field(page, 'AutomationMLVersion').getByRole('combobox')).toHaveValue('2');
  await expect(page.locator('.plantLinks')).toContainText('Linked attributes · 2');
  await button(page, 'Undo').click();
  await expect(field(page, 'AutomationMLVersion').getByRole('combobox')).toHaveValue('');
  await button(page, 'Redo').click();
  await saved(page);
  await page.reload();
  await expect(field(page, 'AutomationMLData')).toContainText('model/vnd.automationml+xml');
  const { environment } = await review(page);
  const sm = environment.submodels?.[0];
  if (!sm?.submodelElements) throw new Error('Review omitted the planning submodel');
  expect(locate(sm.submodelElements, 'AutomationMLElementReference')?.value).toMatchObject({
    keys: [
      { type: 'Submodel', value: sm.id },
      { type: 'File', value: 'AutomationMLData' },
      { type: 'FragmentReference', value: 'AML/' + host },
    ],
  });
  const list = locate(sm.submodelElements, 'AutomationMLAttributeAndInterfaceList');
  if (!Array.isArray(list?.value)) throw new Error('Missing attribute list');
  expect(list.value).toHaveLength(21);
  const article = list.value[1];
  if (!('modelType' in article)) throw new Error('Expected an attribute group');
  expect(locate([article], 'RelationBetweenPropertyAndAttribute')).toMatchObject({
    first: {
      keys: [
        { type: 'Submodel', value: sm.id },
        { type: 'File', value: 'AutomationMLData' },
        { type: 'FragmentReference', value: 'AML/' + owner + '.ArticleNumber' },
      ],
    },
    second: {
      keys: [
        { type: 'Submodel', value: sm.id },
        { type: 'SubmodelElementList', value: list.idShort },
        { type: 'SubmodelElementCollection', value: '1' },
        { type: 'Property', value: 'ArticleNumber' },
      ],
    },
  });
});

test('enforces energy limits without rounding a tiny negative input to zero', async ({ page }) => {
  await start(page, '02076');
  const voltage = await find(page, 'voltageLevel');
  const input = voltage.first().getByRole('textbox');
  await input.fill('-1e-500');
  await expect(input).toHaveAttribute('aria-invalid', 'true');
  await input.fill('230');
  await expect(input).toHaveAttribute('aria-invalid', 'false');
  const loss = (await find(page, 'energyLoss')).first().getByRole('textbox');
  await loss.fill('1.5');
  await expect(loss).toHaveAttribute('aria-invalid', 'true');
  await expect(
    page.getByText('Enter a whole number in this range · 0 – 100').first()
  ).toBeVisible();
  await loss.fill('101');
  await expect(loss).toHaveAttribute('aria-invalid', 'true');
  await loss.fill('100');
  await expect(loss).toHaveAttribute('aria-invalid', 'false');
  const range = (await find(page, 'modulationNumber')).first();
  const minimum = range.getByRole('textbox', { name: /· min$/ });
  const maximum = range.getByRole('textbox', { name: /· max$/ });
  await maximum.fill('5');
  await minimum.fill('0.5');
  await expect(minimum).toHaveAccessibleDescription(/whole number/);
  await expect(maximum).toHaveAttribute('aria-invalid', 'false');
  await minimum.fill('0');
  await expect(minimum).toHaveAttribute('aria-invalid', 'false');
  await maximum.fill('-1');
  await expect(maximum).toHaveAccessibleDescription(/whole number/);
  await maximum.clear();
  await expect(maximum).not.toHaveAccessibleDescription(/whole number/);
});

test('allows an unidentified external project media type to stay absent without following its URL', async ({
  page,
}) => {
  const url = 'https://example.org/station.aml';
  const visits: string[] = [];
  await page.route(url, (route) => {
    visits.push(route.request().url());
    return route.abort();
  });
  await start(page, '02075');
  const file = field(page, 'AutomationMLData');
  await file.getByRole('button', { name: 'Use an external link' }).click();
  const address = file.getByLabel('URL', { exact: true });
  for (const invalid of ['relative.aml', 'http://?x', 'https://user@station.example/']) {
    await address.fill(invalid);
    await file.getByRole('button', { name: 'Apply link' }).click();
    await expect(address).toHaveAccessibleDescription(/absolute web link/);
  }
  await address.fill(url);
  await expect(address).not.toHaveAccessibleDescription(/absolute web link/);
  const media = file.getByLabel('Media type if known', { exact: true });
  await media.fill('image/png');
  await file.getByRole('button', { name: 'Apply link' }).click();
  await expect(media).toHaveAccessibleDescription(/Check the AutomationML media type/);
  await expect(file.getByLabel('URL', { exact: true })).not.toHaveAttribute('aria-invalid', 'true');
  await media.clear();
  await file.getByRole('button', { name: 'Apply link' }).click();
  await saved(page);
  const { environment } = await review(page);
  const entry = locate(elements(environment), 'AutomationMLData');
  expect(entry?.value).toBe(url);
  expect(entry).not.toHaveProperty('contentType');
  expect(visits).toHaveLength(0);
});

test('associates the imported AutomationML type warning with each way to repair it', async ({
  page,
}) => {
  const plan = await openPlan(page, '02075@1.0.2');
  const project = plan.root.children?.find((f) => f.plantFile);
  if (!project) throw new Error('Missing AutomationML file');
  const url = 'https://example.org/station.aml';
  await openFields(page, plan, [{ ...project.element, value: url, contentType: 'image/png' }]);
  const file = field(page, 'AutomationMLData');
  const picker = file.getByRole('button', { name: 'Replace', exact: true });
  const message = /Check the declared media type/;
  await expect(picker).toHaveAttribute('aria-invalid', 'true');
  await expect(picker).toHaveAccessibleDescription(message);
  const edit = file.getByRole('button', { name: 'Edit link' });
  await expect(edit).toHaveAccessibleDescription(message);
  await edit.click();
  const address = file.getByLabel('URL', { exact: true });
  const media = file.getByLabel('Media type if known', { exact: true });
  await expect(address).toHaveAccessibleDescription(message);
  await expect(address).not.toHaveAttribute('aria-invalid', 'true');
  await expect(media).toHaveAccessibleDescription(message);
  await expect(media).toHaveAttribute('aria-invalid', 'true');
  await address.fill('http://?x');
  await file.getByRole('button', { name: 'Apply link' }).click();
  await expect(address).toHaveAttribute('aria-invalid', 'true');
  await expect(address).toHaveAccessibleDescription(/absolute web link/);
  await address.fill(url);
  await expect(address).not.toHaveAttribute('aria-invalid', 'true');
  await expect(media).toHaveAttribute('aria-invalid', 'true');
  await media.fill('application/xml');
  await expect(media).not.toHaveAttribute('aria-invalid', 'true');
  await file.getByRole('button', { name: 'Apply link' }).click();
  await expect(picker).not.toHaveAttribute('aria-invalid', 'true');
  await expect(picker).not.toHaveAccessibleDescription(message);
  await saved(page);
  const { environment } = await review(page);
  expect(locate(elements(environment), 'AutomationMLData')).toMatchObject({
    value: url,
    contentType: 'application/xml',
  });
});

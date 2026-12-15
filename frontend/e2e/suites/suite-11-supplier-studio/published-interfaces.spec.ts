import { expect, test } from '@playwright/test';
import type { GuideField } from '../../../src/studio/types';
import {
  button,
  field,
  find,
  locate,
  openFields,
  openPlan,
  review,
  saved,
  start,
} from './published-helpers';

test('keeps interface schemes inside their own protocol and flags a removed target', async ({
  page,
}) => {
  await start(page, '02017', '1.2.2');
  await expect(page.locator('.guideBody')).toContainText('Choose at least one interface');
  const group = async (name: string) => field(page, name).locator('.guideJump').click();
  const back = () => page.getByRole('button', { name: /^Back to / }).click();
  await group('InterfaceTemplateForHTTP');
  await field(page, 'title').getByRole('textbox').first().fill('Condition monitor');
  await group('EndpointMetadata');
  await group('security');
  await button(page, 'Manage security definitions').click();
  await group('nosec_sc');
  await field(page, 'scheme').getByRole('combobox').selectOption('nosec');
  await back();
  await back();
  await group('security');
  const selector = field(page, 'security').getByRole('combobox');
  await selector.selectOption('nosec_sc');
  await saved(page);
  await page.reload();
  await group('InterfaceTemplateForHTTP');
  await group('EndpointMetadata');
  await group('security');
  await expect(selector).toHaveValue('nosec_sc');
  await back();
  await back();
  await back();
  await group('InterfaceTemplateForMQTT');
  await group('EndpointMetadata');
  await group('security');
  await expect(selector.locator('option')).toHaveCount(1);
  await back();
  await back();
  await back();
  await group('InterfaceTemplateForHTTP');
  await group('EndpointMetadata');
  await group('securityDefinitions');
  await field(page, 'nosec_sc')
    .getByRole('button', { name: /^Remove / })
    .click();
  await back();
  await group('security');
  await expect(selector).toHaveAttribute('aria-invalid', 'true');
  await expect(field(page, 'security')).toContainText('does not resolve');
  await button(page, 'Undo').click();
  await expect(selector).toHaveValue('nosec_sc');
  const { environment } = await review(page);
  const sm = environment.submodels?.[0];
  const http = sm?.submodelElements?.find((e) => e.idShort === 'InterfaceTemplateForHTTP');
  if (!sm || !http) throw new Error('Review is missing the HTTP interface');
  const security = locate([http], 'security');
  expect(security?.value).toMatchObject([
    {
      value: {
        type: 'ModelReference',
        keys: [
          { type: 'Submodel', value: sm.id },
          ...[
            'InterfaceTemplateForHTTP',
            'EndpointMetadata',
            'securityDefinitions',
            'nosec_sc',
          ].map((value) => ({ type: 'SubmodelElementCollection', value })),
        ],
      },
    },
  ]);
});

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
  expect(locate(environment.submodels?.[0]?.submodelElements ?? [], 'calendar')).toMatchObject({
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
    '<Attribute Name="VendorOnly"/></InternalElement></InternalElement></InstanceHierarchy></CAEXFile>';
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
  await expect(page.locator('.plantLinks')).not.toContainText('VendorOnly');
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
});

test('links a custom endpoint mechanism by its own name and omits an incomplete one', async ({
  page,
}) => {
  const plan = await openPlan(page, '02017@1.2.2');
  const pick = (parent: GuideField, key: string) => {
    const part = parent.children?.find((c) => c.element.idShort === key);
    if (!part) throw new Error('Missing ' + key);
    return part;
  };
  const http = pick(plan.root, 'InterfaceTemplateForHTTP');
  const endpoint = pick(http, 'EndpointMetadata');
  const definitions = pick(endpoint, 'securityDefinitions');
  const base = pick(definitions, 'nosec_sc');
  const scheme = pick(base, 'scheme');
  const custom = (idShort: string, value: string) => ({
    ...base.element,
    idShort,
    semanticId: {
      type: 'ExternalReference',
      keys: [{ type: 'GlobalReference', value: 'urn:example:' + idShort }],
    },
    value: [{ ...scheme.element, value }],
  });
  const security = pick(endpoint, 'security');
  await openFields(page, plan, [
    {
      ...http.element,
      value: [
        {
          ...endpoint.element,
          value: [
            {
              ...definitions.element,
              value: [custom('WorkshopAccess', 'workshop'), custom('Incomplete', ' \ufeff ')],
            },
            { ...security.element, value: [security.children![0].element] },
          ],
        },
      ],
    },
  ]);
  const group = (id: string) => field(page, id).locator('.guideJump').click();
  await group('InterfaceTemplateForHTTP');
  await group('EndpointMetadata');
  await group('securityDefinitions');
  await expect(page.locator('.guideBody')).toContainText(
    'Check the custom definition in All fields'
  );
  await page.getByRole('button', { name: /^Back to / }).click();
  await group('security');
  const select = field(page, 'security').getByRole('combobox');
  await expect(select.locator('option')).toHaveText(['Select a scheme', 'WorkshopAccess']);
  await select.selectOption('WorkshopAccess');
  await saved(page);
  const { environment } = await review(page);
  const rows = environment.submodels![0].submodelElements!;
  expect(locate(rows, 'WorkshopAccess')?.value).toMatchObject([{ value: 'workshop' }]);
  expect(locate(rows, 'Incomplete')?.value).toMatchObject([{ value: ' \ufeff ' }]);
  expect(locate(rows, 'security')?.value).toMatchObject([
    {
      value: {
        keys: [
          { value: 'urn:example:sub' },
          { value: 'InterfaceTemplateForHTTP' },
          { value: 'EndpointMetadata' },
          { value: 'securityDefinitions' },
          { value: 'WorkshopAccess' },
        ],
      },
    },
  ]);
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
  await file.getByLabel('URL', { exact: true }).fill(url);
  const media = file.getByLabel('Media type if known', { exact: true });
  await media.fill('image/png');
  await file.getByRole('button', { name: 'Apply link' }).click();
  await expect(file).toContainText('Check the AutomationML media type');
  await media.clear();
  await file.getByRole('button', { name: 'Apply link' }).click();
  await saved(page);
  const { environment } = await review(page);
  const entry = locate(environment.submodels![0].submodelElements!, 'AutomationMLData');
  expect(entry?.value).toBe(url);
  expect(entry).not.toHaveProperty('contentType');
  expect(visits).toHaveLength(0);
});

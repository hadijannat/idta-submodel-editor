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
  await expect(selector).toHaveAccessibleDescription(/does not resolve/);
  await button(page, 'Undo').click();
  await expect(selector).toHaveValue('nosec_sc');
  await expect(selector).not.toHaveAccessibleDescription(/does not resolve/);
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

test('flags fractions and negatives for an unbounded non-negative integer', async ({ page }) => {
  await start(page, '02017', '1.2.2');
  const input = (await find(page, 'iolv_byteOffset')).first().getByRole('textbox');
  for (const bad of ['1.5', '-3']) {
    await input.fill(bad);
    await expect(input).toHaveAttribute('aria-invalid', 'true');
    await expect(input).toHaveAccessibleDescription(/whole number/);
  }
  await input.fill('0');
  await expect(input).toHaveAttribute('aria-invalid', 'false');
  await expect(input).not.toHaveAccessibleDescription(/whole number/);
  await saved(page);
  const { environment } = await review(page);
  expect(locate(environment.submodels![0].submodelElements!, 'iolv_byteOffset')?.value).toBe('0');
});

import { expect, test } from '@playwright/test';
import type { GuideField, Reference } from '../../../src/studio/types';
import {
  button,
  dialog,
  field,
  locate,
  openFields,
  openPlan,
  review,
  saved,
} from './published-helpers';

test('searches a large interface by local scheme name without changing other references', async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 800 });
  const plan = await openPlan(page, '02017@1.2.2');
  function pick(parent: GuideField, key: string) {
    const item = parent.children?.find((f) => f.element.idShort === key);
    if (!item) throw new Error('Missing ' + key);
    return item;
  }
  const http = pick(plan.root, 'InterfaceTemplateForHTTP');
  const endpoint = pick(http, 'EndpointMetadata');
  const definitions = pick(endpoint, 'securityDefinitions');
  const base = pick(definitions, 'nosec_sc');
  const scheme = pick(base, 'scheme');
  const security = pick(endpoint, 'security');
  const names = Array.from({ length: 1_000 }, (_, i) =>
    i === 0 ? 'basic_sc' : 'Plant_' + String(i).padStart(4, '0')
  );
  function reference(name: string): Reference {
    return {
      type: 'ModelReference',
      keys: [
        { type: 'Submodel', value: 'urn:example:sub' },
        ...['InterfaceTemplateForHTTP', 'EndpointMetadata', 'securityDefinitions', name].map(
          (value) => ({ type: 'SubmodelElementCollection', value })
        ),
      ],
    };
  }
  const refs = names
    .slice(0, 40)
    .map((name) => ({ ...security.children![0].element, value: reference(name) }));
  // Choosing the current target must preserve imported reference metadata.
  refs[1].value = Object.assign(reference(names[1]), {
    referredSemanticId: base.element.semanticId,
  });
  expect(base.element.semanticId).toBeDefined();
  await openFields(page, plan, [
    {
      ...http.element,
      value: [
        {
          ...endpoint.element,
          value: [
            {
              ...definitions.element,
              value: names.map((idShort) => ({
                ...base.element,
                idShort,
                value: [{ ...scheme.element, value: 'nosec' }],
              })),
            },
            { ...security.element, value: refs },
          ],
        },
      ],
    },
  ]);
  const enter = (name: string) => field(page, name).locator('.guideJump').first().click();
  await enter('InterfaceTemplateForHTTP');
  await enter('EndpointMetadata');
  await enter('security');
  const rows = field(page, 'security');
  await expect(rows).toHaveCount(40);
  await expect(rows.locator('option')).toHaveCount(0, { timeout: 3000 });
  const second = rows.nth(1).getByRole('button', { name: /Search schemes/ });
  await second.click();
  await dialog(page).getByRole('button', { name: names[1], exact: true }).click();
  await expect(second).toBeFocused();
  const first = rows.first();
  const search = first.getByRole('button', { name: /Search schemes/ });
  await expect(search).toContainText('basic_sc');
  await search.click();
  const picker = dialog(page);
  await expect(picker.locator('.choice')).toHaveCount(20);
  await expect(picker.getByRole('button', { name: 'basic_sc', exact: true })).toHaveAttribute(
    'aria-pressed',
    'true'
  );
  await picker.getByRole('button', { name: 'Next results' }).click();
  await expect(picker.getByRole('button', { name: 'Plant_0020', exact: true })).toBeVisible();
  const query = picker.getByRole('searchbox');
  await query.fill('no matching ID');
  await expect(picker.getByText('No matches')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(search).toBeFocused();
  await expect(search).toContainText('basic_sc');
  await search.click();
  await query.fill('plant_0001');
  await picker.getByRole('button', { name: 'Plant_0001', exact: true }).click();
  await expect(second).toHaveAttribute('aria-invalid', 'true');
  await expect(second).toHaveAccessibleDescription(/Choose a different scheme/);
  await search.click();
  await query.fill('plant_0999');
  await picker.getByRole('button', { name: 'Plant_0999', exact: true }).click();
  await expect(search).toContainText('Plant_0999');
  await expect(search).toBeFocused();
  await expect(second).not.toHaveAccessibleDescription(/Choose a different scheme/);
  await button(page, 'Undo').click();
  await expect(search).toContainText('Plant_0001');
  await button(page, 'Redo').click();
  await expect(search).toContainText('Plant_0999');
  await search.click();
  await expect(picker.getByRole('button', { name: 'Plant_0999', exact: true })).toHaveAttribute(
    'aria-pressed',
    'true'
  );
  await picker.getByRole('button', { name: 'Clear reference' }).click();
  await expect(search).not.toContainText('Plant_0999');
  await button(page, 'Undo').click();
  await expect(search).toContainText('Plant_0999');
  await saved(page);
  const { environment } = await review(page);
  refs[0].value = reference('Plant_0999');
  expect(locate(environment.submodels![0].submodelElements!, 'security')?.value).toEqual(refs);
});

test('closing Open file cancels each import before it can replace a new selection', async ({
  page,
}) => {
  await page.goto('/studio');
  await button(page, 'Open file').waitFor();
  // Hold just the upload. A normal fetch rejects when its signal is aborted.
  await page.evaluate(() => {
    const fetch = window.fetch;
    window.fetch = (input, init) => {
      const url = new URL(input instanceof Request ? input.url : String(input), location.href);
      if (url.pathname !== '/api/studio/open') return fetch(input, init);
      const signal = init?.signal;
      const purpose = url.searchParams.get('purpose');
      document.body.dataset.pending = purpose ?? '';
      return new Promise<Response>((_, reject) => {
        signal?.addEventListener(
          'abort',
          () => {
            document.body.dataset.pending = 'cancelled';
            reject(signal.reason);
          },
          { once: true }
        );
      });
    };
  });
  for (const [file, purpose] of [
    ['panel.aasx', 'open'],
    ['buyer.zip', 'delivery'],
    ['work.studio.json', 'draft'],
  ]) {
    await button(page, 'Open file').click();
    await dialog(page)
      .locator('input[type=file]')
      .setInputFiles({
        name: file,
        mimeType: 'application/octet-stream',
        buffer: Buffer.from('local test'),
      });
    await expect(page.locator('body')).toHaveAttribute('data-pending', purpose);
    await page.keyboard.press('Escape');
    await expect(dialog(page)).toHaveCount(0);
    await expect(page.locator('body')).toHaveAttribute('data-pending', 'cancelled', {
      timeout: 2000,
    });
  }
});

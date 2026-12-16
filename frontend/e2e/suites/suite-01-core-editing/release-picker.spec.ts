import { expect, test } from '@playwright/test';

const pinned = '/?template=Handover+Documentation&status=published&version=2.0.3';
const versions = '**/api/templates/*/versions*';

test('keeps the active release visible when the version list only offers a newer patch', async ({
  page,
}) => {
  const calls: string[] = [];
  page.on('request', (request) => {
    const url = new URL(request.url());
    if (url.pathname.endsWith('/schema') && request.method() === 'GET')
      calls.push(url.searchParams.get('version') ?? '');
  });
  await page.route(versions, (route) =>
    route.fulfill({
      json: [{ version: '2.0.4', path: '2.0.4', sha: null, latest: true }],
    })
  );
  await page.goto(pinned);
  await expect(page.locator('.template-source .template-version')).toHaveText('v2.0.3');
  const picker = page.getByLabel('Template version', { exact: true });
  await expect(picker).toHaveValue('2.0.3');
  await expect(picker.locator('option:checked')).toHaveText('2.0.3 — in use');
  expect([...new Set(calls)]).toEqual(['2.0.3']);
  await picker.selectOption('2.0.4');
  await expect(page.locator('.template-source .template-version')).toHaveText('v2.0.4');
  await expect(picker).toHaveValue('2.0.4');
  await expect(picker.locator('option[value="2.0.3"]')).toHaveCount(0);
});

test('retrying the list preserves the pinned schema and instance edits', async ({ page }) => {
  let attempts = 0;
  let loads = 0;
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.route(versions, (route) => {
    attempts++;
    if (attempts === 1)
      return route.fulfill({ status: 503, json: { detail: 'Version list offline' } });
    if (attempts === 2) return route.fulfill({ json: [null] });
    return route.continue();
  });
  page.on('request', (request) => {
    if (new URL(request.url()).pathname.endsWith('/schema') && request.method() === 'GET') loads++;
  });
  await page.goto(pinned);
  await expect(page.locator('.template-source .template-version')).toHaveText('v2.0.3');
  const previous = loads;
  const revision = page.getByRole('textbox', { name: 'Revision', exact: true });
  await revision.fill('17');
  const retry = page.getByRole('button', { name: 'Retry version list' });
  const malformedResponse = page.waitForResponse(versions);
  await retry.click();
  await malformedResponse;
  await expect(retry).toBeVisible();
  expect(attempts).toBe(2);
  await expect(revision).toHaveValue('17');
  await retry.click();
  const picker = page.getByLabel('Template version', { exact: true });
  await expect(picker).toHaveValue('2.0.3');
  await expect(picker.locator('option[value="2.0.3"]')).toHaveCount(1);
  await expect(revision).toHaveValue('17');
  expect(previous).toBe(1);
  expect(loads).toBe(previous);
  expect(attempts).toBe(3);
  expect(errors).toEqual([]);
});

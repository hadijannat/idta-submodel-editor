import { expect, test } from '@playwright/test';
import { button, dialog } from './published-helpers';

test('distinguishes IDTA release lines, old patches and Hub identifiers in the catalogue', async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 780 });
  await page.goto('/studio');
  await button(page, 'IDTA catalogue').click();
  const panel = dialog(page);
  const query = panel.getByRole('searchbox');
  const rows = panel.getByRole('listitem');
  for (const [phrase, release] of [
    ['DPP', '02099-1 · v1.0.2'],
    ['02066 PVM', '02066 · v1.0.1'],
    ['Digitales Typenschild v4.0', '02006 · v4.0'],
  ]) {
    await query.fill(phrase);
    await expect(rows, phrase).toHaveCount(1);
    await expect(rows, phrase).toContainText(release);
  }
  await query.fill('02017 v1.2');
  await expect(rows).toHaveCount(1);
  await expect(rows).toContainText('02017 · v1.2.2');
  await query.fill('02017 2.2');
  await expect(rows).toHaveCount(0);
  await expect(button(page, 'Save CSV')).toBeDisabled();
  await query.fill('IDTA02004@2.0.3');
  await expect(rows).toHaveCount(1);
  await expect(rows).toContainText('02004 · v2.0.3 · Earlier patch');
  await query.fill('02011-1');
  await expect(rows).toHaveCount(1);
  await expect(rows).toContainText('02011 · v1.0.3');
  await button(page, 'Compare IDTA website').click();
  await expect(rows).toHaveCount(1);
  await expect(rows).toContainText('02011-1 · v1.0');
  await query.fill('02021@1.1');
  await expect(rows).toHaveCount(1);
  await expect(rows).toContainText('No exact match');
  await button(page, 'Releases').click();
  await expect(rows).toHaveCount(0);
});

test('pasting the shared guide key requests only the selected model', async ({ page }) => {
  const plans: string[] = [];
  page.on('request', (request) => {
    const path = new URL(request.url()).pathname;
    if (path.includes('/api/studio/guides/'))
      plans.push(decodeURIComponent(path.slice(path.lastIndexOf('/') + 1)));
  });
  await page.goto('/studio');
  await button(page, 'New product').click();
  const panel = dialog(page);
  await panel.getByLabel('Product label').fill('Reactor module');
  const query = panel.getByRole('searchbox');
  const choices = panel.locator('.templateChoices .choice');
  await query.fill('02001@1.0.3');
  await expect(choices).toHaveCount(2);
  await expect(panel.locator('.templateChoices .choice[aria-pressed=true]')).toHaveCount(0);
  await expect(button(page, 'Create product')).toBeDisabled();
  await query.fill('02001@1.0.3~pea');
  await expect(choices).toHaveCount(1);
  await expect(choices).toContainText('Process equipment assembly');
  await expect(choices).toHaveAttribute('aria-pressed', 'true');
  await button(page, 'Create product').click();
  await expect(page.locator('.guideStart')).toBeVisible();
  expect([...new Set(plans)]).toEqual(['02001@1.0.3~pea']);
});

test('opens the exact implementation selected by the Hub extension alias', async ({ page }) => {
  await page.goto('/studio');
  await button(page, 'New product').click();
  const panel = dialog(page);
  await panel.getByLabel('Product label').fill('Roller conveyor');
  const query = panel.getByRole('searchbox');
  await query.fill('02011-1@1.1');
  await expect(panel.locator('.templateChoices .choice')).toHaveCount(0);
  await query.fill('02011-1');
  const choice = panel.locator('.templateChoices .choice');
  await expect(choice).toHaveCount(1);
  await expect(choice).toContainText('IEC 81346');
  await expect(choice).toContainText('02011 · v1.0.3');
  await button(page, 'Create product').click();
  await expect(page.locator('.guideStart')).toBeVisible();
  await expect(page.getByText('IDTA 02011 · Version 1.0.3', { exact: true })).toBeVisible();
});

test('finds the guide from its printed specification without confusing parts and patches', async ({
  page,
}) => {
  await page.goto('/studio');
  await button(page, 'New product').click();
  const panel = dialog(page);
  const query = panel.getByRole('searchbox');
  const choices = panel.locator('.templateChoices .choice');
  await panel.getByLabel('Product label').fill('Motor controller');
  for (const [source, expected] of [
    ['IDTA 02011-1-1', '02011 · v1.1.4'],
    ['IDTA-02011-1', '02011 · v1.0.3'],
    ['IDTA 02002-1-0-1', '02002 · v1.0.4'],
    ['IDTA 02012-1-0', '02012 · v1.0.2'],
    ['IDTA 02034-1-0 Submodel_CreationAndClassificationOfMaterial.pdf', '02034 · v1.0.1'],
    ['IDTA_02006 · Version 4.0', '02006 · v4.0'],
    ['IDTA-02035-4', '02035-4 · v1.0.2'],
    ['IDTA-02035-1', '02035-1 · v1.0.1'],
  ]) {
    await query.fill(source);
    await expect(choices, source).toHaveCount(1);
    await expect(choices, source).toContainText(expected);
    await expect(choices, source).toHaveAttribute('aria-pressed', 'true');
  }
  await expect(button(page, 'Create product')).toBeEnabled();
  await query.fill('02002@1.0.1');
  await expect(choices).toHaveCount(0);
  await expect(button(page, 'Create product')).toBeDisabled();
});

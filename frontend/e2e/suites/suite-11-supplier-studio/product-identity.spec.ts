import { expect, test, type Page } from '@playwright/test';
import { button, dialog, review, saved } from './studio-helpers';

const relink = 'Relink the shell to these submodels.';
const serverLinks = 'Each submodel must have one matching shell reference.';

function section(page: Page, name: string) {
  return page
    .getByRole('navigation', { name: 'Editing sections' })
    .getByRole('button', { name: new RegExp('^' + name) });
}

async function ids(page: Page) {
  await section(page, 'Identifiers').click();
  return {
    shell: await page.getByLabel('Shell ID', { exact: true }).inputValue(),
    asset: await page.getByLabel('Global asset ID', { exact: true }).inputValue(),
    nameplate: await page.getByLabel('Digital Nameplate ID', { exact: true }).inputValue(),
    technical: await page.getByLabel('Technical Data ID', { exact: true }).inputValue(),
  };
}

test('leaves links to a repeated submodel ID for explicit repair on a copy and relinks them reversibly', async ({
  page,
}) => {
  await page.goto('/studio');
  await button(page, 'Open example').click();
  await expect(page.getByRole('heading', { name: 'Digital Nameplate' })).toBeVisible();
  await button(page, 'Add submodel').click();
  await dialog(page).getByRole('searchbox').fill('02003');
  await dialog(page).getByRole('button', { name: 'Add submodel' }).click();
  await expect(dialog(page)).toHaveCount(0);

  // Give both submodels one ID. No link can then say which of them it means.
  const original = await ids(page);
  await page.getByLabel('Technical Data ID', { exact: true }).fill(original.nameplate);
  await expect(page.getByText('This ID is already in use.')).toHaveCount(2);
  await expect(page.getByText(relink)).toHaveCount(0);
  await saved(page);

  await button(page, 'Duplicate product').click();
  await dialog(page).getByLabel('Product label').fill('Copied pump');
  await button(page, 'Create copy').click();
  await expect(page.getByLabel('Switch product').locator('option:checked')).toHaveText(
    'Copied pump'
  );
  const copy = await ids(page);
  const fresh = [copy.shell, copy.asset, copy.nameplate, copy.technical];
  expect(new Set(fresh).size).toBe(4);
  for (const value of [original.shell, original.asset, original.nameplate])
    expect(fresh).not.toContain(value);
  await expect(page.getByText('This ID is already in use.')).toHaveCount(0);
  await expect(page.getByText(relink)).toBeVisible();

  // The service reads the copy as the browser sent it and reaches the same conclusion.
  const before = await review(page);
  expect(
    before.environment.assetAdministrationShells![0].submodels!.map((link) => link.keys[0].value)
  ).toEqual([original.nameplate, original.nameplate]);
  expect(before.environment.submodels!.map((sm) => sm.id)).toEqual([
    copy.nameplate,
    copy.technical,
  ]);
  expect(before.report.issues.map((issue) => issue.message)).toContain(serverLinks);
  await button(page, 'Close').click();

  await section(page, 'Identifiers').click();
  await button(page, 'Relink shell to these submodels').click();
  await expect(page.getByText(relink)).toHaveCount(0);
  await button(page, 'Undo').click();
  await expect(page.getByText(relink)).toBeVisible();
  await button(page, 'Redo').click();
  await expect(page.getByText(relink)).toHaveCount(0);
  await saved(page);
  const after = await review(page);
  expect(
    after.environment.assetAdministrationShells![0].submodels!.map((link) => link.keys[0].value)
  ).toEqual([copy.nameplate, copy.technical]);
  expect(after.report.issues.filter((issue) => issue.group === 'identity')).toEqual([]);
  await button(page, 'Close').click();

  // The source product still has the collision it started with.
  await page.getByLabel('Switch product').selectOption({ label: 'Pump P-402' });
  expect(await ids(page)).toEqual({ ...original, technical: original.nameplate });
  await expect(page.getByText('This ID is already in use.')).toHaveCount(2);
});

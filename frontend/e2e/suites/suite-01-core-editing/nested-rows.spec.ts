// SPDX-License-Identifier: MPL-2.0
import { expect, test } from '@playwright/test';
import { openNameplateV4 } from '../../helpers/template-editor';

// A narrow list inside five holders reproduces the lost controls in the
// 3D template. Keep the fixture local to the page and never submit it.
const holders = ['Models', 'Geometry', 'Bounds', 'Frame', 'Axes'];
const language = {
  idShort: 'LanguageItem',
  modelType: 'Property',
  label: 'Language',
  valueType: 'xs:string',
  cardinality: '[1]',
  value: 'en',
  valueId: 'urn:example:english',
  semanticId: 'urn:example:language',
  sourceValueIdConflict: true,
};

function nestedRows() {
  let item: Record<string, unknown> = {
    idShort: 'LanguagesUsedInTheDocumentation',
    label: 'Documentation languages',
    modelType: 'SubmodelElementList',
    typeValueListElement: 'Property',
    valueTypeListElement: 'xs:string',
    orderRelevant: true,
    cardinality: '[0..*]',
    itemTemplate: language,
    items: [language, language],
  };
  for (const idShort of [...holders].reverse()) {
    item = {
      idShort,
      label: idShort,
      modelType: 'SubmodelElementCollection',
      cardinality: '[1]',
      elements: [item],
    };
  }
  return item;
}

test('nested list controls and value ID decisions fit a narrow screen', async ({ page }) => {
  await page.route('**/api/editor/templates/*/schema*', async (route) => {
    const response = await route.fetch();
    const schema = await response.json();
    await route.fulfill({
      response,
      json: { ...schema, elements: [...schema.elements, nestedRows()] },
    });
  });
  await openNameplateV4(page);
  for (const id of holders) {
    const header = page.locator(`.aas-collection[data-id-short="${id}"] > .aas-collection-header`);
    await expect(header).toBeVisible();
    if (await header.getAttribute('aria-expanded') === 'false') await header.press('Enter');
  }
  const list = page.locator('.aas-list[data-id-short="LanguagesUsedInTheDocumentation"]');
  const field = list.getByRole('textbox').first();
  await field.fill('de');
  const remove = list.getByRole('button', { name: 'Remove value ID' });
  await expect(remove).toBeVisible();
  await expect(list.getByRole('button', { name: 'Add item', exact: true })).toBeVisible();
  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 800 });
    await expect(list).toBeVisible();
    const clipped = await list.locator('button, input').evaluateAll((controls) =>
      controls.filter((control) => {
        const rect = control.getBoundingClientRect();
        return rect.left < 0 || rect.right > window.innerWidth ||
          rect.width < 24 || rect.height < 24;
      }).map((control) => control.getAttribute('aria-label') || control.tagName)
    );
    expect(clipped).toEqual([]);
  }
  await remove.press('Enter');
  await expect(field).toBeFocused();
  await field.fill('en');
  await list.getByRole('button', { name: /Restore source value ID/ }).press('Space');
  await expect(field).toBeFocused();
  await expect(remove).toHaveCount(0);
});

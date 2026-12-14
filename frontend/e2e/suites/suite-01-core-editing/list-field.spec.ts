/**
 * List Field Tests
 *
 * Tests for SubmodelElementList editing including adding/removing items,
 * cardinality enforcement, and item ordering.
 */

import { test, expect, type Locator, type Page } from '@playwright/test';
import { openCarbonFootprint, openNameplateV4 } from '../../helpers/template-editor';
import type { FormEditorPage } from '../../pages/form-editor.page';
import { APIClient } from '../../helpers/api-client';
import {
  NAMEPLATE_V4,
  createMinimalNameplateFormData,
  createNameplateMarking,
} from '../../helpers/test-data-factory';

const API_BASE_URL = process.env.VITE_API_URL || 'http://localhost:8000';
const TEST_TEMPLATE = 'Digital Nameplate';
const VIRTUAL_ROW_SELECTOR = ':scope > div > [data-index]';

/** Rows the virtualizer mounted for a list (not items of nested lists). */
function virtualRows(listField: Locator): Locator {
  return listField.locator('.virtualized-list-container').first().locator(VIRTUAL_ROW_SELECTOR);
}

/** The mounted row of a virtualized list at a given item index. */
function virtualRow(listField: Locator, index: number): Locator {
  return listField
    .locator('.virtualized-list-container')
    .first()
    .locator(`:scope > div > [data-index="${index}"]`);
}

async function openVirtualizedList(page: Page) {
  const editor = await openCarbonFootprint(page);
  const listField = editor.getListField('ProductCarbonFootprints');
  // The rows have nested lists, each with its own add button.
  const header = listField.locator(':scope > .aas-list-header');
  const addButton = header.getByRole('button', { name: 'Add item' });
  const totalItems = 23;
  await expect(listField.locator(':scope > .aas-list-items > .aas-list-item')).toHaveCount(1);
  for (let i = 1; i < totalItems; i++) {
    await addButton.click();
  }
  await expect(header.locator('.aas-list-count')).toHaveText(`(${totalItems} items)`);
  await expect(listField.locator('.virtualized-list-container')).toBeVisible();
  return { listField, addButton, totalItems };
}

async function findLastVisibleEditableListItem(
  listField: Locator
): Promise<{ control: Locator; index: number } | null> {
  // Only rows of this list: items of lists nested inside a row have their
  // own indexes and would be mistaken for rows of the outer list.
  const visibleItems = virtualRows(listField);
  const visibleItemCount = await visibleItems.count();

  for (let i = visibleItemCount - 1; i >= 0; i--) {
    const candidate = visibleItems.nth(i);
    const control = candidate.locator('input, textarea').first();
    const isVisible = await control.isVisible().catch(() => false);

    if (!isVisible) {
      continue;
    }

    const index = Number((await candidate.getAttribute('data-index')) ?? '-1');
    if (index >= 0) {
      return {
        control: virtualRow(listField, index).locator('input, textarea').first(),
        index,
      };
    }
  }

  return null;
}

async function getVisibleTextControlValueAtIndex(
  listField: Locator,
  targetIndex: number
): Promise<string | null> {
  const control = virtualRow(listField, targetIndex).locator('input, textarea').first();
  const isVisible = await control.isVisible().catch(() => false);
  if (!isVisible) {
    return null;
  }

  return await control.inputValue();
}

test.describe('List Fields', () => {
  test.describe('Nameplate markings', () => {
    let editor: FormEditorPage;
    let list: Locator;
    let items: Locator;

    test.beforeEach(async ({ page }) => {
      editor = await openNameplateV4(page);
      list = editor.getListField('Markings');
      items = list.locator('.aas-list-item');
      await expect(items).toHaveCount(1);
    });

    test('can add item to list field', async () => {
      await editor.addListItem('Markings');
      await expect(items).toHaveCount(2);
      await expect(items.last().locator('[data-id-short="MarkingFile"]')).toBeVisible();
    });

    test('can add multiple items to list', async () => {
      for (let i = 0; i < 3; i++) {
        await editor.addListItem('Markings');
      }
      await expect(items).toHaveCount(4);
    });

    test('can remove item from list field', async () => {
      await items.first().getByRole('button', { name: 'Remove item' }).click();
      await expect(items).toHaveCount(0);
      await expect(list.locator('.aas-list-empty')).toBeVisible();
    });

    test('removing a marking preserves the other marking', async () => {
      await editor.addListItem('Markings');
      const types = list.locator('[data-id-short="TypeOfConformityRegulation"] input');
      await types.first().fill('First');
      await types.last().fill('Second');
      await items.first().getByRole('button', { name: 'Remove item' }).click();
      await expect(items).toHaveCount(1);
      await expect(types).toHaveValue('Second');
    });

    test('can edit values in list items', async () => {
      await editor.addListItem('Markings');
      const types = list.locator('[data-id-short="TypeOfConformityRegulation"] input');
      await types.last().fill('Test marking');
      await expect(types.last()).toHaveValue('Test marking');
      await expect(types.first()).toHaveValue('');
    });

    test('list item values persist', async () => {
      await editor.fillProperty('TypeOfConformityRegulation', 'Persistent marking');
      await editor.goToStep('export');
      await editor.goToStep('fill-fields');
      await expect(editor.getFieldInput('TypeOfConformityRegulation')).toHaveValue('Persistent marking');
    });

    test('an empty optional list can receive a new marking', async () => {
      await items.first().getByRole('button', { name: 'Remove item' }).click();
      await expect(items).toHaveCount(0);
      await editor.addListItem('Markings');
      await expect(items).toHaveCount(1);
      await expect(editor.getFieldInput('TypeOfConformityRegulation')).toBeEditable();
    });
  });

  test.describe('Virtualized lists', () => {
    test('uses virtualized rendering when item count exceeds threshold', async ({ page }) => {
      const { listField, totalItems } = await openVirtualizedList(page);

      // Count the rows the virtualizer mounted for this list. Items of lists
      // nested inside a row carry the same class and must not be counted.
      const visibleItems = virtualRows(listField);
      const visibleItemCount = await visibleItems.count();
      expect(visibleItemCount).toBeGreaterThan(0);
      expect(visibleItemCount).toBeLessThan(totalItems);

      const firstVisibleInput = visibleItems.first().locator('input, textarea').first();
      await expect(firstVisibleInput).toBeVisible();
      await firstVisibleInput.fill('Virtualized Item Value');
      await expect(firstVisibleInput).toHaveValue('Virtualized Item Value');
    });

    test('preserves tail item state when scrolling and appending in a virtualized list', async ({ page }) => {
      const { listField, addButton, totalItems } = await openVirtualizedList(page);
      const virtualizedContainer = listField.locator('.virtualized-list-container');
      await virtualizedContainer.evaluate((element) => {
        element.scrollTop = element.scrollHeight;
      });
      await expect(virtualRow(listField, totalItems - 1)).toBeAttached();

      // Count the rows the virtualizer mounted for this list. Items of lists
      // nested inside a row carry the same class and must not be counted.
      const visibleItems = virtualRows(listField);
      const visibleItemCount = await visibleItems.count();
      expect(visibleItemCount).toBeGreaterThan(0);
      expect(visibleItemCount).toBeLessThan(totalItems);

      const tailEditableItem = await findLastVisibleEditableListItem(listField);
      if (!tailEditableItem) {
        throw new Error('Expected an editable row at the end of ProductCarbonFootprints');
      }

      const tailScrollTop = await virtualizedContainer.evaluate((element) => element.scrollTop);
      const { control: tailControl, index: tailIndex } = tailEditableItem;
      const sentinelValue = `Tail Sentinel Value ${tailIndex}`;
      await tailControl.fill(sentinelValue);
      await expect(tailControl).toHaveValue(sentinelValue);

      await addButton.click();
      await expect(listField.locator('.aas-list-count').first()).toContainText(`(${totalItems + 1} items)`);

      await virtualizedContainer.evaluate(
        (element, scrollTop) => {
          element.scrollTop = scrollTop;
        },
        tailScrollTop
      );

      const updatedVisibleCount = await visibleItems.count();
      expect(updatedVisibleCount).toBeGreaterThan(0);
      expect(updatedVisibleCount).toBeLessThan(totalItems + 1);

      await expect
        .poll(async () => {
          await virtualizedContainer.evaluate(
            (element, scrollTop) => {
              element.scrollTop = scrollTop;
            },
            tailScrollTop
          );
          return getVisibleTextControlValueAtIndex(listField, tailIndex);
        })
        .toBe(sentinelValue);
    });
  });

  test('an empty value in a required list item blocks validation', async ({ page }) => {
    const editor = await openCarbonFootprint(page);
    await editor.validateButton.click();
    const errors = page.locator('.validation-result .validation-error');
    await expect(errors.filter({ hasText: 'ProductCarbonFootprints[0].PcfCalculationMethods[0]' }))
      .toContainText(/required/i);
  });
});

test.describe('Export Integration', () => {
  test('list items appear in exported data', async ({ request }) => {
    const api = new APIClient(request, API_BASE_URL);

    const markings = [createNameplateMarking('Test A'), createNameplateMarking('Test B')];
    const formData = { ...createMinimalNameplateFormData(), Markings: markings };
    const exportedJson = await api.exportJson(TEST_TEMPLATE, formData, NAMEPLATE_V4);

    expect(exportedJson).toMatchObject({
      submodels: [{
        submodelElements: expect.arrayContaining([
          expect.objectContaining({
            idShort: 'Markings',
            value: markings.map(({ TypeOfConformityRegulation, MarkingFile }) =>
              expect.objectContaining({
                value: expect.arrayContaining([
                  expect.objectContaining({
                    idShort: 'TypeOfConformityRegulation',
                    value: TypeOfConformityRegulation,
                  }),
                  expect.objectContaining({ idShort: 'MarkingFile', ...MarkingFile }),
                ]),
              })
            ),
          }),
        ]),
      }],
    });
  });
});

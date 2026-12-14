import { expect, type Page } from '@playwright/test';
import { FormEditorPage } from '../pages/form-editor.page';
import { TemplateSelectorPage } from '../pages/template-selector.page';
import { CARBON_FOOTPRINT, NAMEPLATE_V4 } from './test-data-factory';

async function openTemplate(page: Page, name: string, version: string) {
  const selector = new TemplateSelectorPage(page);
  await selector.goto();
  await selector.searchAndSelectTemplate(name);

  const main = page.getByRole('main');
  await expect(main.locator('.template-summary-subtitle')).toHaveText(name, { ignoreCase: true });
  const choice = main.getByRole('combobox', { name: 'Template version' });
  await choice.selectOption(version);
  await expect(choice).toHaveValue(version);
  await expect(main.locator('.template-source .template-version')).toHaveText(`v${version}`);

  const editor = new FormEditorPage(page);
  await editor.waitForFormReady();
  await editor.goToStep('fill-fields');
  return editor;
}

export async function openNameplateV4(page: Page) {
  const editor = await openTemplate(page, 'Digital Nameplate', NAMEPLATE_V4.version);
  await expect(editor.getFieldInput('UniqueProductIdentifier')).toBeVisible();
  return editor;
}

export function openCarbonFootprint(page: Page) {
  return openTemplate(page, 'Carbon Footprint', CARBON_FOOTPRINT.version);
}

// Nameplate 4.0 has no integer property. The editor adds an xs:int in its PCF activity list.
export async function openIntegerProperty(page: Page) {
  const editor = await openCarbonFootprint(page);
  await editor.addListItem('PCFActivities');
  const field = editor.getField('EmissionFactorYear');
  const input = field.getByRole('spinbutton');
  await expect(input).toBeVisible();
  return { field, input };
}

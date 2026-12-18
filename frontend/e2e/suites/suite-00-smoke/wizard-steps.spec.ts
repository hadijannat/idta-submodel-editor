// SPDX-License-Identifier: MPL-2.0
/**
 * Wizard steps open only when they can, and a step whose tool is switched off
 * while it is on screen can be left.
 *
 * These run on every PR because no unit test renders the classic editor.
 */

import { test, expect, type Page } from '@playwright/test';
import { openNameplateV4 } from '../../helpers/template-editor';

// The dataspace tool needs configured services, and the backend applies its switch
// to the tool list only when it restarts. Here the tool list follows the switch at
// once, which is what the editor sees after such a restart.
// The passport step that follows it is off by default. `passport` reports it as on.
async function controlDataspace(page: Page, passport = false) {
  let enabled = true;
  const reason = (flag: string) => `Feature flag '${flag}' is disabled.`;
  await page.route('**/api/tools/manifest', async (route) => {
    const response = await route.fetch();
    const tools: Record<string, unknown>[] = await response.json();
    await route.fulfill({
      response,
      json: tools.map((tool) => {
        if (tool.id === 'dpp-builder')
          return {
            ...tool,
            enabled: passport,
            initialized: passport,
            disabled_reason: passport ? null : reason('dpp_enabled'),
          };
        if (tool.id !== 'dataspace-connector') return tool;
        return {
          ...tool,
          enabled,
          initialized: enabled,
          disabled_reason: enabled ? null : reason('dataspace_enabled'),
        };
      }),
    });
  });
  await page.route('**/api/settings/features', async (route) => {
    if (route.request().method() !== 'PUT') return route.fallback();
    enabled = !!route.request().postDataJSON().dataspace_enabled;
    await route.fulfill({ json: { dataspace_enabled: enabled } });
  });
}

const step = (page: Page, title: string) =>
  page.locator('.wizard-stepper button.wizard-step', { hasText: title });
const activeStep = (page: Page) =>
  page.locator('.wizard-stepper button.wizard-step.active .wizard-step-title');

async function switchOffCurrentStep(page: Page, passport = false) {
  await controlDataspace(page, passport);
  await openNameplateV4(page);
  await step(page, 'Dataspace Publishing').click();
  await expect(activeStep(page)).toHaveText('Dataspace Publishing');
  await page.getByRole('button', { name: 'Disable', exact: true }).click();
  const panel = page.locator('.wizard-panel');
  await expect(
    panel.getByRole('heading', { name: 'Dataspace Connector is unavailable' })
  ).toBeVisible();
  await expect(step(page, 'Dataspace Publishing')).toBeDisabled();
  return panel;
}

for (const viewport of [
  { width: 1280, height: 720 },
  { width: 390, height: 844 },
]) {
  test(`Back leaves a step that was switched off at ${viewport.width} px`, async ({ page }) => {
    await page.setViewportSize(viewport);
    const panel = await switchOffCurrentStep(page);
    await panel.getByRole('button', { name: 'Back', exact: true }).focus();
    await page.keyboard.press('Enter');
    await expect(activeStep(page)).toHaveText('Review & Export');
  });
}

test('Skip leads to the step after the one that was switched off', async ({ page }) => {
  const panel = await switchOffCurrentStep(page, true);
  await panel.getByRole('button', { name: 'Skip', exact: true }).click();
  await expect(activeStep(page)).toHaveText('DPP Builder');
});

test('offers no Skip when no step follows the one that was switched off', async ({ page }) => {
  const panel = await switchOffCurrentStep(page);
  await expect(panel.getByRole('button', { name: 'Back', exact: true })).toBeVisible();
  await expect(panel.getByRole('button', { name: 'Skip', exact: true })).toHaveCount(0);
});

test('keeps later steps closed until a template is chosen', async ({ page }) => {
  await controlDataspace(page);
  await page.goto('/');
  const steps = page.locator('.wizard-stepper button.wizard-step');
  await expect(step(page, 'Dataspace Publishing')).toBeVisible();
  await expect(steps.and(page.locator(':enabled'))).toHaveText([/Choose Template/]);

  await openNameplateV4(page);
  await expect(step(page, 'Fill Required Fields')).toBeEnabled();
  await expect(step(page, 'Dataspace Publishing')).toBeEnabled();
});

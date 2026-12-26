// SPDX-License-Identifier: MPL-2.0
/** Move through actual tab stops. The OS file chooser supplies the synthetic file. */
import assert from 'node:assert/strict';
import { expect } from '@playwright/test';

export const keys = {
  jumps: {},
  actions: 0,
  tabs: 0,
  longestPath: 0,
  fileChoosers: 0,
  textEntries: 0,
};

async function visibleControl(locator) {
  // A sticky header or a clipped dialog can cover a focused control even when
  // Playwright considers the element visible. Check it without scrolling it.
  return locator.evaluate(async (el) => {
    await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    const rect = el.getBoundingClientRect();
    const left = Math.max(0, rect.left);
    const right = Math.min(innerWidth, rect.right);
    const top = Math.max(0, rect.top);
    const bottom = Math.min(innerHeight, rect.bottom);
    const shown =
      right > left &&
      bottom > top &&
      [0.2, 0.5, 0.8].some((fx) =>
        [0.2, 0.5, 0.8].some((fy) => {
          const node = document.elementFromPoint(
            left + (right - left) * fx,
            top + (bottom - top) * fy
          );
          return (
            node && (node === el || el.contains(node) || node.closest('label')?.control === el)
          );
        })
      );
    return {
      shown,
      top: Math.round(rect.top),
      bottom: Math.round(rect.bottom),
      height: innerHeight,
    };
  });
}

export async function reach(locator) {
  await locator.waitFor();
  await expect(locator).toBeEnabled();
  const page = locator.page();
  for (let count = 0; count <= 300; count += 1) {
    if (await locator.evaluate((el) => document.activeElement === el)) {
      const result = await visibleControl(locator);
      if (!result.shown) {
        process.stderr.write('Focus ' + JSON.stringify(result) + ' ' + locator.toString() + '\n');
        throw new Error('Keyboard focus is obscured.');
      }
      keys.actions += 1;
      keys.tabs += count;
      keys.longestPath = Math.max(keys.longestPath, count);
      return;
    }
    await page.keyboard.press('Tab');
  }
  throw new Error('Keyboard could not reach ' + locator.toString());
}

export async function typeValue(locator, text) {
  await reach(locator);
  const keyboard = locator.page().keyboard;
  await keyboard.press('ControlOrMeta+a');
  await keyboard.type(text);
  await expect(locator).toHaveValue(text);
  keys.textEntries += 1;
}

export async function chooseFile(field, data) {
  const button = field.locator('xpath=preceding-sibling::*[1][self::button]');
  const page = button.page();
  // Subscribe before tabbing. Chromium can otherwise cancel the native picker
  // before Playwright has enabled interception for the first file on a page.
  const [dialog] = await Promise.all([
    page.waitForEvent('filechooser'),
    (async () => {
      await reach(button);
      await page.keyboard.press('Enter');
    })(),
  ]);
  assert.ok(await field.evaluate((el, opened) => el === opened, dialog.element()));
  await dialog.setFiles(data);
  keys.fileChoosers += 1;
}

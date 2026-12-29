// SPDX-License-Identifier: MPL-2.0
import { expect, test } from '@playwright/test';

test('reviewing a replacement is reversible and keeps the selected name local', async ({ page, browserName }) => {
  const logo = {
    name: 'local-logo.png',
    mimeType: 'image/png',
    buffer: Buffer.from(
      'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=',
      'base64'
    ),
  };
  await page.goto('/?template=Technical_Data&status=published&version=2.0.3');
  await page.getByRole('button', { name: /Fill Required Fields/i }).first().click();
  const url = 'https://example.invalid/original.jpg';
  const base = 'elements.GeneralInformation.elements.CompanyLogo.';
  const path = page.locator('[name="' + base + 'value"]');
  const media = page.locator('[name="' + base + 'contentType"]');
  await path.fill(url);
  await media.fill('image/jpeg');
  const picker = page.getByLabel('Attach a file for Company logo');
  const dialog = page.getByRole('dialog', { name: 'Change the file reference for Company logo?' });
  const keep = dialog.getByRole('button', { name: 'Keep current reference' });
  const accept = dialog.getByRole('button', { name: 'Use new reference' });
  const posted: string[] = [];
  page.on('request', request => {
    if (request.method() === 'POST') posted.push(request.postData() || '');
  });
  await picker.focus();
  await picker.setInputFiles(logo);
  await expect(keep).toBeFocused();
  await expect(path).toHaveValue(url);
  await expect(media).toHaveValue('image/jpeg');
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await expect(picker).toBeFocused();
  await expect(path).toHaveValue(url);
  await page.setViewportSize({ width: 320, height: 355 });
  await picker.setInputFiles(logo);
  await expect(keep).toBeFocused();
  const values = dialog.locator('dd');
  await expect(values.nth(0)).toHaveText(url);
  await expect(values.nth(1)).toHaveText('image/jpeg');
  await expect(values.nth(2)).toHaveText(/^\/aasx\/files\/attachment-[\w-]+\.png$/);
  await expect(values.nth(3)).toHaveText('image/png');
  const proposed = await values.nth(2).innerText();
  expect(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
  // macOS WebKit uses Option-Tab to include buttons in keyboard navigation.
  await page.keyboard.press(browserName === 'webkit' && process.platform === 'darwin'
    ? 'Alt+Tab' : 'Tab');
  await expect(accept).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(dialog).toHaveCount(0);
  const remove = page.getByRole('button', { name: 'Remove attachment for Company logo' });
  await expect(remove).toBeFocused();
  await expect(path).toHaveValue(proposed);
  await expect(media).toHaveValue('image/png');
  expect(posted.join('')).not.toContain(logo.name);
  expect(posted.join('')).not.toContain(logo.buffer.toString('base64'));
  await remove.click();
  await expect(picker).toBeVisible();
  await expect(path).toHaveValue(proposed);
});

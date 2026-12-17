// SPDX-License-Identifier: MPL-2.0
import { expect, test } from '@playwright/test';
import { button } from './studio-helpers';

test('makes the project notice and source accessible in both web applications', async ({
  page,
}) => {
  const path = '/studio-assets/project-notice.txt';
  const notice = page.getByRole('link', { name: 'Licence and source', exact: true });
  for (const entry of ['/', '/studio']) {
    await page.goto(entry);
    await expect(notice).toBeVisible();
    await expect(notice).toHaveAttribute('href', path);
  }

  await button(page, 'Switch to German').click();
  const link = page.getByRole('link', { name: 'Lizenz und Quellcode' });
  await expect(link).toHaveAttribute('href', path);
  const [popup] = await Promise.all([page.waitForEvent('popup'), link.click()]);
  await expect(popup.locator('body')).toContainText('Mozilla Public');
  await expect(popup.locator('body')).toContainText(
    'https://github.com/hadijannat/idta-submodel-editor'
  );
  await expect(popup.locator('body')).toContainText('MIT License');
  await expect(popup.locator('body')).toContainText('CC BY 4.0');
  await popup.close();
});

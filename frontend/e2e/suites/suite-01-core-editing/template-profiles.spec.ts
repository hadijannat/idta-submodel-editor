// SPDX-License-Identifier: MPL-2.0
import { expect, test } from '@playwright/test';

const releases = [
  ['02023', 'Carbon Footprint', '1.0.3'],
  ['02035-3', 'Digital Battery Passport~3_Product Carbon Footprint', '1.0.2'],
  ['02004', 'Handover Documentation', '2.0.4'],
  ['02035-2', 'Digital Battery Passport~2_Handover Documentation', '1.0.2'],
] as const;

for (const [number, template, version] of releases) {
  test('uses the pinned profile for ' + number, async ({ page }) => {
    const query = new URLSearchParams({ template, status: 'published', version });
    const schema = page.waitForResponse((response) =>
      new URL(response.url()).pathname.endsWith('/schema')
    );
    await page.goto('/?' + query);
    const body = await (await schema).json();
    expect(body.validationProfile).toEqual({ number, versions: [version], sha256: body.templateSha256 });
    await expect(page.locator('.template-source .template-version')).toHaveText('v' + version);
    const tools = page.getByRole('button', { name: /^PCF Tools/ });
    await page.getByRole('button', { name: /Fill Required Fields/i }).first().click();
    if (number === '02023') {
      await expect(tools).toBeVisible();
      await expect(page.locator('.pcf-panel-container')).toHaveCount(1);
    } else {
      expect(body.pcfActivityListInjected).toBeFalsy();
      await expect(tools).toHaveCount(0);
      await expect(page.locator('.pcf-panel-container')).toHaveCount(0);
    }
  });
}

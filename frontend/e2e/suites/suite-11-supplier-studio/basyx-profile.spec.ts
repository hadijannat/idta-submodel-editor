// SPDX-License-Identifier: MPL-2.0
import { test, expect } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { readFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import path from 'node:path';
import { button, dialog, download, review } from './studio-helpers';

const digest = (x: Buffer) => createHash('sha256').update(x).digest('hex');
const generator = 'tests.studio_battery';
const saveReport = 'Save report';
const saveProduct = 'Download AASX';

test('opts a Loopline product into BaSyx Java order flags without changing the original', async ({
  page,
}, testInfo) => {
  const backend = path.resolve(process.cwd(), '..', 'backend');
  const venv = path.join(backend, '.venv', 'bin', 'python');
  const python = existsSync(venv) ? venv : 'python';
  const out = testInfo.outputPath('loopline');
  execFileSync(python, ['-m', generator, out], { cwd: backend, stdio: 'inherit' });
  const original = await readFile(path.join(out, 'aas-3.1-json.aasx'));

  await page.goto('/studio');
  await button(page, 'Open file').click();
  await dialog(page).locator('input[type=file]').setInputFiles({
    name: 'loopline.aasx',
    buffer: original,
    mimeType: 'application/asset-administration-shell-package',
  });
  await button(page, 'Open as new draft').click();

  const first = await review(page);
  const ordinary = first.report.sha256;
  expect(ordinary).toBe(digest(original));
  const receipt = JSON.parse((await download(page, saveReport)).toString());
  expect(receipt.report.sha256).toBe(ordinary);

  const optIn = dialog(page).getByRole('checkbox', { name: /BaSyx Java/ });
  await expect(optIn).not.toBeChecked();
  const [response] = await Promise.all([
    page.waitForResponse(
      (r) => r.url().endsWith('/api/studio/review') && r.request().method() === 'POST'
    ),
    optIn.check(),
  ]);
  expect(response.ok()).toBe(true);
  const flagged = await response.json();
  await expect(dialog(page).getByText(/Order flags made explicit/)).toContainText('15');
  expect(flagged.sha256).not.toBe(ordinary);

  const product = await download(page, saveProduct);
  expect(digest(product)).toBe(flagged.sha256);
  await expect(dialog(page)).toHaveCount(0);

  const again = await review(page);
  await expect(optIn).not.toBeChecked();
  expect(again.report.sha256).toBe(ordinary);
});

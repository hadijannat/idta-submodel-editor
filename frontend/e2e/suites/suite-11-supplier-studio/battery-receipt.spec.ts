// SPDX-License-Identifier: MPL-2.0
import { test, expect } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { readFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import path from 'node:path';
import { button, dialog, download } from './studio-helpers';

const digest = (x: Buffer) => createHash('sha256').update(x).digest('hex');
const name = 'aas-3.1-json';

test('inspects eight generated guides and refuses a changed passport ID · ' + name, async ({ page }, testInfo) => {
  const backend = path.resolve(process.cwd(), '..', 'backend');
  const venv = path.join(backend, '.venv', 'bin', 'python');
  const python = existsSync(venv) ? venv : 'python';
  const out = testInfo.outputPath('battery');
  execFileSync(python, ['-m', 'tests.studio_battery', out], { cwd: backend, stdio: 'inherit' });

  const file = (suffix: string) => readFile(path.join(out, name + suffix));
  const order = await file('.request.json');
  const zip = await file('.buyer.zip');
  const product = await file('.aasx');
  expect(order).toEqual(await readFile(path.join(backend, 'tests/fixtures/battery/buyer.request.json')));

  const original = JSON.parse(order.toString());
  expect(original.guides.length).toBe(8);
  expect(original.guides.reduce((n: number, g: { rules: unknown[] }) => n + g.rules.length, 0)).toBe(18);

  await page.goto('/studio');
  await button(page, 'Inspect delivery').click();
  const choose = dialog(page).locator('input[type=file]');
  await choose.first().setInputFiles({ name: 'original.json', buffer: order, mimeType: 'application/json' });
  await choose.last().setInputFiles({ name: 'delivery.zip', buffer: zip, mimeType: 'application/zip' });
  await button(page, 'Inspect files').click();
  await expect(dialog(page).getByRole('heading', { name: 'Passed with advice', exact: true })).toBeVisible();

  const report = JSON.parse((await download(page, 'Save inspection')).toString());
  expect(report).toMatchObject({
    passed: true,
    requestMatch: 'matched',
    original: { sha256: digest(order) },
    input: { kind: 'zip', sha256: digest(zip) },
    sha256: digest(product),
    reader: { status: 'passed', attachments: 4 },
  });
  expect(report.requirements.length).toBe(8);

  const changed = original;
  const wrong = ['urn:example:dpp:other'];
  expect(changed.guides[7].rules[0].values).not.toEqual(wrong);
  changed.guides[7].rules[0].values = wrong;
  await choose.first().setInputFiles({
    name: 'different.json',
    buffer: Buffer.from(JSON.stringify(changed)),
    mimeType: 'application/json',
  });

  await expect(button(page, 'Save inspection')).toHaveCount(0);
  await expect(dialog(page).getByRole('heading', { name: 'Passed with advice', exact: true })).toHaveCount(0);

  await button(page, 'Inspect files').click();
  await expect(dialog(page).getByRole('heading', { name: 'Delivery blocked', exact: true })).toBeVisible();
  const blocked = JSON.parse((await download(page, 'Save inspection')).toString());
  expect(blocked).toMatchObject({
    passed: false,
    requestMatch: 'different',
    sha256: digest(product),
  });
});

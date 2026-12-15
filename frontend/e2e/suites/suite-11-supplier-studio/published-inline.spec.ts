import { readFile } from 'node:fs/promises';
import { expect, test } from '@playwright/test';
import type { Environment } from '../../../src/studio/types';
import {
  button,
  dialog,
  elements,
  field,
  find,
  locate,
  members,
  review,
  saved,
  start,
} from './published-helpers';

test('keeps staged bytes and the edited media type when a sibling changes', async ({ page }) => {
  await start(page, '02047');
  const first = await find(page, 'TypeSpecification');
  const second = field(page, 'PhysicalParameters');
  const original = Buffer.from('{"series":"MX-1"}');
  const sibling = Buffer.from('{"weight":3}');
  await first.getByLabel('Select inline data').setInputFiles({
    name: 'model.json',
    mimeType: 'application/octet-stream',
    buffer: original,
  });
  const media = first.getByLabel('Confirm media type');
  await media.fill('application/json');
  await second.getByLabel('Select inline data').setInputFiles({
    name: 'weight.json',
    mimeType: 'application/json',
    buffer: sibling,
  });
  await second.getByRole('button', { name: 'Use these bytes' }).click();
  await saved(page);
  await expect(first).toContainText('model.json');
  await expect(media).toHaveValue('application/json');
  await expect(first.getByRole('button', { name: 'Clear data' })).toHaveCount(0);
  await first.getByRole('button', { name: 'Use these bytes' }).click();
  // Undo on the same field changes only the bytes, keeping its name and type.
  const input = first.getByLabel('Select inline data');
  await input.setInputFiles({ name: 'new.json', mimeType: 'application/json', buffer: sibling });
  await first.getByRole('button', { name: 'Use these bytes' }).click();
  await input.setInputFiles({
    name: 'pending.json',
    mimeType: 'application/json',
    buffer: sibling,
  });
  await expect(first).toContainText('pending.json');
  await button(page, 'Undo').click();
  await expect(first).not.toContainText('pending.json');
  await expect(first).toContainText(original.length + ' bytes · application/json');
  await saved(page);
  await page.reload();
  await find(page, 'TypeSpecification');
  const { environment } = await review(page);
  for (const [name, data] of [
    ['TypeSpecification', original],
    ['PhysicalParameters', sibling],
  ] as const) {
    expect(locate(elements(environment), name)).toMatchObject({
      modelType: 'Blob',
      contentType: 'application/json',
      value: data.toString('base64'),
    });
  }
});

test('a staged replacement never moves to a different drawing after a row removal', async ({
  page,
}) => {
  await start(page, '02032');
  const drawings = await find(page, 'Drawing__00__');
  const drawing = {
    name: 'drawing.json',
    mimeType: 'application/json',
    buffer: Buffer.from('{"drawing":"D1"}'),
  };
  const first = drawings.first();
  await first.getByLabel('Select inline data').setInputFiles(drawing);
  await first.getByRole('button', { name: 'Use these bytes' }).click();
  await first.getByRole('button', { name: 'Add another' }).click();
  await expect(drawings).toHaveCount(2);
  const second = drawings.nth(1);
  // Identical stored bytes must not conceal a change of destination.
  await second.getByLabel('Select inline data').setInputFiles(drawing);
  await second.getByRole('button', { name: 'Use these bytes' }).click();
  await first.getByLabel('Select inline data').setInputFiles({
    ...drawing,
    name: 'replacement.json',
    buffer: Buffer.from('{"drawing":"pending"}'),
  });
  await expect(first).toContainText('replacement.json');
  await first.getByRole('button', { name: /^Remove / }).click();
  await expect(drawings).toHaveCount(1);
  await expect(first).not.toContainText('replacement.json');
  await expect(first.getByRole('button', { name: 'Use these bytes' })).toHaveCount(0);
  await expect(first.getByRole('button', { name: 'Clear data' })).toBeVisible();
  await first.getByLabel('Select inline data').setInputFiles(drawing);
  await expect(first.getByLabel('Confirm media type')).toBeVisible();
  await button(page, 'Undo').click();
  await expect(drawings).toHaveCount(2);
  await expect(first.getByLabel('Confirm media type')).toHaveCount(0);
  await expect(second.getByLabel('Confirm media type')).toHaveValue('application/json');
  await button(page, 'Redo').click();
  await expect(drawings).toHaveCount(1);
  await expect(first.getByLabel('Confirm media type')).toHaveValue('application/json');
});

test('undoing a removed endpoint cannot transfer a pending certificate to another parent', async ({
  page,
}) => {
  await start(page, '02009');
  const list = field(page, 'EndpointDescriptions');
  const endpoint = field(page, 'EndpointUri').getByRole('textbox');
  const back = page.getByRole('button', { name: /^Back to / });
  const certificate = field(page, 'ServerCertificate');
  const uriA = 'opc.tcp://example.org/a';
  const uriB = 'opc.tcp://example.org/b';
  await list.locator('.guideJump').click();
  await list.locator('.guideJump').click();
  await endpoint.fill(uriA);
  await back.click();
  await list.getByRole('button', { name: 'Add another' }).click();
  await list.nth(1).locator('.guideJump').click();
  await endpoint.fill(uriB);
  await back.click();
  await list
    .first()
    .getByRole('button', { name: /^Remove / })
    .click();
  await expect(list).toHaveCount(1);
  await list.locator('.guideJump').click();
  await expect(endpoint).toHaveValue(uriB);
  const stage = async (name: string) => {
    await certificate.getByLabel('Select inline data').setInputFiles({
      name,
      mimeType: 'application/octet-stream',
      buffer: Buffer.from('synthetic-' + name),
    });
    await expect(certificate).toContainText(name);
  };
  await stage('for-b.bin');
  await button(page, 'Undo').click();
  await expect(endpoint).toHaveValue(uriA);
  await expect(certificate.getByRole('button', { name: 'Use these bytes' })).toHaveCount(0);
  await stage('for-a.bin');
  await button(page, 'Redo').click();
  await expect(endpoint).toHaveValue(uriB);
  await expect(certificate.getByRole('button', { name: 'Use these bytes' })).toHaveCount(0);
  await button(page, 'Undo').click();
  await expect(endpoint).toHaveValue(uriA);
  const { environment } = await review(page);
  const items = members(locate(elements(environment), 'EndpointDescriptions'));
  expect(items.map((row) => locate([row], 'EndpointUri')?.value)).toEqual([uriA, uriB]);
  expect(locate(items, 'ServerCertificate')).toBeUndefined();
});

test('a pending certificate in an empty list cannot follow Undo into an existing endpoint', async ({
  page,
}) => {
  await start(page, '02009');
  const list = field(page, 'EndpointDescriptions');
  await list.locator('.guideJump').click();
  await list.locator('.guideJump').click();
  const endpoint = field(page, 'EndpointUri').getByRole('textbox');
  await endpoint.fill('opc.tcp://example.org/previous');
  await page.getByRole('button', { name: /^Back to / }).click();
  await list.getByRole('button', { name: /^Remove / }).click();
  const certificate = await find(page, 'ServerCertificate');
  await expect(endpoint).toHaveValue('');
  await certificate.getByLabel('Select inline data').setInputFiles({
    name: 'for-new.bin',
    mimeType: 'application/octet-stream',
    buffer: Buffer.from('for a new endpoint'),
  });
  await expect(certificate).toContainText('for-new.bin');
  await button(page, 'Undo').click();
  await expect(endpoint).toHaveValue('opc.tcp://example.org/previous');
  await expect(certificate.getByRole('button', { name: 'Use these bytes' })).toHaveCount(0);
});

test('checks and stages actual inline bytes, supports cancellation and never reuses a removed blob', async ({
  page,
}) => {
  await start(page, '02047');
  const row = await find(page, 'TypeSpecification');
  const file = row.getByLabel('Select inline data');
  const data = Buffer.from('{"series":"AGV-6"}');
  const valid = { name: 'agv.json', mimeType: 'application/json', buffer: data };
  await file.setInputFiles({ ...valid, buffer: Buffer.alloc(1024 * 1024 + 1) });
  await expect(row).toContainText('up to 1 MiB');
  await expect(row.getByRole('button', { name: 'Use these bytes' })).toHaveCount(0);
  await file.setInputFiles(valid);
  await row.getByRole('button', { name: 'Cancel' }).click();
  await expect(row.getByRole('button', { name: 'Clear data' })).toHaveCount(0);
  await file.setInputFiles(valid);
  await expect(row.getByLabel('Confirm media type')).toHaveValue('application/json');
  await row.getByRole('button', { name: 'Use these bytes' }).click();
  await expect(row).toContainText(data.length + ' bytes · application/json');
  await saved(page);
  await page.reload();
  await find(page, 'TypeSpecification');
  await expect(row).toContainText(data.length + ' bytes · application/json');
  const { environment } = await review(page);
  const typed = locate(elements(environment), 'TypeSpecification');
  expect(typed).toMatchObject({
    modelType: 'Blob',
    contentType: 'application/json',
    value: data.toString('base64'),
  });
  await button(page, 'Close').click();
  await find(page, 'TypeSpecification');
  await file.setInputFiles(valid);
  await expect(row.getByLabel('Confirm media type')).toBeVisible();
  await row.getByRole('button', { name: 'Clear data' }).click();
  await expect(row.getByRole('button', { name: 'Use these bytes' })).toHaveCount(0);
  await expect(row.getByRole('button', { name: 'Clear data' })).toHaveCount(0);
});

test('rejects excessive inline bytes without replacing the saved draft and restores all prior bytes', async ({
  page,
  browser,
}) => {
  await start(page, '02047');
  const names = [
    'TypeSpecification',
    'PhysicalParameters',
    'ProtocolLimits',
    'ProtocolFeatures',
    'AgvGeometry',
  ];
  for (const [index, name] of names.entries()) {
    const row = await find(page, name);
    await row.getByLabel('Select inline data').setInputFiles({
      name: name + '.bin',
      mimeType: 'application/octet-stream',
      buffer: Buffer.alloc(1024 * 1024, index + 1),
    });
    await row.getByRole('button', { name: 'Use these bytes' }).click();
    if (index === 4) {
      await expect(row.getByRole('alert')).toContainText('6 MiB');
      await expect(row.getByRole('button', { name: 'Clear data' })).toHaveCount(0);
      await row.getByRole('button', { name: 'Cancel' }).click();
    } else {
      await expect(row.getByRole('button', { name: 'Clear data' })).toBeVisible();
      await saved(page);
    }
  }
  await button(page, 'History').click();
  const [file] = await Promise.all([
    page.waitForEvent('download'),
    button(page, 'Back up draft').click(),
  ]);
  const copy = await readFile(await file.path());
  const check = (env: Environment) => {
    const rows = elements(env);
    for (const [index, name] of names.entries()) {
      const value = locate(rows, name)?.value;
      if (index === 4) expect(value).toBeUndefined();
      else expect(value === Buffer.alloc(1024 * 1024, index + 1).toString('base64')).toBe(true);
    }
  };
  check(JSON.parse(copy.toString()).environment);
  const fresh = await browser.newPage();
  try {
    await fresh.goto(new URL('/studio', page.url()).href);
    await button(fresh, 'Open file').click();
    await dialog(fresh)
      .locator('input[type=file]')
      .setInputFiles({ name: 'AGV.studio.json', mimeType: 'application/json', buffer: copy });
    await button(fresh, 'Restore as new draft').click();
    await saved(fresh);
    await expect(fresh.locator('.guideStart')).toBeVisible();
    check((await review(fresh)).environment);
  } finally {
    await fresh.close();
  }
});

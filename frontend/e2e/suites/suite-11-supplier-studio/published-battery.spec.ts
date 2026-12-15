import { readFile } from 'node:fs/promises';
import { expect, test, type Page } from '@playwright/test';
import type { Element, Environment, Report } from '../../../src/studio/types';

const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true });
const field = (page: Page, id: string) => page.locator('[data-field="' + id + '"]');
const dialog = (page: Page) => page.getByRole('dialog');
const saved = (page: Page) =>
  expect(page.getByText('Saved on this device', { exact: true })).toBeVisible();

async function select(page: Page, number: string, version?: string) {
  const panel = dialog(page);
  await panel.getByRole('searchbox').fill(number);
  const choice = panel
    .locator('.choice')
    .filter({ hasText: 'IDTA ' + number + ' · v' + (version ?? '') });
  await choice.click();
  await expect(choice).toHaveAttribute('aria-pressed', 'true');
}
async function start(page: Page, number: string, version?: string) {
  await page.goto('/studio');
  await button(page, 'New product').click();
  await dialog(page).getByLabel('Product label').fill('Synthetic product');
  await select(page, number, version);
  await button(page, 'Create product').click();
  await expect(page.locator('.guideStart')).toBeVisible();
}
async function find(page: Page, name: string) {
  await page.getByLabel('Find a field').fill(name);
  await page.locator('.guideBody .guideJump').first().click();
  return field(page, name);
}
async function review(page: Page) {
  const [response] = await Promise.all([
    page.waitForResponse(
      (r) => r.url().endsWith('/api/studio/review') && r.request().method() === 'POST'
    ),
    page
      .getByRole('banner')
      .getByRole('button', { name: /^Review(?: package)?$/ })
      .click(),
  ]);
  expect(response.ok()).toBe(true);
  return {
    environment: response.request().postDataJSON().environment as Environment,
    report: (await response.json()) as Report,
  };
}
function locate(rows: Element[], name: string): Element | undefined {
  for (const row of rows) {
    if (row.idShort === name) return row;
    if (Array.isArray(row.value)) {
      const match = locate(row.value as Element[], name);
      if (match) return match;
    }
  }
}

test('combines all seven battery parts, keeping shared definitions only after individual confirmation', async ({
  page,
}) => {
  await start(page, '02035-1');
  for (const part of [2, 3, 4, 5, 6, 7]) {
    await button(page, 'Add submodel').click();
    const panel = dialog(page);
    const add = panel.getByRole('button', { name: 'Add submodel', exact: true });
    await select(page, '02035-' + part);
    await expect(add).toBeEnabled();
    if (part === 4) {
      const choices = panel.getByRole('checkbox');
      await expect(choices).toHaveCount(2);
      await panel.locator('summary').first().click();
      const comparison = panel.locator('.definitionChanges').first();
      await expect(comparison).toContainText('In this product');
      await expect(comparison).toContainText('In the template');
      await expect(comparison).toContainText('displayName[0].text');
      await panel.getByText('Show complete definitions').first().click();
      const original = panel.getByRole('region', { name: 'In this product' });
      await original.focus();
      await expect(original).toBeFocused();
      await original.press('Tab');
      await expect(panel.getByRole('region', { name: 'In the template' })).toBeFocused();
      await choices.first().check();
      await add.click();
      await expect(panel).toBeVisible();
      await expect(choices.last()).toBeFocused();
      await select(page, '02035-7');
      await expect(choices).toHaveCount(0);
      await select(page, '02035-4');
      await expect(choices.first()).not.toBeChecked();
      for (const choice of await choices.all()) await choice.check();
    }
    if (part === 6) await expect(panel).toContainText('inside the pinned AASX');
    await add.click();
    await expect(panel).toHaveCount(0);
    await expect(page.getByLabel('Switch submodel')).toHaveValue(String(part - 1));
  }
  await saved(page);
  let fail = true;
  const fetched: string[] = [];
  await page.route('**/api/studio/guides/*', async (route) => {
    if (route.request().method() !== 'GET') return route.continue();
    const url = decodeURIComponent(route.request().url());
    if (fail && url.includes('02035-4@')) return route.fulfill({ json: {} });
    if (!fail) fetched.push(url.split('/').pop()!);
    await route.continue();
  });
  await page.reload();
  await expect(page.getByText(/downloaded guide has changed/)).toBeVisible();
  await expect(page.getByLabel('Switch submodel')).toHaveCount(0);
  await expect(
    page.getByRole('banner').getByRole('button', { name: /^Review(?: package)?$/ })
  ).toBeDisabled();
  fail = false;
  await button(page, 'Retry').click();
  await expect(page.getByLabel('Switch submodel').locator('option')).toHaveCount(7);
  expect(fetched).toHaveLength(7);
  expect(new Set(fetched).size).toEqual(7);
  const { environment, report } = await review(page);
  expect(environment.assetAdministrationShells![0].submodels).toHaveLength(7);
  const definitions = environment.conceptDescriptions!;
  expect(new Set(definitions.map((cd) => cd.id)).size).toBe(definitions.length);
  const manufacturer = definitions.find((cd) => cd.id.endsWith('#manufacturerIdentifier'));
  expect(manufacturer?.displayName?.[0].text).toBe('manufacturer identifier');
  expect(report.templateSources?.map((row) => row.number)).toEqual(
    [1, 2, 3, 4, 5, 6, 7].map((n) => '02035-' + n)
  );
  expect(report.issues.some((issue) => issue.message.includes('stateOfCharge'))).toBe(true);
  expect(report.issues.some((issue) => issue.message.includes('MaterialComposition'))).toBe(true);
});

test('saves ordered reference keys in a handover patch without visiting the target', async ({
  page,
}) => {
  const targets: string[] = [];
  await page.route('https://supplier.example/**', async (route) => {
    targets.push(route.request().url());
    await route.abort();
  });
  await start(page, '02004', '2.0.4');
  const group = await find(page, 'DocumentedEntities');
  await group.locator('.guideJump').click();
  const row = group.first();
  await row.getByLabel('Key value 1').fill('https://supplier.example/id');
  await row.getByLabel('Reference type').selectOption('ModelReference');
  await row.getByRole('button', { name: 'Add key' }).click();
  await expect(
    row.getByLabel('Key type 2').locator('option[value="FragmentReference"]')
  ).toHaveCount(0);
  await row.getByLabel('Key type 2').selectOption('SubmodelElementList');
  await row.getByLabel('Key value 2').fill('Equipment');
  await row.getByRole('button', { name: 'Add key' }).click();
  await row.getByLabel('Key value 3').fill('First');
  await expect(row.getByLabel('Key value 3')).toHaveAttribute('aria-invalid', 'true');
  await row.getByLabel('Key value 3').fill('0');
  await expect(row.getByLabel('Key value 3')).not.toHaveAttribute('aria-invalid', 'true');
  await row.getByRole('button', { name: 'Remove key 3' }).click();
  await row.getByLabel('Key type 2').selectOption('Entity');
  await row.getByLabel('Key value 2').fill('Drive');
  await saved(page);
  await page.reload();
  await find(page, 'DocumentedEntities');
  await group.locator('.guideJump').click();
  await expect(row.getByLabel('Key value 2')).toHaveValue('Drive');
  const { environment, report } = await review(page);
  expect(report.templateSources?.[0]).toMatchObject({ number: '02004', version: '2.0.4' });
  const refs = locate(environment.submodels![0].submodelElements!, 'DocumentedEntities')!
    .value as Element[];
  expect(refs[0].value).toEqual({
    type: 'ModelReference',
    keys: [
      { type: 'Submodel', value: 'https://supplier.example/id' },
      { type: 'Entity', value: 'Drive' },
    ],
  });
  expect(refs[0].idShort).toBeUndefined();
  expect(targets).toEqual([]);
});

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
    expect(locate(environment.submodels![0].submodelElements!, name)).toMatchObject({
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
  const items = locate(environment.submodels![0].submodelElements!, 'EndpointDescriptions')!
    .value as Element[];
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
  const typed = locate(environment.submodels![0].submodelElements!, 'TypeSpecification')!;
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

test('keeps only one steel profile and redirects a search to the selected alternative', async ({
  page,
}) => {
  await start(page, '02032');
  const round = await find(page, 'RoundBar');
  await round.locator('.guideJump').click();
  const hex = await find(page, 'HexagonalBar');
  await expect(hex).toContainText('Remove the selected alternative');
  await hex.getByRole('button', { name: /Go to/ }).click();
  await expect(round.locator('.guideJump')).toBeFocused();
  await round.getByRole('button', { name: /^Remove / }).click();
  await hex.locator('.guideJump').click();
  await saved(page);
  const { environment } = await review(page);
  const elements = environment.submodels![0].submodelElements!;
  expect(locate(elements, 'HexagonalBar')).toBeDefined();
  expect(locate(elements, 'RoundBar')).toBeUndefined();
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
    const rows = env.submodels![0].submodelElements!;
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

test('flags out-of-range recycled content including fractions too small for a double', async ({
  page,
}) => {
  await start(page, '02080');
  const row = await find(page, 'RecycledContent');
  const input = row.getByRole('textbox');
  await expect(row).toContainText('0 – 100');
  for (const value of ['-0.01', '145', '100.000000000000000001']) {
    await input.fill(value);
    await expect(input).toHaveAttribute('aria-invalid', 'true');
    await expect(row).toContainText('inclusive range');
  }
  for (const value of ['0', '62.5', '100.00']) {
    await input.fill(value);
    await expect(input).toHaveAttribute('aria-invalid', 'false');
  }
  await saved(page);
  const { environment } = await review(page);
  expect(locate(environment.submodels![0].submodelElements!, 'RecycledContent')?.value).toBe(
    '100.00'
  );
});

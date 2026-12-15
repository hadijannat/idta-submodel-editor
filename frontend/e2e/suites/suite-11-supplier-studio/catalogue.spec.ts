import { createHash } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { gunzipSync } from 'node:zlib';
import { expect, test, type Page } from '@playwright/test';
import type { Catalogue, Element as Field, Environment, Report } from '../../../src/studio/types';

const dialog = (page: Page) => page.getByRole('dialog');
const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true });
const choose = (page: Page, code: string) =>
  dialog(page)
    .getByRole('button', { name: new RegExp('^IDTA ' + code + ' ·') })
    .click();
async function save(page: Page, name: string) {
  const [download] = await Promise.all([page.waitForEvent('download'), button(page, name).click()]);
  return readFile(await download.path());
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
    api: response.url(),
    report: (await response.json()) as Report,
    sent: response.request().postDataJSON(),
  };
}

test('loads on demand, compares both inventories, exports only results and recovers from a catalogue outage', async ({
  page,
}) => {
  let requests = 0;
  let available = false;
  await page.route('**/api/studio/catalogue', async (route) => {
    requests++;
    if (!available) await route.abort();
    else await route.continue();
  });
  await page.goto('/studio');
  const browse = button(page, 'IDTA catalogue');
  await expect(browse).toBeVisible();
  expect(requests).toBe(0);
  await browse.click();
  const view = dialog(page);
  await expect(view.getByText(/catalogue could not be loaded/i)).toBeVisible();
  available = true;
  await button(page, 'Retry').click();
  const rows = view.getByRole('listitem');
  const search = view.getByRole('searchbox');
  await expect(rows).toHaveCount(75);
  await expect(search).toBeFocused();
  await view.getByRole('combobox', { name: 'Status' }).selectOption('all');
  await expect(rows).toHaveCount(84);
  await view.getByLabel('Include older patches').check();
  await expect(rows).toHaveCount(235);
  await button(page, 'Reset').click();
  const coverage = view.getByRole('combobox', { name: 'Coverage' });
  for (const [code, n] of [
    ['inspect', 74],
    ['blocked', 1],
    ['classic', 61],
    ['zip', 46],
    ['guided', 5],
  ] as const) {
    await coverage.selectOption(code);
    await expect(rows).toHaveCount(n);
  }
  await search.fill('IDTA02034 MaterialNumber');
  await expect(rows).toHaveCount(1);
  const csv = (await save(page, 'Save CSV')).toString().trim().split('\r\n');
  expect(csv).toHaveLength(2);
  expect(csv[1]).toContain('"IDTA 02034"');
  expect(csv[1]).toContain('"v1.0.1","Yes"');
  await search.fill('unknown-template');
  await expect(button(page, 'Save CSV')).toBeDisabled();
  await button(page, 'Clear filters').click();
  await button(page, 'Compare IDTA website').click();
  await expect(rows).toHaveCount(118);
  for (const [code, n] of [
    ['matched', 65],
    ['identifier', 2],
    ['status', 10],
    ['unmatched', 41],
  ] as const) {
    await view.getByRole('combobox', { name: 'Comparison' }).selectOption(code);
    await expect(rows).toHaveCount(n);
  }
  await expect(rows.getByRole('button')).toHaveCount(0);
  await page.keyboard.press('Escape');
  await expect(browse).toBeFocused();
  const afterSuccess = requests;
  await browse.click();
  await expect(rows).toHaveCount(75);
  await expect(search).toHaveValue('');
  await expect(search).toBeFocused();
  expect(requests).toBe(afterSuccess);
});

test('preserves form entries through a catalogue outage and rejects malformed data before retry', async ({
  page,
}) => {
  const view = dialog(page);
  let service: 'offline' | 'stale' | 'ready' = 'offline';
  await page.route('**/api/studio/catalogue', (route) => {
    if (service === 'offline') return route.fulfill({ status: 503 });
    if (service === 'stale') return route.fulfill({ json: { entries: [] } });
    return route.continue();
  });
  await page.goto('/studio');
  await button(page, 'New product').click();
  const label = view.getByLabel('Product label', { exact: true });
  const type = view.getByRole('button', { name: /Product type/ });
  await label.fill('Preserve this pump');
  await type.click();
  await button(page, 'Browse all IDTA templates').click();
  const error = view.getByText(/catalogue could not be loaded/i);
  await expect(error).toBeVisible();
  await button(page, 'Guided templates').click();
  await expect(label).toHaveValue('Preserve this pump');
  await expect(label).toBeFocused();
  await expect(type).toHaveAttribute('aria-pressed', 'true');
  await expect(view.getByRole('button', { name: /IDTA 02\d{3} · v/ })).toHaveCount(5);
  service = 'stale';
  await button(page, 'Browse all IDTA templates').click();
  await expect(error).toBeVisible();
  service = 'ready';
  await button(page, 'Retry').click();
  await expect(view.getByRole('listitem')).toHaveCount(75);
  await expect(view.getByRole('searchbox')).toBeFocused();
  await button(page, 'Guided templates').click();
  await expect(label).toHaveValue('Preserve this pump');
  await expect(type).toHaveAttribute('aria-pressed', 'true');
});

test('opens a specific earlier patch in classic and checks source bytes locally', async ({
  page,
}) => {
  await page.goto('/studio');
  await button(page, 'IDTA catalogue').click();
  const view = dialog(page);
  const search = view.getByRole('searchbox');
  await search.fill('02004');
  await choose(page, '02004');
  await expect(button(page, 'Use guided template')).toHaveCount(0);
  await button(page, 'View guided v2.0.3').click();
  await expect(view.getByRole('combobox')).toHaveValue('2.0.3');
  const [classic] = await Promise.all([
    page.waitForEvent('popup'),
    view.getByRole('link', { name: 'Open in classic editor' }).click(),
  ]);
  try {
    await expect(classic.locator('#template-version')).toHaveValue('2.0.3');
    await expect(classic.locator('.template-version').first()).toHaveText('v2.0.3');
  } finally {
    await classic.close();
  }
  await button(page, 'Back to results').click();
  await expect(view.getByRole('button', { name: /^IDTA 02004/ })).toBeFocused();
  await search.fill('IDTA 02004 v2.0.3');
  await expect(view.getByRole('listitem')).toHaveCount(1);
  await search.fill('02034');
  await choose(page, '02034');
  await expect(view.getByText(/ZIP blocked by/)).toContainText('Product identifiers');
  const file = gunzipSync(
    await readFile('../backend/app/services/studio/resources/02034-1.0.1.json.gz')
  );
  const traffic: string[] = [];
  page.on('request', (req) => traffic.push(req.url()));
  const input = view.locator('input[type=file]');
  await input.setInputFiles({ name: 'renamed.json', mimeType: 'application/json', buffer: file });
  await expect(view.getByRole('status')).toHaveText(
    'Exact SHA-256 match · IDTA 02034-1-0-1 Template_BackendSpecificMaterialInformation.json' +
      ' · IDTA 02034-1-0-1 Template_BackendSpecificMaterialInformation_forAASMetamodelV3.1.json'
  );
  const changed = Buffer.from(file);
  changed[0] ^= 1;
  await input.setInputFiles({
    name: 'renamed.json',
    mimeType: 'application/json',
    buffer: changed,
  });
  await expect(view.getByRole('status')).toContainText('No exact match');
  expect(traffic.filter((url) => url.includes('/api/'))).toEqual([]);
  await view.getByRole('combobox').selectOption('1.0');
  await expect(view.getByRole('status')).toBeEmpty();
});

test('finds every matching original across patches without uploading or replacing filters', async ({
  page,
}) => {
  await page.goto('/studio');
  await button(page, 'IDTA catalogue').click();
  const view = dialog(page);
  const search = view.getByRole('searchbox');
  await search.fill('02066');
  const lookup = view.locator('.libraryToolbar input[type=file]');
  const names = view
    .locator('.libraryIdentified')
    .getByRole('button', { name: /^IDTA 02004 · v2\.0\.3/ });
  const file = gunzipSync(
    await readFile('../backend/app/services/studio/resources/02004-2.0.3.json.gz')
  );
  const traffic: string[] = [];
  page.on('request', (req) => traffic.push(req.url()));
  const input = { name: 'private.json', mimeType: 'application/json', buffer: file };
  await lookup.setInputFiles(input);
  await expect(names).toHaveCount(2);
  await expect(view).not.toContainText('private.json');
  await names.last().click();
  await expect(view.getByRole('combobox')).toHaveValue('2.0.3');
  await button(page, 'Back to results').click();
  await expect(names.last()).toBeFocused();
  await expect(search).toHaveValue('02066');
  const changed = Buffer.from(file);
  changed[0] ^= 1;
  await lookup.setInputFiles({ ...input, buffer: changed });
  await expect(view.getByText('No exact match in the catalogue.')).toBeVisible();
  await expect(names).toHaveCount(0);
  await button(page, 'Clear result').click();
  await expect(button(page, 'Find by local file')).toBeFocused();
  await lookup.setInputFiles(input);
  await expect(names).toHaveCount(2);
  await button(page, 'Reset').click();
  await expect(view.locator('.libraryIdentified')).toHaveCount(0);
  expect(traffic.filter((url) => url.includes('/api/'))).toEqual([]);
});

test('an unavailable or mismatched release never substitutes the latest schema', async ({
  page,
}) => {
  const calls: string[] = [];
  let omitIdentity = false;
  await page.route('**/api/editor/templates/*/schema*', async (route) => {
    if (route.request().method() !== 'GET') return route.continue();
    calls.push(new URL(route.request().url()).searchParams.get('version') || '');
    const response = await route.fetch();
    const data = await response.json();
    if (omitIdentity) data.template = null;
    else data.template.version = '2.0.4';
    await route.fulfill({ response, json: data });
  });
  await page.goto('/?template=Handover+Documentation&status=published&version=8.9.9');
  await expect(page.getByText(/requested release is unavailable/)).toBeVisible();
  expect(calls).toEqual([]);
  await page.goto('/?template=Handover+Documentation&status=published&version=2.0.3');
  await expect(page.getByText(/could not confirm the requested release/).first()).toBeVisible();
  expect([...new Set(calls)]).toEqual(['2.0.3']);
  await expect(page.locator('.template-version')).toHaveCount(0);
  omitIdentity = true;
  await page.reload();
  await expect(page.getByText(/could not confirm the requested release/).first()).toBeVisible();
  expect([...new Set(calls)]).toEqual(['2.0.3']);
});

test('allows manual directory selection when the classic repository index is off', async ({
  page,
}) => {
  // Emulate the unindexed API, including its lack of release metadata.
  const template = 'Handover Documentation';
  await page.route('**/api/templates?*', async (route) => {
    const response = await route.fetch();
    const list = await response.json();
    const item = list.templates.find((t: { name: string }) => t.name === template);
    expect(item).toBeTruthy();
    await route.fulfill({
      response,
      json: {
        ...list,
        templates: [{ ...item, versions: [], latest_version: null }],
        total: 1,
      },
    });
  });
  await page.route('**/api/templates/*/versions*', (route) =>
    route.fulfill({ json: [{ version: '2', path: 'published/' + template + '/2', sha: null }] })
  );
  const calls: string[] = [];
  await page.route('**/api/editor/templates/*/schema*', async (route) => {
    const url = new URL(route.request().url());
    const selected = url.searchParams.get('version') || '';
    calls.push(selected);
    if (selected === '2') url.searchParams.set('version', '2.0.3');
    const response = await route.fetch({ url: url.href });
    const data = await response.json();
    await route.fulfill({ response, json: { ...data, template: null } });
  });
  await page.goto('/?template=Handover+Documentation&status=published&version=2.0.3');
  await expect(page.getByText(/requested release is unavailable/)).toBeVisible();
  expect(calls).toEqual([]);
  await page.locator('.template-item').filter({ hasText: template }).click();
  const picker = page.getByLabel('Template version', { exact: true });
  await picker.selectOption('2');
  await expect.poll(() => calls.at(-1)).toBe('2');
  await expect(picker).toHaveValue('2');
  await expect(page.getByRole('heading', { name: 'Configure Instance' })).toBeVisible();
  await expect(page.locator('.template-version')).toHaveCount(0);
});

test('fulfils a buyer request with all eight material fields, all 19 variables and a verified buyer ZIP', async ({
  page,
}) => {
  const catalog = page.waitForResponse(
    (r) => r.url().endsWith('/api/studio/templates?guides=v2') && r.request().method() === 'GET'
  );
  await page.goto('/studio');
  const guides: Catalogue = await (await catalog).json();
  const buyer = {
    schemaVersion: 1,
    name: 'Line 8',
    version: '1',
    template: 'any',
    target: '3.1',
    format: 'aasx-json',
    languages: [],
    require: ['materials', 'manufacturing', 'reader', 'definitions'],
  };
  await page.getByRole('button', { name: /^Respond to a request/ }).click();
  const view = dialog(page);
  await view.locator('input[type=file]').setInputFiles({
    name: 'order.json',
    mimeType: 'application/json',
    buffer: Buffer.from(JSON.stringify(buyer)),
  });
  await expect(view.getByLabel('Buyer name', { exact: true })).toHaveValue(buyer.name);
  await expect(view.getByLabel('At least one material value')).toBeChecked();
  await expect(view.getByLabel('At least one process variable')).toBeChecked();
  await button(page, 'Choose product').click();
  const search = view.getByRole('searchbox');
  await view.getByLabel('Product label').fill('Assembly 42');
  const type = view.getByRole('button', { name: /Product type/ });
  await type.click();
  await button(page, 'Browse all IDTA templates').click();
  await search.fill('ERP 02034');
  await choose(page, '02034');
  await button(page, 'Use guided template').click();
  await expect(view.getByLabel('Product label')).toHaveValue('Assembly 42');
  await expect(type).toHaveAttribute('aria-pressed', 'true');
  await button(page, 'Create product').click();

  const materials: Record<string, string> = {
    MaterialType: 'FERT',
    BaseUnitOfMeasure: 'Piece',
    MaterialStatus: 'A',
    Industry: 'M',
    ProductName: 'Process pump',
    MaterialNumber: '00008402',
    Description: 'Pump for line 8',
    Plant: 'AC01',
  };
  const translations: Record<string, string> = {
    ProductName: 'Prozesspumpe',
    BaseUnitOfMeasure: 'Stück',
    Description: 'Pumpe für Linie 8',
  };
  await expect(page.locator('.guidedPanel')).toContainText('0 / 8');
  await expect(page.locator('.guidedPanel')).toContainText('Compare the IDs in Review package');
  for (const [key, value] of Object.entries(materials)) {
    const input = page.locator(`[data-key="${key}"] input`);
    await expect(input).toHaveValue('');
    await input.fill(value);
    if (translations[key]) {
      const group = page.locator('.treeField').filter({ has: input });
      await group.getByRole('textbox', { name: /Language code/ }).fill('de');
      await group.getByRole('button', { name: 'Add language' }).click();
      await group.locator('input[id$="-de"]').fill(translations[key]);
      if (key === 'ProductName') {
        const english = group.locator('input[id$="-en"]');
        await english.fill('   ');
        await expect(page.locator('.guidedPreview')).toContainText(translations[key]);
        await expect(english).toHaveValue('   ');
        await english.fill(value);
      }
    }
  }
  await expect(page.locator('.guidedPanel')).toContainText('8 / 8');
  await expect(page.locator('.guidedPreview')).toContainText('00008402');
  const incomplete = await review(page);
  expect(incomplete.report.ready).toBe(false);
  expect(incomplete.report.issues.filter((i) => i.severity === 'error').map((i) => i.path)).toEqual(
    ['02066']
  );
  await button(page, 'Fix').click();
  await expect(view.locator('.choice[aria-pressed=true]')).toContainText('02066');
  await button(page, 'Browse all IDTA templates').click();
  await search.fill('02034');
  await choose(page, '02034');
  await expect(button(page, 'Already in product')).toBeDisabled();
  await button(page, 'Back to results').click();
  await search.fill('PVM APWT');
  await choose(page, '02066');
  await button(page, 'Use guided template').click();
  await view.getByRole('button', { name: 'Add submodel', exact: true }).click();
  const groups = guides['02066'].environment.submodels![0].submodelElements!;
  expect(groups).toHaveLength(19);
  const picker = page.getByRole('searchbox', { name: 'Find a process variable' });
  const categories = page.getByRole('combobox', { name: 'Value type' });
  await categories.selectOption('xs:duration');
  await expect(page.locator('.variableOptions button')).toHaveCount(13);
  await categories.selectOption('xs:decimal');
  await expect(page.locator('.variableOptions button')).toHaveCount(6);
  await categories.selectOption('all');
  const units = ['NUM', 'KiloGM', 'M2', 'M', 'L', 'M3'];
  let qty = 0;
  for (const [index, group] of groups.entries()) {
    if (index) await page.locator('.variablePicker summary').click();
    const [key, current] = group.value as Field[];
    await picker.fill(String(key.value));
    await page
      .locator('.variableOptions')
      .getByRole('button', { name: new RegExp('^' + key.value + ' ') })
      .click();
    const field = page.locator(`[data-tree="element-1-${index}-1"] input`);
    await expect(field).toBeFocused();
    await expect(field).toHaveValue('');
    await expect(page.locator(`[data-tree="element-1-${index}-0"] input`)).toHaveValue(
      String(key.value)
    );
    if (current.valueType === 'xs:decimal') {
      if (qty === 0) {
        await field.fill('1.');
        await expect(field).toHaveAttribute('aria-invalid', 'false');
        await expect(page.getByText(/AAS checker requires a digit/)).toBeVisible();
        await expect(field).toHaveValue('1.');
        await button(page, 'Remove trailing point').click();
        await expect(field).toHaveValue('1');
        await expect(field).toBeFocused();
      }
      await field.fill(qty === 0 ? '0' : '458.5');
      const select = page.getByRole('combobox', {
        name: 'Quantity unit · ' + key.value,
        exact: true,
      });
      await expect(select).toHaveValue('');
      await select.selectOption(units[qty++]);
    } else {
      if (index === 0) {
        await field.fill('PT0.1234567890123S');
        await expect(field).toHaveAttribute('aria-invalid', 'true');
        await expect(page.getByText(/at most 12 fractional digits/)).toBeVisible();
        await field.fill('PT0.123456789012S');
        await expect(field).toHaveAttribute('aria-invalid', 'false');
      }
      await field.fill(index === 0 ? 'PT0S' : 'PT8H30M');
    }
    const comment = page.locator(`[data-tree="element-1-${index}-2"] input[id$="-en"]`);
    if (index === 1) {
      for (let attempt = 0; attempt < 2; attempt++) {
        const filter = page.getByRole('searchbox', { name: 'Search fields', exact: true });
        if (attempt) {
          await filter.fill('zzzz-no-field');
          await expect(comment).toHaveCount(0);
        }
        const { report } = await review(page);
        expect(report.ready).toBe(false);
        expect(report.issues.find((i) => i.severity === 'error')?.path).toMatch(
          /ActualUnitProcessingTime\.comment$/
        );
        await button(page, 'Fix').click();
        await expect(comment).toBeFocused();
        await expect(filter).toHaveValue('');
      }
    }
    await comment.fill('Shift 2 · ' + key.value);
  }
  await expect(page.locator('.guidedPanel')).toContainText('19 / 19');
  await expect(page.locator('.guidedPreview')).toContainText('0 Pieces');
  await expect(page.locator('.guidedPreview')).toContainText('458.5 kg');
  const mismatch = await review(page);
  expect(mismatch.report.ready).toBe(false);
  expect(mismatch.report.reader.firstDifference).toBe(
    'environment.submodels[1].submodelElements[0].value[1].value'
  );
  await expect(page.getByText(/For zero use P0D/)).toBeVisible();
  await button(page, 'Fix').click();
  const duration = page.locator('[data-tree="element-1-0-1"] input');
  await expect(duration).toBeFocused();
  await expect(duration).toHaveValue('PT0S');
  await duration.fill('P0D');
  await expect(page.getByText('Saved on this device', { exact: true })).toBeVisible();
  await page.reload();
  const { report, api, sent } = await review(page);
  expect(report.ready, JSON.stringify(report.issues)).toBe(true);
  expect(report.templates).toEqual(['02034', '02066']);
  const ids = view.locator('.materialIds');
  await ids.getByText('Check 3 semantic IDs', { exact: false }).click();
  const base = 'https://admin-shell.io/idta/BackendSpecificMaterialInformation';
  const unitId = base + '/MaterialSystemProperties/BaseUnitOfMeasure/1/0';
  const industryId = base + '/MaterialSystemProperties/Industry/1/0';
  await expect(ids.locator('dd')).toHaveText([
    base + '/1/0',
    base + '/1/0/',
    unitId.slice(1),
    unitId,
    industryId.repeat(2),
    industryId,
  ]);
  await expect(ids.locator('mark')).toHaveText(['/', 'h', industryId]);
  expect(await ids.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
  await ids.locator('summary').click();
  expect(report.buyer).toEqual(buyer);
  expect(report.reader.status).toBe('passed');
  const archive = await save(page, 'Buyer ZIP');
  const result = await page.request.post(new URL('/api/studio/open?purpose=delivery', api).href, {
    multipart: { file: { name: 'example.zip', mimeType: 'application/zip', buffer: archive } },
  });
  expect(result.ok()).toBe(true);
  const reopened = await result.json();
  expect(reopened.delivery.buyer).toEqual(buyer);
  expect(reopened.source.sha256).toBe(report.sha256);
  expect(reopened.source.materialIdDifferences).toEqual(report.materialIdDifferences);
  expect(reopened.delivery.archiveSha256).toEqual(
    createHash('sha256').update(archive).digest('hex')
  );
  const env: Environment = reopened.environment;
  expect(env).toEqual(sent.environment);
  expect(env.assetAdministrationShells![0].assetInformation.assetKind).toBe('Type');
  const [record, variables] = env.submodels!;
  const fields = record.submodelElements![0].value as Field[];
  expect(fields).toHaveLength(8);
  expect(fields.find((f) => f.idShort === 'MaterialNumber')?.value).toBe('00008402');
  for (const [idShort, text] of Object.entries(translations)) {
    expect(fields.find((f) => f.idShort === idShort)?.value).toContainEqual({
      language: 'de',
      text,
    });
  }
  expect((variables.submodelElements![0].value as Field[])[1].value).toBe('P0D');
  const numbers = variables
    .submodelElements!.map((g) => (g.value as Field[])[1])
    .filter((v) => v.valueType === 'xs:decimal');
  expect(numbers[0].value).toBe('0');
  expect(numbers.map((v) => v.supplementalSemanticIds?.[0].keys[0].value)).toEqual(
    units.map((code) => 'http://qudt.org/vocab/unit/' + code)
  );
});

test('keeps the IDTA 02034 comparison on its own product in a mixed batch', async ({ page }) => {
  await page.goto('/studio');
  const view = dialog(page);
  for (const [code, label] of [
    ['02034', 'Gear housing'],
    ['02006', 'Drive motor'],
  ]) {
    await button(page, 'New product').click();
    await view.getByRole('searchbox').fill(code);
    await view.getByLabel('Product label').fill(label);
    await button(page, 'Create product').click();
    if (code === '02034') {
      await page.getByLabel('Material number', { exact: true }).fill('00008402');
    } else {
      await page.getByLabel('Manufacturer name', { exact: true }).fill('Example Motors');
      await page.getByLabel('Postal code', { exact: true }).fill('07743');
      await page.getByLabel('City', { exact: true }).fill('Jena');
      await page.getByLabel('Country', { exact: true }).selectOption('DE');
    }
    await expect(page.getByText('Saved on this device', { exact: true })).toBeVisible();
    await button(page, 'Supplier Studio home').click();
  }
  await button(page, 'Check catalogue').click();
  await button(page, 'Run checks').click();
  await expect(view.getByText('2 ready · 0 exceptions')).toBeVisible();
  const housing = view.locator('.batchLine').filter({ hasText: 'Gear housing' });
  const motor = view.locator('.batchLine').filter({ hasText: 'Drive motor' });
  await expect(motor).toHaveCount(1);
  await expect(motor.locator('.materialIds')).toHaveCount(0);
  await housing.getByText(/Check 3 semantic IDs/).click();
  const unit =
    'https://admin-shell.io/idta/BackendSpecificMaterialInformation/MaterialSystemProperties/BaseUnitOfMeasure/1/0';
  const unitPair = housing.locator('.materialIds > div').filter({ hasText: 'BaseUnitOfMeasure' });
  await expect(unitPair.locator('dd')).toHaveText([unit.slice(1), unit]);
  await expect(unitPair.locator('dd').first()).toBeVisible();
  await button(page, 'Ready (2)').click();
  await expect(button(page, 'Ready (2)')).toHaveAttribute('aria-pressed', 'true');
  await expect(housing.locator('.materialIds')).toHaveCount(1);
  await expect(motor.locator('.materialIds')).toHaveCount(0);
});

test('preserves a saved product across older and unknown guide sets, then retries', async ({
  page,
}) => {
  await page.goto('/studio');
  await button(page, 'Open example').click();
  await button(page, 'Use 52062').click();
  await expect(page.getByText('Saved on this device', { exact: true })).toBeVisible();
  const product = page.url();

  // An older backend ignores the query and returns only the original three guides.
  let responseKind = 'older';
  await page.route('**/api/studio/templates*', async (route) => {
    if (responseKind === 'current' || route.request().method() !== 'GET') return route.continue();
    const url = new URL(route.request().url());
    if (responseKind === 'older') url.search = '';
    const response = await route.fetch({ url: url.href });
    const data = await response.json();
    if (responseKind === 'unknown') data['09999'] = { ...data['02034'], number: '09999' };
    await route.fulfill({ response, json: data });
  });
  await page.reload();
  const mismatch = page.getByText(/needs matching editor services/);
  await expect(mismatch).toBeVisible();
  responseKind = 'unknown';
  await Promise.all([
    page.waitForResponse((r) => r.url().endsWith('/api/studio/templates?guides=v2')),
    button(page, 'Retry').click(),
  ]);
  await expect(mismatch).toBeVisible();
  responseKind = 'current';
  await button(page, 'Retry').click();
  await expect(page).toHaveURL(product);
  await expect(page.getByLabel('Postal code', { exact: true })).toHaveValue('52062');
  await button(page, 'Supplier Studio home').click();
  await button(page, 'New product').click();
  await expect(dialog(page).locator('.templateChoices button')).toHaveCount(5);
});

test('supports the German catalogue and keyboard at 320px with no horizontal scrolling', async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 800 });
  await page.goto('/studio');
  await button(page, 'Switch to German').click();
  const browse = button(page, 'IDTA-Katalog');
  await browse.focus();
  await page.keyboard.press('Enter');
  const view = dialog(page);
  const search = view.getByRole('searchbox');
  await expect(search).toBeFocused();
  await search.fill('Prozessvariablen 02066');
  const row = view.getByRole('button', { name: /^IDTA 02066/ });
  await expect(row).toBeVisible();
  await expect(view.getByRole('listitem')).toHaveCount(1);
  expect(await view.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  await row.focus();
  await page.keyboard.press('Enter');
  await expect(button(page, 'Zurück zu den Ergebnissen')).toBeFocused();
  expect(await view.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  await button(page, 'Geführte Vorlage verwenden').click();
  await expect(view.getByLabel('Produktbezeichnung')).toBeFocused();
  await view.getByLabel('Produktbezeichnung').fill('Pumpe A');
  await button(page, 'Produkt erstellen').click();
  await page.getByRole('searchbox', { name: 'Prozessvariable suchen' }).fill('Menge');
  await expect(page.locator('.variableOptions button').first()).toBeVisible();
  expect(
    await page.locator('html').evaluate((el) => el.scrollWidth - el.clientWidth)
  ).toBeLessThanOrEqual(1);
});

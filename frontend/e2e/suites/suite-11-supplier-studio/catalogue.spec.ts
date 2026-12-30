import { createHash } from 'node:crypto';
import { expect, test } from '@playwright/test';
import type { Catalogue, Element as Field, Environment } from '../../../src/studio/types';
import { button, chooseCatalogueEntry, dialog, download, review, saved } from './studio-helpers';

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
    // e629f8ecfa · current published releases. The independent ZIP check
    // also reopens three lines that require a Classic editor review.
    ['classic', 49],
    ['attention', 26],
    ['zip', 30],
    ['both', 27],
    // One guided release has a position that a buyer request cannot require.
    ['limits', 1],
    // Both 02001 templates share a release row. Both 02004 patches have their own row.
    ['guided', 76],
  ] as const) {
    await coverage.selectOption(code);
    await expect(rows).toHaveCount(n);
    if (code === 'both') {
      await expect(rows.getByRole('button', { name: /^IDTA 02078-[123] · v/ })).toHaveCount(3);
    }
    if (code === 'zip' || code === 'both') {
      // 02011 v1.1.4 passes both probes. Its v1.0.3 release only passes the ZIP check.
      const zipOnly = rows.getByRole('button', {
        name: /^IDTA (02011 · v1\.0\.3|02031-1 · v1\.0|02059 · v1\.0\.2) /,
      });
      await expect(rows.getByRole('button', { name: /^IDTA 02011 · v1\.1\.4 / })).toHaveCount(1);
      await expect(zipOnly).toHaveCount(code === 'zip' ? 3 : 0);
    }
  }
  await search.fill('IDTA02034 MaterialNumber');
  await expect(rows).toHaveCount(1);
  await expect(view.getByRole('status')).toHaveText('1 release');
  const csv = (await download(page, 'Save CSV')).toString().trim().split('\r\n');
  expect(csv).toHaveLength(2);
  expect(csv[1]).toContain('"IDTA 02034"');
  expect(csv[1]).toContain('"v1.0.1","Yes"');
  await search.fill('unknown-template');
  await expect(button(page, 'Save CSV')).toBeDisabled();
  await button(page, 'Clear filters').click();
  await button(page, 'Compare IDTA website').click();
  await expect(rows).toHaveCount(118);
  await expect(view.getByRole('status')).toHaveText('118 website entries');
  await search.fill('02066');
  await expect(view.getByRole('status')).toHaveText('1 website entry');
  await search.clear();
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

test('reports what a buyer request can use in each guided release without asking for field lists', async ({
  page,
}) => {
  const requests: URL[] = [];
  page.on('request', (request) => requests.push(new URL(request.url())));
  await page.goto('/studio');
  await button(page, 'IDTA catalogue').click();
  const view = dialog(page);
  const rows = view.getByRole('listitem');
  const search = view.getByRole('searchbox');
  const coverage = view.getByRole('combobox', { name: 'Coverage' });
  const section = view.getByRole('region', { name: 'Fields for buyer requests' });
  const figures = (name: string) =>
    section.getByRole('group', { name, exact: true }).locator('dl.libraryChecks dd');
  const open = async (query: string, version: string) => {
    await search.fill(query);
    await view.getByRole('button', { name: new RegExp('^IDTA \\d{5} · v' + version) }).click();
  };
  const back = () => button(page, 'Back to results').click();
  await expect(rows).toHaveCount(75);
  // Opening Studio and the catalogue loads templates and the release list.
  // Browsing, filtering and saving the table should use the data already loaded.
  expect(requests.some((url) => url.pathname === '/api/studio/catalogue')).toBe(true);
  const loaded = requests.length;

  // The one limited release, in the list, in the saved table and in its details.
  await coverage.selectOption('limits');
  await expect(rows).toHaveCount(1);
  await expect(view.getByLabel('Include older patches')).toHaveCount(0);
  const limitedRow = view.getByRole('button', { name: /^IDTA 02021 · v1\.0\.3/ });
  await expect(limitedRow).toContainText('1 buyer field unavailable');
  const table = (await download(page, 'Save CSV')).toString().trim().split('\r\n');
  expect(table).toHaveLength(2);
  expect(
    table[0].endsWith(
      ',"Buyer request guide","Buyer fields","Usable buyer fields","Buyer checks","Unavailable buyer fields"'
    )
  ).toBe(true);
  expect(
    table[1].endsWith(
      ',"02021@1.0.3","216","215",' +
        '"present 215, equals 175, oneOf 175, between 144, languages 6, mediaTypes 3, https 3",' +
        '"TransformationMechanism.RackDrive.MovingPart (conflictingType)"'
    )
  ).toBe(true);
  await limitedRow.click();
  await expect(figures('Power drive train sizing')).toHaveText(['216', '215', '1']);
  await expect(section.getByRole('listitem').first()).toHaveText('Has a value · 215 positions');
  await expect(section.getByRole('listitem').filter({ hasText: 'MovingPart' })).toHaveText(
    /^TransformationMechanism\.RackDrive\.MovingPart\s*The published template gives this position two conflicting types/
  );
  await expect(section.getByText('Acceptance by a receiver')).toBeVisible();
  await back();
  await coverage.selectOption('any');

  // Both templates of the shared 02001 file keep their own figures.
  await open('02001@1.0.3', '1\\.0\\.3');
  await expect(section.getByRole('group')).toHaveCount(2);
  await expect(figures('Module type package')).toHaveText(['4', '4', '0']);
  await expect(figures('Process equipment assembly')).toHaveText(['9', '9', '0']);
  await back();

  // Each guided 02004 patch has its own entry. An earlier patch without a guide has none.
  await open('02004 handover', '2\\.0\\.4');
  await expect(figures('Handover documentation')).toHaveText(['38', '38', '0']);
  const release = view.getByRole('combobox', { name: 'Release' });
  await release.selectOption('2.0.3');
  await expect(figures('Handover Documentation')).toHaveText(['38', '38', '0']);
  await release.selectOption('2.0.2');
  await expect(view.getByRole('heading', { name: 'Original files' })).toBeVisible();
  await expect(section).toHaveCount(0);
  await back();

  await open('IDTA02034', '1\\.0\\.1');
  await expect(figures('Creation and Classification of Materials')).toHaveText(['9', '9', '0']);
  await release.selectOption('1.0');
  await expect(section).toHaveCount(0);
  await back();
  await open('IDTA02066', '1\\.0\\.1');
  await expect(figures('Process Variables for Manufacturing KPIs')).toHaveText(['76', '76', '0']);
  await expect(section.getByRole('listitem').filter({ hasText: 'Between' })).toHaveText(
    'Between, inclusive · 6 positions'
  );
  await back();

  // A deprecated line is never guided, so it has no figures and no notice.
  await search.clear();
  await view.getByRole('combobox', { name: 'Status' }).selectOption('deprecated');
  await expect(rows).toHaveCount(9);
  await expect(rows.getByText(/buyer field/i)).toHaveCount(0);
  await rows.first().getByRole('button').click();
  await expect(view.getByRole('heading', { name: 'Original files' })).toBeVisible();
  await expect(section).toHaveCount(0);
  expect(requests.filter((url) => url.pathname.startsWith('/api/studio/requirements'))).toEqual([]);
  expect(
    requests
      .slice(loaded)
      .filter((url) => url.pathname.startsWith('/api/') || url.href.includes('buyerFieldSupport'))
  ).toEqual([]);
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
    (r) => r.url().endsWith('/api/studio/templates?guides=v6') && r.request().method() === 'GET'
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
  await chooseCatalogueEntry(page, '02034');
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
  await chooseCatalogueEntry(page, '02034');
  await expect(button(page, 'Already in product')).toBeDisabled();
  await button(page, 'Back to results').click();
  await search.fill('PVM APWT');
  await chooseCatalogueEntry(page, '02066');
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
  await saved(page);
  await page.reload();
  const { report, api, environment } = await review(page);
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
  const archive = await download(page, 'Buyer ZIP');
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
  expect(env).toEqual(environment);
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
    await saved(page);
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

test('preserves a saved product across incompatible guide sets and a changed plan, then retries', async ({
  page,
}) => {
  await page.goto('/studio');
  await button(page, 'Open example').click();
  await button(page, 'Use 52062').click();
  await saved(page);
  const product = page.url();

  // An older backend ignores the query and returns only the original three guides.
  let responseKind = 'older';
  await page.route('**/api/studio/templates*', async (route) => {
    if (responseKind === 'current' || route.request().method() !== 'GET') return route.continue();
    const url = new URL(route.request().url());
    if (responseKind === 'older') url.search = '';
    const response = await route.fetch({ url: url.href });
    const data = await response.json();
    if (responseKind === 'partial') delete data['02029-1@1.0.2'];
    if (responseKind === 'changed') data['02029-1@1.0.2'].planSha256 = '0'.repeat(64);
    if (responseKind === 'reference')
      data['02029-1@1.0.2'].reference = data['02001@1.0.3'].reference;
    if (responseKind === 'companion') {
      // Keep the reference consistent so only the PEA-specific check can reject it.
      const primary = data['02001@1.0.3'];
      const companion = data['02001@1.0.3~pea'];
      companion.semanticId = primary.semanticId;
      companion.reference = primary.reference;
    }
    if (responseKind === 'source') data['02006'].sha256 = 'f'.repeat(64);
    if (responseKind === 'version') data['02006'].version = '3.0';
    if (responseKind === 'unknown') data['09999'] = { ...data['02034'], number: '09999' };
    await route.fulfill({ response, json: data });
  });
  await page.reload();
  const mismatch = page.getByText(/needs matching editor services/);
  await expect(mismatch).toBeVisible();
  for (const kind of [
    'unknown',
    'partial',
    'changed',
    'reference',
    'companion',
    'source',
    'version',
  ]) {
    responseKind = kind;
    await Promise.all([
      page.waitForResponse((r) => r.url().endsWith('/api/studio/templates?guides=v6')),
      button(page, 'Retry').click(),
    ]);
    await expect(mismatch).toBeVisible();
    await expect(page).toHaveURL(product);
    await expect(page.getByLabel('Postal code', { exact: true })).toHaveCount(0);
  }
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
  await expect(view.getByRole('status')).toHaveText('1 Version');
  const row = view.getByRole('button', { name: /^IDTA 02066/ });
  await expect(row).toBeVisible();
  await expect(view.getByRole('listitem')).toHaveCount(1);
  expect(await view.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  await row.focus();
  await page.keyboard.press('Enter');
  await expect(button(page, 'Zurück zu den Ergebnissen')).toBeFocused();
  expect(await view.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  await button(page, 'Zurück zu den Ergebnissen').click();
  await search.clear();
  const coverage = view.getByRole('combobox', { name: 'Unterstützung' });
  await coverage.selectOption({ label: 'Kundenfelder mit Einschränkungen' });
  // A native select can truncate its value even when the dialog itself fits.
  await page.evaluate(() => document.fonts.ready.then(() => undefined));
  const releases = view.getByRole('button', { name: 'Versionen', exact: true });
  const lines = await releases.evaluate((button) => {
    const words = document.createRange();
    words.selectNodeContents(button);
    return words.getClientRects().length;
  });
  expect.soft(lines).toBe(1);
  for (const width of [1366, 721, 541, 421, 320]) {
    await page.setViewportSize({ width, height: 800 });
    const space = await coverage.evaluate((select: HTMLSelectElement) => {
      const css = getComputedStyle(select);
      const canvas = document.createElement('canvas').getContext('2d')!;
      canvas.font = `${css.fontWeight} ${css.fontSize} ${css.fontFamily}`;
      const label = canvas.measureText(select.selectedOptions[0].text).width;
      return (
        select.clientWidth - parseFloat(css.paddingLeft) - parseFloat(css.paddingRight) - label
      );
    });
    expect.soft(space, `Room for the German filter at ${width}px`).toBeGreaterThanOrEqual(0);
    expect
      .soft(await view.evaluate((el) => el.scrollWidth - el.clientWidth))
      .toBeLessThanOrEqual(1);
  }
  const limited = view.getByRole('button', { name: /^IDTA 02021/ });
  await expect(limited).toContainText('1 Kundenfeld nicht verfügbar');
  expect(await view.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  await limited.focus();
  await page.keyboard.press('Enter');
  const fields = view.getByRole('region', { name: 'Felder für Kundenanfragen' });
  await expect(fields.locator('dl.libraryChecks dd')).toHaveText(['216', '215', '1']);
  await expect(fields.getByText(/zwei widersprüchliche Typen/)).toBeVisible();
  await expect(fields.getByText('Annahme beim Empfänger')).toBeVisible();
  expect(await view.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  await button(page, 'Zurück zu den Ergebnissen').click();
  await view.getByRole('combobox', { name: 'Unterstützung' }).selectOption('any');
  await search.fill('Prozessvariablen 02066');
  await row.focus();
  await page.keyboard.press('Enter');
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

import { execFileSync } from 'node:child_process';
import { mkdtempSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { expect, test, type Browser, type Locator, type Page } from '@playwright/test';
import { FormEditorPage } from '../../pages/form-editor.page';
import { TemplateSelectorPage } from '../../pages/template-selector.page';
import { button, dialog } from '../suite-11-supplier-studio/studio-helpers';

const PROPERTY = '0173-1#02-AAO677#004';
const TEXT = '0112/2///61360_7#CBA031#001';
const CANARY = 'SYNTHETIC-CANARY'; // stands in for licensed text

const hosts = new Set<string>();
let online: string[];
function watch(page: Page) {
  page.context().on('request', (r) => {
    const url = new URL(r.url());
    if (url.protocol.startsWith('http')) hosts.add(url.host);
    if (url.pathname.endsWith('/private/online')) online.push(r.method());
  });
}
test.beforeEach(({ page }) => {
  online = [];
  watch(page);
});
test.afterEach(() => {
  expect(online, 'no request that may cost money').toEqual([]);
  expect([...hosts].filter((h) => !/^127\.0\.0\.1:1808[23]$/.test(h))).toEqual([]);
});

async function signIn(page: Page, area: Locator, person: string) {
  const [popup] = await Promise.all([
    page.waitForEvent('popup'),
    area.getByRole('button', { name: 'Sign in for licensed dictionaries' }).click(),
  ]);
  await popup.getByRole('link', { name: person }).click();
  await expect(area.getByRole('button', { name: 'Forget sign-in' })).toBeVisible();
}

/** Everything the browser keeps on this device, as text. */
const kept = (page: Page) =>
  page.evaluate(async () => {
    const all: unknown[] = [{ ...localStorage }, { ...sessionStorage }];
    const done = <T>(request: IDBRequest<T>) =>
      new Promise<T>((ok, no) => {
        request.onsuccess = () => ok(request.result);
        request.onerror = () => no(request.error);
      });
    for (const { name } of await indexedDB.databases()) {
      const db = await done(indexedDB.open(name!));
      for (const store of Array.from(db.objectStoreNames))
        all.push(await done(db.transaction(store).objectStore(store).getAll()));
      db.close();
    }
    return JSON.stringify(all);
  });

async function classic(page: Page) {
  const selector = new TemplateSelectorPage(page);
  await selector.goto();
  await selector.selectTemplate('DictionaryTemplate');
  const editor = new FormEditorPage(page);
  await editor.waitForFormReady();
  await editor.goToStep('fill-fields');
  await page.getByRole('checkbox', { name: 'Show semantic IDs' }).check();
  return editor;
}
const classicLookup = (page: Page) =>
  page.getByRole('dialog', { name: 'Semantic dictionary lookup' });

/** All text in a saved file, also inside packages within packages. */
function unpacked(path: string): string {
  const folder = mkdtempSync(join(tmpdir(), 'unpacked-'));
  execFileSync('unzip', ['-q', path, '-d', folder]);
  const files = readdirSync(folder, { recursive: true, encoding: 'utf8' })
    .map((name) => join(folder, name))
    .filter((name) => statSync(name).isFile());
  expect(files).not.toEqual([]);
  return files
    .map((f) => (/\.(aasx|zip)$/.test(f) ? unpacked(f) : readFileSync(f, 'utf8')))
    .join('\n');
}
async function save(page: Page, trigger: Locator) {
  const [file] = await Promise.all([page.waitForEvent('download'), trigger.click()]);
  return file.path();
}
/** The fields of a saved package as the independent reader sees them. */
async function reopened(page: Page, path: string): Promise<Row[]> {
  const answer = await page.request.post('/api/studio/open', {
    multipart: {
      file: { name: 'saved.aasx', mimeType: 'application/zip', buffer: readFileSync(path) },
    },
  });
  expect(answer.ok(), await answer.text()).toBe(true);
  return (await answer.json()).environment.submodels[0].submodelElements;
}

type Row = { idShort: string; semanticId?: { keys: { value: string }[] } };
const cited = (rows: Row[], name: string) =>
  rows.find((r) => r.idShort === name)?.semanticId?.keys.map((k) => k.value);

test('the Classic Editor exports exactly the chosen identifiers and no licensed text', async ({
  page,
}) => {
  const editor = await classic(page);
  const lookup = classicLookup(page);

  // With the keyboard: open, search, choose, apply.
  await editor.getField('Power').getByRole('button', { name: 'Add' }).focus();
  await page.keyboard.press('Enter');
  await signIn(page, lookup, 'ann.engineer');
  await lookup.getByLabel('Name or exact identifier').focus();
  await page.keyboard.type(PROPERTY);
  const hit = lookup.getByRole('list', { name: 'Results' }).getByRole('button');
  await expect(hit).toHaveCount(1);
  await hit.focus();
  await page.keyboard.press('Enter');
  const concept = lookup.getByRole('region', { name: 'Concept' });
  await expect(concept).toContainText(CANARY);
  const use = concept.getByRole('button', { name: 'Use this identifier' });
  await use.focus();
  await page.keyboard.press('Enter');
  await expect(lookup).toHaveCount(0);
  await expect(editor.getField('Power').getByTitle(PROPERTY)).toBeVisible();

  // The template cites something else here, so replacing it takes a second step.
  await editor.getField('Name').getByRole('button', { name: 'Look up' }).click();
  await lookup.getByLabel('Name or exact identifier').fill('synthetic designation');
  await hit.click();
  await expect(use).toBeDisabled();
  await concept.getByRole('checkbox').check();
  await use.click();
  await expect(editor.getField('Name')).toContainText('Differs from the template or file');

  await editor.goToStep('export');
  const text = readFileSync(await save(page, editor.exportJsonButton), 'utf8');
  expect(text).not.toContain(CANARY);
  const rows: Row[] = JSON.parse(text).submodels[0].submodelElements;
  const file = await save(page, editor.exportAasxButton);
  expect(unpacked(file)).not.toContain(CANARY);
  for (const found of [rows, await reopened(page, file)]) {
    expect(cited(found, 'Power')).toEqual([PROPERTY]);
    expect(cited(found, 'Name')).toEqual([TEXT]);
    expect(cited(found, 'Count')).toEqual(['https://example.com/count']);
  }
  expect(await kept(page)).not.toContain(CANARY);
});

test('Escape closes the lookup, returns the focus and changes nothing', async ({ page }) => {
  const editor = await classic(page);
  const add = editor.getField('Power').getByRole('button', { name: 'Add' });
  await add.click();
  await expect(classicLookup(page)).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(classicLookup(page)).toHaveCount(0);
  await expect(add).toBeFocused();
});

test('Supplier Studio cites a concept and keeps licensed text out of the product', async ({
  page,
}) => {
  const rows = [
    { modelType: 'Property', idShort: 'Power', valueType: 'xs:double', value: '1.5' },
    {
      modelType: 'MultiLanguageProperty',
      idShort: 'Designation',
      value: [{ language: 'en', text: 'Pump' }],
    },
  ];
  const own = { modelType: 'Submodel', id: 'urn:example:sub', idShort: 'Own' };
  const shell = {
    modelType: 'AssetAdministrationShell',
    id: 'urn:example:shell',
    assetInformation: { assetKind: 'Type', globalAssetId: 'urn:example:asset' },
    submodels: [{ type: 'ModelReference', keys: [{ type: 'Submodel', value: 'urn:example:sub' }] }],
  };
  const model = {
    assetAdministrationShells: [shell],
    submodels: [{ ...own, submodelElements: rows }],
  };
  await page.goto('/studio');
  await button(page, 'Open file').click();
  await dialog(page)
    .locator('input[type=file]')
    .setInputFiles({
      name: 'own.json',
      mimeType: 'application/json',
      buffer: Buffer.from(JSON.stringify(model)),
    });
  await button(page, 'Open as new draft').click();

  let signedIn = false;
  for (const [name, identifier] of [
    ['Power', PROPERTY],
    ['Designation', TEXT],
  ]) {
    await button(page, 'About ' + name).click();
    await dialog(page).getByRole('button', { name: 'Find a concept' }).click();
    if (!signedIn) await signIn(page, dialog(page), 'ann.engineer');
    signedIn = true;
    await dialog(page).getByLabel('Name or exact identifier').fill(identifier);
    await dialog(page).getByRole('list', { name: 'Results' }).getByRole('button').click();
    await expect(dialog(page).getByRole('region', { name: 'Concept' })).toContainText(CANARY);
    await dialog(page).getByRole('button', { name: 'Use this identifier' }).click();
    await expect(dialog(page)).toHaveCount(0);
  }

  const [request] = await Promise.all([
    page.waitForRequest((r) => r.url().endsWith('/api/studio/review')),
    page
      .getByRole('banner')
      .getByRole('button', { name: /^Review/ })
      .click(),
  ]);
  const sent = request.postData()!;
  expect(sent).not.toContain(CANARY);
  const reviewed: Row[] = JSON.parse(sent).environment.submodels[0].submodelElements;
  expect(cited(reviewed, 'Power')).toEqual([PROPERTY]);
  expect(cited(reviewed, 'Designation')).toEqual([TEXT]);
  await dialog(page).getByRole('button', { name: 'Check the meaning' }).click();
  await expect(
    dialog(page).getByText('The licensed releases confirm every reference.')
  ).toBeVisible();
  await expect(dialog(page)).not.toContainText(CANARY);

  // What leaves this device: the package, the buyer ZIP, the backup and the history.
  const review = page.getByRole('banner').getByRole('button', { name: /^Review/ });
  await dialog(page).getByLabel('File format').selectOption({ label: 'AASX · JSON' });
  const zip = await save(page, dialog(page).getByRole('button', { name: 'Buyer ZIP' }));
  expect(unpacked(zip)).toContain(PROPERTY);
  expect(unpacked(zip)).not.toContain(CANARY);
  await review.click();
  const file = await save(page, dialog(page).getByRole('button', { name: /^Download AASX/ }));
  expect(unpacked(file)).not.toContain(CANARY);
  const found = await reopened(page, file);
  expect(cited(found, 'Power')).toEqual([PROPERTY]);
  expect(cited(found, 'Designation')).toEqual([TEXT]);
  await button(page, 'History').click();
  for (const name of ['Back up draft', 'Download history']) {
    const copy = readFileSync(await save(page, dialog(page).getByRole('button', { name })), 'utf8');
    expect(copy.length).toBeGreaterThan(100);
    expect(copy).not.toContain(CANARY);
  }
  expect(await kept(page)).not.toContain(CANARY);
});

/** Another person on another computer, in the administration of the dictionaries. */
async function manage(browser: Browser, person: string) {
  const page = await browser.newContext().then((c) => c.newPage());
  watch(page);
  const editor = await classic(page);
  await editor.getField('Power').getByRole('button', { name: 'Add' }).click();
  const area = classicLookup(page);
  await signIn(page, area, person);
  await area.getByRole('button', { name: 'Releases and mappings' }).click();
  return area;
}

test('people switch a release and approve a mapping, each within their rights', async ({
  browser,
}) => {
  const ann = await manage(browser, 'ann.engineer');
  await expect(ann.getByText('There are no mappings yet.')).toBeVisible();
  await expect(ann.getByRole('button', { name: /^(Use |Propose)/ })).toHaveCount(0);

  const mia = await manage(browser, 'mia.manager');
  await mia.getByRole('button', { name: 'Use 2.0-synthetic…' }).click();
  const change = mia.getByRole('button', { name: 'Use 2.0-synthetic', exact: true });
  await expect(change).toBeDisabled();
  await mia.getByLabel('Reason').fill('New contract');
  await change.click();
  await expect(mia.getByText('Now in use: 2.0-synthetic')).toBeVisible();

  await mia.getByRole('button', { name: 'Propose a mapping…' }).click();
  await mia.getByLabel('Identifier in the product').fill('https://example.com/count');
  await mia.getByLabel('Identifier in the dictionary').fill(PROPERTY);
  await mia.getByLabel('Why, with your source').fill('Synthetic test');
  await mia.getByRole('button', { name: 'Propose', exact: true }).click();
  await expect(mia.getByText('Waiting for approval · 0/2')).toBeVisible();
  await expect(mia.getByRole('button', { name: /^Approve/ })).toHaveCount(0);

  for (const [person, after] of [
    ['ben.reviewer', 'Waiting for approval · 1/2'],
    ['cem.reviewer', 'Approved'],
  ]) {
    const area = await manage(browser, person);
    await area.getByRole('button', { name: 'Approve…' }).click();
    await area.getByLabel('Reason').fill('Compared both definitions');
    await area.getByRole('button', { name: 'Approve', exact: true }).click();
    await expect(area.getByText(after, { exact: true })).toBeVisible();
    await expect(area.getByRole('button', { name: 'Approve…' })).toHaveCount(0);
  }
});

test('forgetting the sign-in takes the licensed text off the screen', async ({ page }) => {
  const editor = await classic(page);
  await editor.getField('Power').getByRole('button', { name: 'Add' }).click();
  const lookup = classicLookup(page);
  await signIn(page, lookup, 'ann.engineer');
  await lookup.getByLabel('Name or exact identifier').fill(PROPERTY);
  await lookup.getByRole('list', { name: 'Results' }).getByRole('button').click();
  await expect(lookup).toContainText(CANARY);
  await lookup.getByRole('button', { name: 'Forget sign-in' }).click();
  await expect(lookup.getByRole('button', { name: /^Sign in/ })).toBeVisible();
  await expect(page.locator('body')).not.toContainText(CANARY);
});

test('a request that may cost money needs a deliberate yes for this identifier', async ({
  page,
}) => {
  // The test stand has no web service. This only lets the page offer one.
  await page.route('**/private/online/status', (route) =>
    route.fulfill({
      json: {
        providers: [{ provider: 'eclass', health: 'ready', release: '16.0', remainingDaily: 5 }],
      },
    })
  );
  const editor = await classic(page);
  await editor.getField('Power').getByRole('button', { name: 'Add' }).click();
  const lookup = classicLookup(page);
  await signIn(page, lookup, 'ann.engineer');
  const field = lookup.getByLabel('Name or exact identifier');
  await field.fill('0173-1#02-BAA120#008');
  const web = lookup.getByRole('region', { name: 'Web service' });
  const send = web.getByRole('button', { name: 'Send request' });
  await expect(web).toContainText('A request may be charged. Left today: 5');
  await expect(send).toBeDisabled();
  await field.press('Enter');
  await web.getByRole('checkbox').check();
  await expect(send).toBeEnabled();
  // The yes was for the other identifier. Whether anything was sent is checked at the end.
  await field.fill('0173-1#02-BAA120#009');
  await expect(web).toContainText('BAA120#009');
  await expect(send).toBeDisabled();
});

test('an account without the right sees no licensed content', async ({ page }) => {
  const answers: Promise<string>[] = [];
  page.on('response', (r) => {
    if (r.url().includes('/api/semantic/')) answers.push(r.text());
  });
  const editor = await classic(page);
  await editor.getField('Power').getByRole('button', { name: 'Add' }).click();
  const lookup = classicLookup(page);
  await signIn(page, lookup, 'eve.outsider');
  await expect(lookup.getByText('Your account may not read it').first()).toBeVisible();
  for (const words of [PROPERTY, 'synthetic designation']) {
    await Promise.all([
      page.waitForResponse((r) => r.url().includes('/api/semantic/')),
      lookup.getByLabel('Name or exact identifier').fill(words),
    ]);
    await page.waitForLoadState('networkidle');
    await expect(lookup).not.toContainText(CANARY);
  }
  // Not only what the page shows: her browser must not have been given it either.
  expect((await Promise.all(answers)).join('\n')).not.toContain(CANARY);
});

import { readFileSync } from 'node:fs';
import { expect, test, type Browser, type Locator, type Page } from '@playwright/test';
import { button, dialog, review, saved } from '../suite-11-supplier-studio/studio-helpers';

const real = Boolean(process.env.STUDIO_STAND);
// A real step may wait for a lease, a busy connector or the pause after a withdrawal.
const LONG = real ? 10 * 60_000 : 60_000;
const order = readFileSync(
  new URL('../../../../backend/tests/fixtures/p402/json.request.json', import.meta.url)
);
const request = { name: 'request.json', mimeType: 'application/json', buffer: order };

const exchange = (page: Page) => page.getByRole('dialog').last();
const revisions = (page: Page) => exchange(page).getByRole('article', { name: /^Revision / });
const stage = (card: Locator, name: string) => card.getByRole('listitem').filter({ hasText: name });
/** The state itself. "Remote state lost · was confirmed …" is not "Confirmed". */
const says = (card: Locator, name: string, state: string) =>
  stage(card, name).getByText(new RegExp(`^${state}( ·|$)`));
/** The browsers of all people only ever talk to Studio and to the sign-in service. */
const hosts = new Set<string>();
const watch = (page: Page) =>
  page.context().on('request', (r) => {
    if (r.url().startsWith('http')) hosts.add(new URL(r.url()).host);
  });

async function signIn(page: Page, person: string) {
  const [popup] = await Promise.all([
    page.waitForEvent('popup'),
    exchange(page).getByRole('button', { name: 'Sign in', exact: true }).click(),
  ]);
  await popup.getByRole('link', { name: person }).click();
  await expect(exchange(page).getByText('Signed in as ' + person)).toBeVisible();
}

/** Another person on another computer. */
async function open(browser: Browser, person: string) {
  const page = await browser.newContext().then((c) => c.newPage());
  watch(page);
  await page.goto('/studio');
  await page
    .getByRole('banner')
    .getByRole('button', { name: 'Exchange with a buyer', exact: true })
    .click();
  await signIn(page, person);
  return page;
}

async function propose(page: Page, end = '') {
  const { report } = await review(page);
  expect(report.ready).toBe(true);
  await button(page, 'Propose for exchange').click();
  const again = exchange(page).getByRole('button', { name: 'Sign in', exact: true });
  const chooser = exchange(page).locator('input[type=file]');
  await expect(again.or(chooser).first()).toBeAttached();
  if (await again.isVisible()) await signIn(page, 'ann.author');
  await chooser.setInputFiles(request);
  if (end) {
    await exchange(page).getByLabel('Until a fixed time').check();
    await expect(button(page, 'Propose for approval')).toBeDisabled();
    const field = exchange(page).getByLabel(/^Access ends/);
    // Without a limit Chromium takes six digits for the year. The unit tests cover such values.
    await field.focus();
    await page.keyboard.type('01012099000000', { delay: 20 });
    await expect(exchange(page).getByRole('heading', { name: 'Propose this file' })).toBeVisible();
    await expect(field).toHaveValue(/^\d{4}-/);
    await field.fill(end);
  }
  await button(page, 'Propose for approval').click();
  await expect(exchange(page).getByText(/Another person can approve/)).toBeVisible();
  return report.sha256 as string;
}

async function approve(page: Page, digest: string, terms: string) {
  await page.reload();
  await page
    .getByRole('banner')
    .getByRole('button', { name: 'Exchange with a buyer', exact: true })
    .click();
  await signIn(page, 'ben.approver');
  const card = exchange(page).getByRole('article').filter({ hasText: digest });
  await expect(card.getByText(terms)).toBeVisible();
  await card.getByRole('button', { name: 'Approve…' }).click();
  await card.getByLabel('Reason').fill('Checked against the order');
  await card.getByRole('button', { name: 'Approve this revision' }).click();
  await expect(card).toHaveCount(0);
}

/**
 * Wait for a stage. If the connectors collide, ask again as an operator would.
 * `former` is what the stage said before: an earlier receipt stays valid and visible.
 */
async function reaches(page: Page, card: Locator, name: string, state: string, former = '') {
  const target = says(card, name, state);
  const again = card.getByRole('button', { name: 'Ask again' }).first();
  const end = Date.now() + LONG;
  while (!(await target.isVisible()) || (await stage(card, name).innerText()) === former) {
    expect(Date.now(), `${name}: ${state}\n${await card.innerText()}`).toBeLessThan(end);
    if (await again.isVisible()) {
      expect(real, 'only real connectors collide').toBe(true);
      await again.click();
      await card.getByLabel('Why ask again?').fill('The connectors collided');
      await card.getByRole('button', { name: 'Ask again' }).last().click();
      await expect(card.getByLabel('Why ask again?')).toHaveCount(0);
      test.info().annotations.push({ type: 'asked again', description: name });
    }
    await page.waitForTimeout(500);
  }
}

test('author, approver and outsider take a product from draft to withdrawal', async ({
  page,
  browser,
}) => {
  watch(page);
  await page.goto('/studio');
  await button(page, 'Open example').first().click();
  await button(page, 'Use 52062').click();
  await saved(page);
  await button(page, 'Buyer requirements').click();
  await dialog(page).locator('input[type=file]').setInputFiles(request);
  await expect(dialog(page).getByLabel('Buyer name')).toHaveValue('Buyer A');
  await button(page, 'Apply request').click();
  await saved(page);
  const first = await propose(page);
  await expect(exchange(page).getByText('ben.approver')).toHaveCount(0);
  await expect(exchange(page).getByRole('button', { name: 'Approve…' })).toHaveCount(0);

  const outsider = await browser.newContext().then((c) => c.newPage());
  watch(outsider);
  await outsider.goto('/studio');
  await outsider
    .getByRole('banner')
    .getByRole('button', { name: 'Exchange with a buyer', exact: true })
    .click();
  const [popup] = await Promise.all([
    outsider.waitForEvent('popup'),
    exchange(outsider).getByRole('button', { name: 'Sign in', exact: true }).click(),
  ]);
  await popup.getByRole('link', { name: 'eve.outsider' }).click();
  await expect(exchange(outsider).getByText(/may not use this exchange/)).toBeVisible();
  await expect(outsider.getByText(first)).toHaveCount(0);

  const approver = await open(browser, 'ben.approver');
  await approve(approver, first, 'No fixed end');
  await expect(revisions(approver)).toHaveCount(1);
  const one = revisions(approver).first();
  for (const name of [
    'Stored in the repository',
    'Discoverable',
    'Offered',
    'Contract agreed',
    'Transferred',
    'Verified by the recipient',
  ])
    await reaches(approver, one, name, 'Confirmed');
  // Only real connectors ever asked a participant without rights.
  await expect(stage(one, 'Discoverable').getByText(/found nothing/)).toHaveCount(real ? 1 : 0);
  await expect(stage(one, 'Offered').getByText(/was shown none/)).toHaveCount(real ? 1 : 0);
  await approver.screenshot({ path: test.info().outputPath('verified.png') });

  // A changed value makes a new revision. The former approval does not cover it.
  await page.keyboard.press('Escape');
  await expect(exchange(page).getByText('Propose for approval')).toHaveCount(0);
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  const postcode = page.locator('input').filter({ visible: true });
  const values = await postcode.evaluateAll((all) => all.map((i) => (i as HTMLInputElement).value));
  await postcode.nth(values.indexOf('52062')).fill('52070');
  await saved(page);
  // Its access ends at a fixed time, which the approver sees as the exact UTC time.
  const end = '2099-01-01T12:00';
  const second = await propose(page, end);
  expect(second).not.toBe(first);
  await approve(approver, second, new Date(end).toISOString().slice(0, 19) + 'Z');
  await expect(revisions(approver)).toHaveCount(2);
  const current = revisions(approver).filter({ hasText: 'Current' });
  const former = revisions(approver).filter({ hasText: 'Earlier revision' });
  await reaches(approver, current, 'Verified by the recipient', 'Confirmed');
  await expect(current.getByText(/can get the file until/)).toBeVisible();
  await expect(former.getByText(/can get the file until/)).toHaveCount(0);
  await expect(says(former, 'Verified by the recipient', 'Confirmed')).toBeVisible();
  for (const name of ['Stored in the repository', 'Discoverable'])
    await expect(says(former, name, 'Replaced by a newer revision')).toBeVisible();

  // The connectors lose everything. That is shown, and publishing again is a decision.
  expect((await approver.request.post('/stand/restart-connectors')).ok()).toBe(true);
  await reaches(approver, current, 'Offered', 'Remote state lost');
  await expect(says(current, 'Verified by the recipient', 'Confirmed')).toBeVisible();
  await approver.screenshot({ path: test.info().outputPath('lost.png') });
  const receipt = await stage(current, 'Verified by the recipient').innerText();
  await current.getByRole('button', { name: 'Publish approved revision' }).click();
  await reaches(approver, current, 'Offered', 'Confirmed');
  await reaches(approver, current, 'Verified by the recipient', 'Confirmed', receipt);

  await current.getByRole('button', { name: 'Withdraw…' }).click();
  await expect(current.getByText(/Copies the buyer already has stay/)).toBeVisible();
  await current.getByLabel('Reason').fill('Wrong postal code');
  await current.getByRole('button', { name: 'Withdraw this revision' }).click();
  const withdrawn = revisions(approver)
    .filter({ hasText: 'Wrong postal code' })
    .or(revisions(approver).first());
  await reaches(approver, withdrawn.first(), 'Withdrawn', 'Confirmed');
  for (const name of ['Discoverable', 'Offered'])
    await expect(says(withdrawn.first(), name, 'Ended by withdrawal')).toBeVisible();
  await expect(withdrawn.first().getByText(/Neither the recipient nor/)).toHaveCount(real ? 1 : 0);
  // A replaced revision is history. A withdrawn one is not "replaced" by anything.
  await expect(withdrawn.first().getByText(/Replaced by/)).toHaveCount(0);
  await approver.screenshot({ path: test.info().outputPath('withdrawn.png') });

  // Nothing about the sign-in is kept, and no connector was addressed.
  const kept = await approver.evaluate(() =>
    JSON.stringify({ ...localStorage, ...sessionStorage })
  );
  expect(kept).not.toMatch(/eyJ/);
  const studio = new URL(test.info().project.use.baseURL!);
  expect([...hosts].sort()).toEqual([studio.host, `127.0.0.1:${Number(studio.port) + 1}`]);
});

test('the exchange works with the keyboard on a narrow screen', async ({ page }) => {
  // The exchange adds a control to the header. The longest words still have to fit.
  await page.setViewportSize({ width: 320, height: 740 });
  await page.goto('/studio');
  await page.getByRole('button', { name: 'Switch to German' }).click();
  await expect(page.getByRole('link', { name: 'Vollständiger Editor' })).toBeInViewport({
    ratio: 1,
  });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
  await page.getByRole('button', { name: 'Auf Englisch wechseln' }).click();
  await page.setViewportSize({ width: 375, height: 740 });
  const open = page
    .getByRole('banner')
    .getByRole('button', { name: 'Exchange with a buyer', exact: true });
  await open.focus();
  await page.keyboard.press('Enter');
  const [popup] = await Promise.all([
    page.waitForEvent('popup'),
    exchange(page).getByRole('button', { name: 'Sign in', exact: true }).press('Enter'),
  ]);
  await popup.getByRole('link', { name: 'ben.approver' }).press('Enter');
  await expect(revisions(page)).toHaveCount(2);
  // Tab reaches every control in the dialog and never leaves it.
  const controls = exchange(page).locator('button:enabled:visible, summary:visible');
  const count = await controls.count();
  expect(count).toBeGreaterThan(5);
  const reached = new Set<string>();
  for (let i = 0; i <= count + 1; i++) {
    await page.keyboard.press('Tab');
    const at = await page.evaluate(() => {
      const el = document.activeElement!;
      const all = [
        ...document.querySelectorAll(
          'dialog button, dialog summary, [role=dialog] button, [role=dialog] summary'
        ),
      ];
      return el === document.body || el.closest('dialog, [role=dialog]') ? all.indexOf(el) : -2;
    });
    // The browser's own frame may take one stop. Nothing behind the dialog may.
    expect(at).toBeGreaterThanOrEqual(-1);
    if (at >= 0) reached.add(String(at));
  }
  expect(reached.size).toBeGreaterThanOrEqual(count);
  const wide = await exchange(page).evaluate((el) => el.scrollWidth - el.clientWidth);
  expect(wide).toBeLessThanOrEqual(0);
  await page.screenshot({ path: test.info().outputPath('narrow.png') });
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(open).toBeFocused();
});

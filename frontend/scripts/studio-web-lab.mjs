// SPDX-License-Identifier: MPL-2.0
/** The two HTTPS origins of the disposable test realm are the only allowed destinations. */
import assert from 'node:assert/strict';
import { createInterface } from 'node:readline';
import { stdin } from 'node:process';
import { chromium, expect } from '@playwright/test';
import { reach } from './studio-keyboard.mjs';

// Never expose synthetic credentials or callback URLs in process arguments.
const lines = createInterface({ input: stdin, crlfDelay: Infinity })[Symbol.asyncIterator]();
export async function receive() {
  const { done, value } = await lines.next();
  if (done) throw new Error('Loopback lab disconnected.');
  return JSON.parse(value);
}
export const cfg = await receive();
assert.match(cfg.origin, /^https:\/\/localhost:\d+$/);
assert.match(cfg.issuer, /^https:\/\/login\.studio\.localhost:\d+\/realms\/site$/);
const allowed = new Set([cfg.origin, new URL(cfg.issuer).origin]);
const pins = [cfg.pins.web, cfg.pins.login];
for (const pin of pins) assert.match(pin, /^[a-zA-Z0-9+/]{43}=$/);
export const browser =
  cfg.engine && cfg.engine !== 'chromium'
    ? await (await import('./studio-browser-container.mjs')).launch(cfg)
    : await chromium.launch({
        headless: true,
        args: ['--ignore-certificate-errors-spki-list=' + pins.join(',')],
      });

export async function press(locator) {
  if (cfg.keys) {
    await reach(locator);
    await locator.page().keyboard.press('Enter');
    return;
  }
  await locator.waitFor();
  await expect(locator).toBeEnabled();
  await locator.focus();
  assert.ok(await locator.evaluate((el) => el === document.activeElement));
  await locator.press('Enter');
}
export async function labPage(onError, screenAudit = false, witness) {
  const context = await browser.newContext({
    viewport: cfg.viewport ?? { width: 1440, height: 900 },
    locale: 'en-GB',
    reducedMotion: 'reduce',
    forcedColors: cfg.appearance === 'forced' ? 'active' : 'none',
  });
  await context.route('**/*', (route) =>
    allowed.has(new URL(route.request().url()).origin) ? route.continue() : route.abort()
  );
  if (witness) {
    // Match only the disposable Studio origin. Do not retain URL parameters,
    // paths with customer values, identity-provider traffic or request headers.
    context.on('response', (response) => {
      const url = new URL(response.url());
      if (url.origin !== cfg.origin || !/^\/(api|ops)\//.test(url.pathname)) return;
      const path = url.pathname
        .replace(/^\/api\/studio\/guides\/[^/]+$/, '/api/studio/guides/{code}')
        .replace(
          /^\/api\/studio\/requirements\/fields\/[^/]+$/,
          '/api/studio/requirements/fields/{code}'
        );
      const request = response.headers()['x-request-id'];
      const method = response.request().method();
      witness.push({
        request,
        time: Math.floor(Date.now() / 1000),
        method: ['GET', 'POST'].includes(method) ? method : 'other',
        route: path,
        status: response.status(),
      });
    });
  }
  const page = await context.newPage();
  page.setDefaultTimeout(15000);
  if (screenAudit && cfg.axe) await page.addInitScript({ path: cfg.axe });
  page.on('pageerror', (e) => onError(e.name));
  await page.goto(cfg.origin + '/studio');
  if (cfg.appearance === 'spaced') {
    // Simulate user spacing overrides while keeping the production CSP active.
    await page.evaluate(() => {
      const sheet = new CSSStyleSheet();
      sheet.replaceSync(
        '*{line-height:1.5!important;letter-spacing:0.12em!important;word-spacing:0.16em!important}p{margin-block-end:2em!important}'
      );
      document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
    });
  }
  return page;
}

// A cold issuer can spend time both opening the form and processing its first
// submission. Bound each phase separately, without retrying any credentials.
const issuerTimeout = 45_000;

async function loginForm(page, account, mode, observePopup = () => {}) {
  const enter = page.getByRole('button', { name: /^(Sign in|Anmelden)$/ });
  await enter.waitFor();
  observePopup(null);
  const [popup] = await Promise.all([page.waitForEvent('popup'), press(enter)]);
  observePopup(popup);
  popup.setDefaultTimeout(15000);
  // Studio opens a blank window before discovery. Give the first response
  // from a freshly started realm its own deadline, separate from form readiness.
  const issuer = new URL(cfg.issuer);
  await popup.waitForURL(
    (url) => url.origin === issuer.origin && url.pathname.startsWith(issuer.pathname + '/'),
    { waitUntil: 'commit', timeout: issuerTimeout }
  );
  await popup.locator('input[name="password"]').waitFor();
  // The issuer can still move focus while loading its login form. Wait for
  // that document, after the initial blank popup has navigated, before typing.
  await popup.waitForLoadState('load');
  assert.equal(new URL(popup.url()).origin, issuer.origin);
  const username = popup.locator('input[name="username"]');
  if (await username.isVisible()) await username.fill(account);
  else assert.equal(mode, 'resume');
  const password = popup.locator('input[name="password"]');
  await password.fill(cfg.users[account]);
  return { popup, password };
}

// Only for the two generated accounts in the recovery drill. Prove a local
// issuer refusal as well as the absence of a session in the application.
export async function checkRecoveredDenials(page, fixture) {
  assert.ok(['trial-00', 'trial-01'].includes(fixture));
  const { popup, password } = await loginForm(page, fixture, 'start');
  let session = false;
  page.on('request', (request) => {
    if (request.url() === cfg.origin + '/api/session') session = true;
  });
  const [response] = await Promise.all([
    popup.waitForResponse(
      (response) =>
        response.url().startsWith(cfg.issuer + '/login-actions/authenticate') &&
        response.request().method() === 'POST',
      { timeout: issuerTimeout }
    ),
    password.press('Enter', { timeout: issuerTimeout }),
  ]);
  assert.equal(response.status(), 200);
  assert.equal(new URL(popup.url()).origin, new URL(cfg.issuer).origin);
  await popup
    .getByText(/account is disabled/i)
    .first()
    .waitFor();
  // The issuer keeps its form open after a refusal. End the pending
  // sign-in through Studio's own Cancel action before trying again.
  await page.getByRole('button', { name: 'Cancel', exact: true }).click();
  assert.equal(session, false);
  await expect(page.getByRole('button', { name: 'Sign in', exact: true })).toBeVisible();
}

// A rejected navigation can include the entire authorization URL. Report
// only a fixed category, whether the request event or the exception arrives first.
function transportFailure(text, fallback) {
  // Only accept the leading transport error, never a URL parameter or call log.
  const reason = /^(?:(?:page|frame)\.waitForURL: )?net::(ERR_[A-Z0-9_]+)(?:\s|$)/.exec(text)?.[1];
  return (
    {
      ERR_ABORTED: 'aborted',
      ERR_CONNECTION_CLOSED: 'closed',
      ERR_CONNECTION_RESET: 'reset',
      ERR_CONNECTION_REFUSED: 'refused',
      ERR_NAME_NOT_RESOLVED: 'dns',
      ERR_CERT_AUTHORITY_INVALID: 'tls',
      ERR_SSL_PROTOCOL_ERROR: 'tls',
      ERR_HTTP2_PROTOCOL_ERROR: 'protocol',
      ERR_TIMED_OUT: 'timeout',
      ERR_CONNECTION_TIMED_OUT: 'timeout',
      ERR_EMPTY_RESPONSE: 'empty-response',
      ERR_ADDRESS_UNREACHABLE: 'unreachable',
      ERR_NETWORK_CHANGED: 'network-changed',
      ERR_BLOCKED_BY_CLIENT: 'blocked',
      ERR_BLOCKED_BY_RESPONSE: 'blocked',
    }[reason] ?? fallback
  );
}

export async function enterAs(page, account, mode = 'start') {
  // Report only a fixed step and an HTTP status. Playwright errors can
  // contain the sign-in URL, form contents or bearer credentials.
  const stages = new Map([
    [cfg.issuer + '/.well-known/openid-configuration', 'discovery'],
    [cfg.issuer + '/protocol/openid-connect/auth', 'authorization'],
    [cfg.issuer + '/login-actions/authenticate', 'authentication'],
    [cfg.origin + '/studio-assets/signed-in.html', 'callback'],
    [cfg.issuer + '/protocol/openid-connect/token', 'exchange'],
    [cfg.origin + '/api/session', 'session'],
  ]);
  let last = 'start';
  let signInWindow;
  const observePopup = (popup) => {
    signInWindow = popup;
    // Discovery may begin before Playwright delivers the popup event.
    if (last === 'start' || last === 'popup opening')
      last = popup ? 'popup waiting' : 'popup opening';
  };
  const stageOf = (event) => {
    const url = new URL(event.url());
    return stages.get(url.origin + url.pathname);
  };
  const started = (request) => {
    const stage = stageOf(request);
    if (
      stage === 'authorization' ||
      (stage === 'discovery' && request.method() === 'GET') ||
      (stage === 'authentication' && request.method() === 'POST')
    )
      last = stage + ' pending';
  };
  const failed = (request) => {
    const stage = stageOf(request);
    if (stage === 'authorization') {
      last = 'authorization ' + transportFailure(request.failure()?.errorText, 'request-failed');
    } else if (
      (stage === 'discovery' && request.method() === 'GET') ||
      (stage === 'authentication' && request.method() === 'POST')
    ) {
      // Only the matching issuer request can supply a transport category.
      // A popup can close or a response wait can fail for other reasons.
      const text = request.failure()?.errorText;
      const reason = typeof text === 'string' && text.startsWith('net::') ? text : '';
      const prefix = stage === 'discovery' ? 'discovery GET ' : 'authentication POST ';
      last = prefix + transportFailure(reason, 'request-failed');
    }
  };
  const track = (response) => {
    const stage = stageOf(response);
    if (stage) last = stage + ' ' + response.status();
  };
  const context = page.context();
  context.on('request', started);
  context.on('requestfailed', failed);
  context.on('response', track);
  try {
    const { password } = await loginForm(page, account, mode, observePopup);
    last = 'submit';
    const [reply] = await Promise.all([
      page.waitForResponse(
        (r) => r.url() === cfg.origin + '/api/session' && r.request().method() === 'GET',
        { timeout: issuerTimeout }
      ),
      password.press('Enter', { timeout: issuerTimeout }),
    ]);
    // Use only the temporary realm's own tokens and this lab's same-origin routes.
    const credentials = await reply.request().headerValue('authorization');
    assert.ok(credentials);
    return { reply, credentials };
  } catch (error) {
    // Either source can carry a more precise error. Keep timeouts of a
    // pending wait distinct from explicit transport timeouts.
    if (last === 'popup waiting') {
      if (signInWindow.isClosed()) last = 'popup closed';
      else last = error.name === 'TimeoutError' ? 'popup timeout' : 'popup navigation-failed';
    } else if (error.name !== 'TimeoutError') {
      if (last === 'authorization pending' || last === 'authorization request-failed') {
        const fallback = last === 'authorization pending' ? 'navigation-failed' : 'request-failed';
        last = 'authorization ' + transportFailure(error.message, fallback);
      } else if (last === 'authentication pending') {
        last = 'authentication failed';
      }
    }
    process.stderr.write('Sign-in step ' + last + '\n');
    throw error;
  } finally {
    context.off('request', started);
    context.off('requestfailed', failed);
    context.off('response', track);
  }
}

// @vitest-environment node
// SPDX-License-Identifier: MPL-2.0
import { EventEmitter } from 'node:events';
import { stderr } from 'node:process';
import { expect, it, vi } from 'vitest';

// Exercise the real diagnostics with a synthetic popup. No browser, form,
// network connection or sign-in credentials are needed.
vi.mock('node:readline', () => ({
  createInterface: () => ({
    async *[Symbol.asyncIterator]() {
      yield JSON.stringify({
        origin: 'https://localhost:8765',
        issuer: 'https://login.studio.localhost:8766/realms/site',
        users: { denied: 'simulation' },
        pins: { web: 'a'.repeat(43) + '=', login: 'b'.repeat(43) + '=' },
      });
    },
  }),
}));
vi.mock('@playwright/test', () => ({
  chromium: { launch: async () => ({}) },
  expect: () => ({ toBeEnabled: async () => {} }),
}));

const { enterAs, cfg } = await import('../scripts/studio-web-lab.mjs');
const url = cfg.issuer + '/protocol/openid-connect/auth?state=private';

async function failure(event, message, name = 'Error') {
  const context = new EventEmitter();
  const request = {
    url: () => url,
    failure: () => ({ errorText: event }),
  };
  const popup = {
    setDefaultTimeout() {},
    async waitForURL() {
      context.emit('request', request);
      if (event !== null) context.emit('requestfailed', request);
      throw Object.assign(new Error(message), { name });
    },
  };
  const button = {
    waitFor() {},
    focus() {},
    evaluate: () => true,
    press: vi.fn(),
  };
  const page = {
    context: () => context,
    getByRole: () => button,
    waitForEvent: () => popup,
  };
  const printed = vi.spyOn(stderr, 'write').mockReturnValue(true);
  try {
    await expect(enterAs(page, 'denied')).rejects.toThrow(message);
    expect(button.press).toHaveBeenCalledTimes(1);
    expect(context.eventNames()).toEqual([]);
    expect(printed).toHaveBeenCalledTimes(1);
    return printed.mock.calls[0][0];
  } finally {
    printed.mockRestore();
  }
}

it.each([
  ['ERR_EMPTY_RESPONSE', 'empty-response'],
  ['ERR_NETWORK_CHANGED', 'network-changed'],
  ['ERR_ADDRESS_UNREACHABLE', 'unreachable'],
  ['ERR_CONNECTION_TIMED_OUT', 'timeout'],
  ['ERR_BLOCKED_BY_RESPONSE', 'blocked'],
  ['ERR_CONNECTION_RESET', 'reset'],
  ['ERR_SSL_PROTOCOL_ERROR', 'tls'],
])('uses a fixed category for %s in either event order', async (code, result) => {
  const reason = 'net::' + code;
  const message = 'page.waitForURL: ' + reason + ' at ' + url;
  const expected = 'Sign-in step authorization ' + result + '\n';
  expect(await failure(reason, url)).toBe(expected);
  expect(await failure(null, message)).toBe(expected);
  expect(await failure('net::ERR_FAILED', message)).toBe(expected);
});

it('distinguishes a failed request from a navigation exception and a pending wait', async () => {
  expect(await failure('net::ERR_FAILED', url)).toBe('Sign-in step authorization request-failed\n');
  expect(await failure(null, url)).toBe('Sign-in step authorization navigation-failed\n');
  expect(await failure(null, url, 'TimeoutError')).toBe('Sign-in step authorization pending\n');
  expect(await failure('net::ERR_CONNECTION_REFUSED', 'net::ERR_FAILED')).toBe(
    'Sign-in step authorization refused\n'
  );
});

it('never derives a reason from a URL parameter or from the call log', async () => {
  const text = url + '&detail=net::ERR_CONNECTION_RESET\nCall log: net::ERR_ABORTED';
  expect(await failure(null, text)).toBe('Sign-in step authorization navigation-failed\n');
  expect(await failure('unlisted ' + text, url)).toBe('Sign-in step authorization request-failed\n');
});

async function submit({ event, method = 'POST', sameIssuer = true, status, timeout = true }) {
  const context = new EventEmitter();
  const endpoint = (sameIssuer ? cfg.issuer : cfg.origin) + '/login-actions/authenticate?state=private';
  const request = {
    url: () => endpoint,
    method: () => method,
    failure: () => ({ errorText: event }),
  };
  const error = Object.assign(new Error('Stopped at ' + endpoint), {
    name: timeout ? 'TimeoutError' : 'Error',
  });
  let cancel;
  const password = {
    waitFor() {},
    fill: vi.fn(),
    press: vi.fn(() => {
      context.emit('request', request);
      if (event !== undefined) context.emit('requestfailed', request);
      if (status !== undefined) context.emit('response', { url: request.url, status: () => status });
      cancel(error);
    }),
  };
  const username = { isVisible: () => true, fill: vi.fn() };
  const popup = {
    url: () => url,
    setDefaultTimeout() {},
    waitForURL() {},
    waitForLoadState() {},
    locator: (selector) => (selector.includes('username') ? username : password),
  };
  const button = {
    waitFor() {},
    focus() {},
    evaluate: () => true,
    press: vi.fn(),
  };
  const page = {
    context: () => context,
    getByRole: () => button,
    waitForEvent: () => popup,
    waitForResponse: () =>
      new Promise((_, reject) => {
        cancel = reject;
      }),
  };
  const printed = vi.spyOn(stderr, 'write').mockReturnValue(true);
  try {
    await expect(enterAs(page, 'denied')).rejects.toBe(error);
    expect(button.press).toHaveBeenCalledTimes(1);
    expect(password.press).toHaveBeenCalledTimes(1);
    expect(username.fill).toHaveBeenCalledTimes(1);
    expect(password.fill).toHaveBeenCalledTimes(1);
    expect(context.eventNames()).toEqual([]);
    expect(printed).toHaveBeenCalledTimes(1);
    return printed.mock.calls[0][0];
  } finally {
    printed.mockRestore();
  }
}

it.each([
  ['ERR_ABORTED', 'aborted'],
  ['ERR_CONNECTION_CLOSED', 'closed'],
  ['ERR_CONNECTION_RESET', 'reset'],
  ['ERR_CONNECTION_REFUSED', 'refused'],
  ['ERR_NAME_NOT_RESOLVED', 'dns'],
  ['ERR_CERT_AUTHORITY_INVALID', 'tls'],
  ['ERR_SSL_PROTOCOL_ERROR', 'tls'],
  ['ERR_HTTP2_PROTOCOL_ERROR', 'protocol'],
  ['ERR_TIMED_OUT', 'timeout'],
  ['ERR_CONNECTION_TIMED_OUT', 'timeout'],
  ['ERR_EMPTY_RESPONSE', 'empty-response'],
  ['ERR_ADDRESS_UNREACHABLE', 'unreachable'],
  ['ERR_NETWORK_CHANGED', 'network-changed'],
  ['ERR_BLOCKED_BY_CLIENT', 'blocked'],
  ['ERR_BLOCKED_BY_RESPONSE', 'blocked'],
  ['ERR_FAILED', 'request-failed'],
])('classifies a failed authentication POST once for %s', async (code, category) => {
  const event = 'net::' + code + ' at ' + url;
  expect(await submit({ event })).toBe('Sign-in step authentication POST ' + category + '\n');
});

it('ignores a foreign origin, a GET and transport text embedded in arbitrary input', async () => {
  const event = 'net::ERR_CONNECTION_RESET';
  expect(await submit({ event, sameIssuer: false })).toBe('Sign-in step submit\n');
  expect(await submit({ event, method: 'GET' })).toBe('Sign-in step submit\n');
  for (const text of [url + '&reason=' + event, 'detail\n' + event, 'unlisted', null]) {
    expect(await submit({ event: text })).toBe('Sign-in step authentication POST request-failed\n');
  }
});

it('distinguishes an unanswered wait, a rejected wait and a real issuer response', async () => {
  expect(await submit({})).toBe('Sign-in step authentication pending\n');
  expect(await submit({ timeout: false })).toBe('Sign-in step authentication failed\n');
  expect(await submit({ status: 503 })).toBe('Sign-in step authentication 503\n');
});

async function beforeForm({
  opened = true,
  closed = false,
  timeout = false,
  started = false,
  failure,
  status,
  sameIssuer = true,
  method = 'GET',
  early = false,
}) {
  const context = new EventEmitter();
  const endpoint =
    (sameIssuer ? cfg.issuer : cfg.origin) + '/.well-known/openid-configuration?state=private';
  const event = {
    url: () => endpoint,
    method: () => method,
    failure: () => ({ errorText: failure }),
    status: () => status,
  };
  const error = Object.assign(new Error('Stopped at ' + endpoint), {
    name: timeout ? 'TimeoutError' : 'Error',
  });
  const signal = () => {
    if (started || failure || status) context.emit('request', event);
    if (failure) context.emit('requestfailed', event);
    if (status) context.emit('response', event);
  };
  const popup = {
    setDefaultTimeout() {},
    isClosed: () => closed,
    async waitForURL() {
      if (!early) signal();
      throw error;
    },
  };
  const button = {
    waitFor() {},
    focus() {},
    evaluate: () => true,
    press: vi.fn(),
  };
  const page = {
    context: () => context,
    getByRole: () => button,
    async waitForEvent(name) {
      expect(name).toBe('popup');
      if (!opened) throw error;
      if (early) signal();
      return popup;
    },
  };
  const printed = vi.spyOn(stderr, 'write').mockReturnValue(true);
  try {
    await expect(enterAs(page, 'denied')).rejects.toBe(error);
    expect(context.eventNames()).toEqual([]);
    expect(printed).toHaveBeenCalledTimes(1);
    return printed.mock.calls[0][0];
  } finally {
    printed.mockRestore();
  }
}

it.each([
  [{ opened: false }, 'popup opening'],
  [{ closed: true }, 'popup closed'],
  [{ timeout: true }, 'popup timeout'],
  [{}, 'popup navigation-failed'],
  [{ started: true, timeout: true }, 'discovery pending'],
  [{ early: true, started: true, closed: true }, 'discovery pending'],
  [{ failure: 'net::ERR_CONNECTION_REFUSED' }, 'discovery GET refused'],
  [{ early: true, failure: 'net::ERR_CONNECTION_RESET', closed: true }, 'discovery GET reset'],
  [{ failure: 'net::ERR_NAME_NOT_RESOLVED' }, 'discovery GET dns'],
  [{ failure: 'net::ERR_FAILED' }, 'discovery GET request-failed'],
  [{ failure: 'net::ERR_EMPTY_RESPONSE' }, 'discovery GET empty-response'],
  [{ status: 503, closed: true }, 'discovery 503'],
  [{ early: true, status: 200 }, 'discovery 200'],
])('keeps only the fixed pre-form stage for %j', async (scenario, label) => {
  expect(await beforeForm(scenario)).toBe('Sign-in step ' + label + '\n');
});

it('ignores other discovery origins, methods and strings containing a transport token', async () => {
  const failure = 'net::ERR_CONNECTION_RESET';
  for (const other of [{ sameIssuer: false }, { method: 'POST' }]) {
    expect(await beforeForm({ ...other, failure })).toBe('Sign-in step popup navigation-failed\n');
  }
  for (const text of [url + '&error=' + failure, 'detail\n' + failure]) {
    expect(await beforeForm({ failure: text })).toBe('Sign-in step discovery GET request-failed\n');
  }
});

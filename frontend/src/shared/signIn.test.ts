import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { signIn } from './signIn';

const login = { issuer: 'https://id.test/realm', clientId: 'studio', audience: 'exchange' };
const t = (en: string) => en;
const service = {
  issuer: login.issuer,
  authorization_endpoint: 'https://id.test/auth',
  token_endpoint: 'https://id.test/token',
};
const reply = (body: unknown, ok = true) => ({ ok, json: async () => body }) as Response;
const popup = { location: { href: '' }, close: vi.fn() };
const signal = () => new AbortController().signal;

/** Answer as the sign-in service does once the popup shows its page. */
async function answer(change: (q: URLSearchParams) => Record<string, string>) {
  await vi.waitFor(() => expect(popup.location.href).not.toBe(''));
  const asked = new URL(popup.location.href).searchParams;
  const channel = new BroadcastChannel('studio-sign-in');
  channel.postMessage('?' + new URLSearchParams(change(asked)));
  channel.close();
  return asked;
}

beforeEach(() => {
  popup.location.href = '';
  popup.close.mockClear();
  vi.stubGlobal(
    'open',
    vi.fn(() => popup)
  );
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: URL | string) =>
      String(url).endsWith('openid-configuration')
        ? reply(service)
        : reply({ access_token: 'secret', expires_in: 60 })
    )
  );
});
afterEach(() => vi.unstubAllGlobals());

describe('sign-in', () => {
  it('proves with PKCE that the same page asked, and stores nothing', async () => {
    const done = signIn(login, t, signal());
    const asked = await answer((q) => ({ state: q.get('state')!, code: 'c1', iss: login.issuer }));
    const session = await done;
    expect(session.token).toBe('secret');
    expect(session.until).toBeGreaterThan(Date.now());
    const body = vi.mocked(fetch).mock.calls[1][1]!.body as URLSearchParams;
    const digest = await crypto.subtle.digest(
      'SHA-256',
      new TextEncoder().encode(body.get('code_verifier')!)
    );
    const expected = btoa(String.fromCharCode(...new Uint8Array(digest)));
    expect(asked.get('code_challenge')).toBe(
      expected.replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
    );
    expect(asked.get('code_challenge_method')).toBe('S256');
    expect(body.get('redirect_uri')).toBe(asked.get('redirect_uri'));
    expect(JSON.stringify({ ...localStorage, ...sessionStorage })).not.toContain('secret');
    expect(popup.close).toHaveBeenCalled();
  });

  it('ignores the answer to another window', async () => {
    const done = signIn(login, t, signal());
    await answer(() => ({ state: 'other', code: 'stolen' }));
    await answer((q) => ({ state: q.get('state')!, code: 'mine' }));
    await done;
    const body = vi.mocked(fetch).mock.calls[1][1]!.body as URLSearchParams;
    expect(body.get('code')).toBe('mine');
  });

  it.each([
    ['an error', { error: 'access_denied' }],
    ['another issuer', { code: 'c', iss: 'https://evil.test' }],
  ])('refuses %s', async (_, given) => {
    const done = signIn(login, t, signal());
    const refused = expect(done).rejects.toThrow('Sign-in was refused.');
    await answer((q) => ({ state: q.get('state')!, ...given }));
    await refused;
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it.each([
    ['another identity', { ...service, issuer: 'https://evil.test' }, 'another identity'],
    ['plain HTTP', { ...service, token_endpoint: 'http://id.test/token' }, 'HTTPS'],
  ])('refuses a service with %s', async (_, given, words) => {
    vi.mocked(fetch).mockResolvedValueOnce(reply(given));
    await expect(signIn(login, t, signal())).rejects.toThrow(words);
    expect(popup.location.href).toBe('');
    expect(popup.close).toHaveBeenCalled();
  });

  it('says so when the browser blocks the window', async () => {
    vi.mocked(open).mockReturnValueOnce(null);
    await expect(signIn(login, t, signal())).rejects.toThrow('blocked');
    expect(fetch).not.toHaveBeenCalled();
  });

  it('stops when the dialog is closed', async () => {
    const controller = new AbortController();
    const done = signIn(login, t, controller.signal);
    const stopped = expect(done).rejects.toThrow();
    await vi.waitFor(() => expect(popup.location.href).not.toBe(''));
    controller.abort();
    await stopped;
    expect(popup.close).toHaveBeenCalled();
  });
});

describe('managed sign-in', () => {
  const endpoints = {
    issuer: login.issuer,
    authorization_endpoint: login.issuer + '/protocol/openid-connect/auth',
    token_endpoint: login.issuer + '/protocol/openid-connect/token',
  };
  it('requests fresh authentication and forbids discovery and credential redirects', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(reply(endpoints));
    const done = signIn(login, t, signal(), { keycloak: true });
    const asked = await answer((q) => ({
      state: q.get('state')!,
      code: 'valid',
      iss: login.issuer,
    }));
    await done;
    expect(asked.get('prompt')).toBe('login');
    expect(vi.mocked(fetch).mock.calls.map((call) => call[1]?.redirect)).toEqual([
      'error',
      'error',
    ]);
  });
  it('refuses different issuer endpoints before opening a login page', async () => {
    await expect(signIn(login, t, signal(), { keycloak: true })).rejects.toThrow('Unexpected');
    expect(fetch).toHaveBeenCalledOnce();
  });
  it('requires a matching response issuer for the managed Keycloak client', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(reply(endpoints));
    const done = signIn(login, t, signal(), { keycloak: true });
    const refused = expect(done).rejects.toThrow('Sign-in was refused');
    await answer((q) => ({ state: q.get('state')!, code: 'c' }));
    await refused;
    expect(fetch).toHaveBeenCalledOnce();
  });
});

// SPDX-License-Identifier: MPL-2.0
/**
 * Sign-in for the exchange and for licensed dictionaries: authorization code with PKCE in a second window.
 *
 * The token stays in the memory of this page. It is never stored, so a reload asks
 * for a new sign-in, which most services answer without a password.
 */
import { send } from './http';
import type { Text } from './locale';

export interface Login {
  issuer: string;
  clientId: string;
  audience: string;
}
export interface Session {
  token: string;
  /** When the token ends, in milliseconds. */
  until: number;
}

const LIMIT = 5 * 60_000;

function encode(raw: Uint8Array) {
  return btoa(String.fromCharCode(...raw))
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=+$/, '');
}
const random = () => encode(crypto.getRandomValues(new Uint8Array(32)));

/** An address of the sign-in service. Plain HTTP is only accepted on this computer. */
function safe(address: unknown): URL {
  const url = new URL(String(address));
  const local = ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname);
  if (url.protocol !== 'https:' && !(url.protocol === 'http:' && local))
    throw new Error('The sign-in service must use HTTPS.');
  return url;
}

function answered(state: string, signal: AbortSignal): Promise<URLSearchParams> {
  return new Promise((resolve, reject) => {
    const channel = new BroadcastChannel('studio-sign-in');
    const finish = (then: () => void) => {
      clearTimeout(timer);
      channel.close();
      signal.removeEventListener('abort', stop);
      then();
    };
    const stop = () => finish(() => reject(signal.reason));
    const timer = setTimeout(
      () => finish(() => reject(new Error('Sign-in was not completed in five minutes.'))),
      LIMIT
    );
    signal.addEventListener('abort', stop, { once: true });
    channel.onmessage = (message) => {
      const answer = new URLSearchParams(String(message.data));
      // Another Studio window may be signing in at the same time.
      if (answer.get('state') === state) finish(() => resolve(answer));
    };
  });
}

/** Call this directly from a click, or the browser blocks the window. */
export async function signIn(
  login: Login,
  t: Text,
  signal: AbortSignal,
  options?: { keycloak: true }
): Promise<Session> {
  const popup = window.open('', 'studio-sign-in', 'popup,width=520,height=680');
  if (!popup)
    throw new Error(
      t(
        'The browser blocked the sign-in window. Allow it and try again.',
        'Der Browser hat das Anmeldefenster blockiert. Bitte erlauben und erneut versuchen.'
      )
    );
  try {
    const issuer = login.issuer.replace(/\/$/, '');
    safe(issuer);
    const found = await send(issuer + '/.well-known/openid-configuration', {
      signal,
      ...(options?.keycloak ? { redirect: 'error' as const } : {}),
    });
    if (!found.ok) throw new Error('The sign-in service is unavailable.');
    const service = await found.json();
    if (String(service.issuer).replace(/\/$/, '') !== issuer)
      throw new Error('The sign-in service has another identity than configured.');
    const authorize = safe(service.authorization_endpoint);
    const exchange = safe(service.token_endpoint);
    if (options?.keycloak) {
      if (
        authorize.href !== issuer + '/protocol/openid-connect/auth' ||
        exchange.href !== issuer + '/protocol/openid-connect/token'
      )
        throw new Error('Unexpected sign-in endpoints.');
      authorize.searchParams.set('prompt', 'login');
    }
    const [state, verifier] = [random(), random()];
    const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier));
    const back = location.origin + '/studio-assets/signed-in.html';
    for (const [key, value] of Object.entries({
      response_type: 'code',
      client_id: login.clientId,
      redirect_uri: back,
      scope: 'openid',
      audience: login.audience,
      state,
      code_challenge: encode(new Uint8Array(digest)),
      code_challenge_method: 'S256',
    }))
      authorize.searchParams.set(key, value);
    signal.throwIfAborted();
    const waiting = answered(state, signal);
    popup.location.href = authorize.href;
    const answer = await waiting;
    const code = answer.get('code');
    const from = answer.get('iss');
    if (
      !code ||
      answer.has('error') ||
      (options?.keycloak ? from !== issuer : from !== null && from.replace(/\/$/, '') !== issuer)
    )
      throw new Error(t('Sign-in was refused.', 'Die Anmeldung wurde abgelehnt.'));
    const given = await send(exchange, {
      method: 'POST',
      ...(options?.keycloak ? { redirect: 'error' as const } : {}),
      body: new URLSearchParams({
        grant_type: 'authorization_code',
        code,
        redirect_uri: back,
        client_id: login.clientId,
        code_verifier: verifier,
      }),
      signal,
    });
    const session = given.ok ? await given.json() : {};
    if (typeof session.access_token !== 'string' || !session.access_token)
      throw new Error(t('Sign-in was refused.', 'Die Anmeldung wurde abgelehnt.'));
    const seconds = Number(session.expires_in);
    return {
      token: session.access_token,
      until: Date.now() + (seconds > 0 ? seconds : 300) * 1000,
    };
  } finally {
    popup.close();
  }
}

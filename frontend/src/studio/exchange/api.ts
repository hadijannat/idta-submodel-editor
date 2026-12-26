// SPDX-License-Identifier: MPL-2.0
/** The exchange routes of our own server. The browser never reaches a connector. */
import { API_BASE_URL } from '../../services/apiBase';
import { send } from '../../shared/http';
import { studioOnly } from '../runtime';
import type { Login } from '../../shared/signIn';

const base = API_BASE_URL + '/api/exchange';

export class ExchangeError extends Error {
  constructor(
    message: string,
    readonly status: number
  ) {
    super(message);
  }
}

async function call(path: string, init: RequestInit): Promise<Response> {
  let response: Response;
  try {
    response = await send(base + path, init);
  } catch (error) {
    init.signal?.throwIfAborted();
    throw Object.assign(new ExchangeError('The exchange service is unavailable.', 0), {
      cause: error,
    });
  }
  if (response.ok) return response;
  const error = await response.json().catch(() => ({}));
  throw new ExchangeError(
    String(error.message || 'The exchange service could not complete this request.'),
    response.status
  );
}

/** Where to sign in, or null if no exchange is set up. The desktop app never asks. */
export async function findLogin(signal: AbortSignal): Promise<Login | null> {
  if (studioOnly) return null;
  try {
    const found = await (await call('/login', { signal })).json();
    return found.configured === true ? found : null;
  } catch {
    return null;
  }
}

export async function ask<T>(
  path: string,
  token: string,
  signal: AbortSignal,
  body?: FormData | object
): Promise<T> {
  const form = body instanceof FormData;
  const response = await call(path, {
    method: body ? 'POST' : 'GET',
    headers: {
      Authorization: 'Bearer ' + token,
      ...(body && !form ? { 'Content-Type': 'application/json' } : {}),
    },
    body: form ? body : body && JSON.stringify(body),
    signal,
  });
  return response.json();
}

export async function material(
  proposal: string,
  part: 'product' | 'order',
  token: string,
  signal: AbortSignal
): Promise<ArrayBuffer> {
  const headers = { Authorization: 'Bearer ' + token };
  return (await call(`/proposals/${proposal}/${part}`, { headers, signal })).arrayBuffer();
}

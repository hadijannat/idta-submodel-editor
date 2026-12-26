import { API_BASE_URL } from '../services/apiBase';
import { hash } from './integrity';
import { standalone, managed, studioOnly } from './runtime';
import { authorizedHeaders, lockWorkspace } from './webSession';

const api = (studioOnly ? '' : API_BASE_URL) + '/api/studio';

// The only requests made before opening an authenticated workspace.
// Both endpoints are same-origin. A redirect must never forward the token.
export function sessionResponse(signal: AbortSignal, token?: string) {
  return fetch(token ? '/api/session' : '/api/session/config', {
    signal,
    credentials: 'omit',
    redirect: 'error',
    ...(token ? { headers: { Authorization: 'Bearer ' + token } } : {}),
  });
}

export class RejectedFile extends Error {}

export async function request<T>(path: string, init?: RequestInit, sha256?: string): Promise<T> {
  init?.signal?.throwIfAborted();
  const controller = new AbortController();
  const cancel = () => controller.abort();
  init?.signal?.addEventListener('abort', cancel, { once: true });
  const timer = setTimeout(
    () => controller.abort(new DOMException('Request timed out', 'TimeoutError')),
    90000
  );
  try {
    const response = await fetch(api + path, {
      ...init,
      ...(managed
        ? {
            headers: authorizedHeaders(init?.headers),
            redirect: 'error' as const,
          }
        : {}),
      credentials: standalone ? 'same-origin' : 'omit',
      signal: controller.signal,
    });
    controller.signal.throwIfAborted();
    if (managed && response.status === 401) lockWorkspace();
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      controller.signal.throwIfAborted();
      const message =
        error.message ||
        error.detail ||
        'The editor could not complete this request. Try a smaller file.';
      if (response.status === 422 && path === '/open?purpose=open') throw new RejectedFile(message);
      throw new Error(message);
    }
    if (sha256) {
      const raw = new Uint8Array(await response.arrayBuffer());
      controller.signal.throwIfAborted();
      const actual = await hash(raw);
      controller.signal.throwIfAborted();
      if (actual !== sha256) throw new Error('The downloaded guide has changed.');
      return JSON.parse(new TextDecoder().decode(raw));
    }
    const data = await response.json();
    controller.signal.throwIfAborted();
    return data;
  } catch (error) {
    if (controller.signal.reason?.name === 'TimeoutError')
      throw Object.assign(
        new Error('Request timed out. Try fewer products or check the connection.'),
        { cause: error }
      );
    controller.signal.throwIfAborted();
    if (!(error instanceof TypeError)) throw error;
    throw Object.assign(
      new Error(
        'The editor service is unavailable. Check your connection and try again. Your draft is unchanged.'
      ),
      { cause: error }
    );
  } finally {
    clearTimeout(timer);
    init?.signal?.removeEventListener('abort', cancel);
  }
}

export async function exampleFile(name: string, signal?: AbortSignal) {
  const r = await fetch('/studio-assets/' + name, { signal });
  if (!r.ok) throw new Error('Could not load the example file.');
  return new File([await r.blob()], name);
}

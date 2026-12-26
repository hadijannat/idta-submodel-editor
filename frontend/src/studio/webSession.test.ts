// SPDX-License-Identifier: MPL-2.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Workspace } from './webSession';

const later = Math.floor(Date.now() / 1000) + 600;
const author: Workspace = { workspace: 'a'.repeat(64), roles: ['author'], expires: later };
const session = { token: 'short-lived-test-session', until: (later - 10) * 1000 };

beforeEach(() => {
  vi.resetModules();
  vi.stubEnv('VITE_STUDIO_WEB', '1');
  vi.useFakeTimers();
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe('managed workspaces', () => {
  it('requires an authenticated owner, preserves a draft partition and refuses a different user or role until reload', async () => {
    const web = await import('./webSession');
    const onLock = vi.fn();
    expect(web.can('author')).toBe(false);
    expect(() => web.storageName()).toThrow('Sign in');
    expect(() => web.authorizedHeaders()).toThrow('Sign in');
    expect(web.authorizeWorkspace(author, session, onLock, 'de')).toBe(true);
    expect(web.firstLocale()).toBe('de');
    expect(web.can('inspect')).toBe(false);
    expect(web.can('author')).toBe(true);
    expect(web.storageName()).toBe('idta-supplier-studio-' + author.workspace);
    const headers = web.authorizedHeaders({ 'Content-Type': 'application/json' });
    expect(headers.get('Authorization')).toBe('Bearer ' + session.token);
    expect(headers.get('Content-Type')).toBe('application/json');
    expect(JSON.stringify({ ...sessionStorage, ...localStorage })).not.toContain(session.token);
    web.lockWorkspace();
    expect(onLock).toHaveBeenCalledOnce();
    expect(web.authorizeWorkspace({ ...author, workspace: 'b'.repeat(64) }, session, onLock)).toBe(
      false
    );
    expect(web.authorizeWorkspace({ ...author, roles: ['inspect'] }, session, onLock)).toBe(false);
    expect(() => web.authorizedHeaders()).toThrow('Sign in');
    expect(web.authorizeWorkspace(author, session, onLock)).toBe(true);
    expect(web.firstLocale()).toBe('de');
  });

  it.each([NaN, 0, Date.now() - 1])('rejects invalid client expiration %s', async (until) => {
    const web = await import('./webSession');
    expect(() => web.authorizeWorkspace(author, { ...session, until }, vi.fn())).toThrow('Invalid');
  });

  it('locks on the earlier deadline and on a service refusal', async () => {
    const web = await import('./webSession');
    const { request } = await import('./http');
    const onLock = vi.fn();
    web.authorizeWorkspace(author, session, onLock);
    vi.setSystemTime(session.until);
    expect(() => web.authorizedHeaders()).toThrow('Sign in');
    expect(onLock).toHaveBeenCalledOnce();
    web.authorizeWorkspace(author, { ...session, until: later * 1000 }, onLock);
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response('{"message":"refused"}', { status: 401 }))
    );
    await expect(request('/templates')).rejects.toThrow('refused');
    expect(onLock).toHaveBeenCalledTimes(2);
    expect(fetch).toHaveBeenCalledWith(
      '/api/studio/templates',
      expect.objectContaining({ credentials: 'omit', redirect: 'error' })
    );
    expect(() => web.authorizedHeaders()).toThrow('Sign in');
  });

  it('leaves the classic storage key and local unauthenticated mode unchanged', async () => {
    vi.stubEnv('VITE_STUDIO_WEB', '');
    const web = await import('./webSession');
    expect(web.storageName()).toBe('idta-supplier-studio');
    expect(web.can('issue')).toBe(true);
    expect(web.authorizedHeaders().has('authorization')).toBe(false);
  });
});

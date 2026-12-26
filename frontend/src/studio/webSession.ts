// SPDX-License-Identifier: MPL-2.0
/** The managed build never persists tokens or shares a draft database across subjects. */
import { managed } from './runtime';
import type { Session } from '../shared/signIn';

export type Role = 'author' | 'issue' | 'inspect';
export type Workspace = { workspace: string; roles: Role[]; expires: number };

let owner: Workspace | undefined;
let credential: Session | undefined;
let expire: (() => void) | undefined;
let firstLanguage: 'de' | 'en' = 'en';

export function firstLocale() {
  return firstLanguage;
}

export function authorizeWorkspace(
  identity: Workspace,
  session: Session,
  onLock: () => void,
  locale: 'de' | 'en' = 'en'
) {
  if (
    !session.token ||
    !Number.isFinite(session.until) ||
    session.until <= Date.now() ||
    !/^[0-9a-f]{64}$/.test(identity.workspace) ||
    !Number.isSafeInteger(identity.expires) ||
    identity.expires * 1000 <= Date.now() ||
    !Array.isArray(identity.roles) ||
    !identity.roles.length ||
    !identity.roles.every((r) => ['author', 'issue', 'inspect'].includes(r))
  )
    throw new Error('Invalid Studio session.');
  if (
    owner &&
    (owner.workspace !== identity.workspace || owner.roles.join() !== identity.roles.join())
  )
    return false;
  if (!owner) firstLanguage = locale;
  owner = identity;
  credential = {
    token: session.token,
    until: Math.min(identity.expires * 1000, session.until),
  };
  expire = onLock;
  return true;
}

export function lockWorkspace() {
  credential = undefined;
  expire?.();
}

export function can(role: Role) {
  return !managed || !!owner?.roles.includes(role);
}

export function storageName() {
  if (!managed) return 'idta-supplier-studio';
  if (!owner) throw new Error('Sign in before opening drafts.');
  return 'idta-supplier-studio-' + owner.workspace;
}

export function authorizedHeaders(headers?: HeadersInit) {
  const result = new Headers(headers);
  if (managed) {
    if (!credential || credential.until <= Date.now()) {
      lockWorkspace();
      throw new Error('Sign in again before continuing.');
    }
    result.set('Authorization', 'Bearer ' + credential.token);
  }
  return result;
}

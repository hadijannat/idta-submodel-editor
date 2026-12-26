// SPDX-License-Identifier: MPL-2.0
/** Run inside the lab's disposable client. The private network has only test fixtures. */
import assert from 'node:assert/strict';
import { once } from 'node:events';
import { copyFile, mkdtemp, rm } from 'node:fs/promises';
import { connect, createServer } from 'node:net';
import { firefox, webkit } from '@playwright/test';

async function forward(port, host, target) {
  // Pass encrypted bytes unchanged. The browser checks the certificate and
  // hostname for both origins, including every redirect and token exchange.
  assert.ok(Number.isInteger(port) && port > 1024 && port <= 65535);
  const listener = createServer((client) => {
    const remote = connect({ host, port: target });
    for (const [a, b] of [
      [client, remote],
      [remote, client],
    ]) {
      a.on('error', () => b.destroy());
      a.on('close', () => b.destroy());
      a.pipe(b);
    }
  });
  listener.listen(port, '127.0.0.1');
  await once(listener, 'listening');
  listener.unref();
}

export async function launch({ engine, origin, issuer }) {
  assert.ok(engine === 'firefox' || engine === 'webkit');
  const login = Number(new URL(issuer).port);
  await forward(Number(new URL(origin).port), 'web-fixture', 8443);
  await forward(login, 'identity-fixture', login);
  if (engine === 'webkit') return webkit.launch({ headless: true });

  // NSS trust belongs to a Firefox profile. Always give each test user a
  // separate empty directory, including when restoring another user's file.
  const profiles = [];
  const active = new Set();
  let version;
  return {
    async newContext(options) {
      const dir = await mkdtemp('/tmp/qa-firefox-');
      profiles.push(dir);
      await copyFile('/trust/cert9.db', dir + '/cert9.db');
      const context = await firefox.launchPersistentContext(dir, { ...options, headless: true });
      active.add(context);
      context.on('close', () => active.delete(context));
      version = context.browser().version();
      return context;
    },
    version: () => version,
    async close() {
      await Promise.all([...active].map((context) => context.close()));
      await Promise.all(profiles.map((dir) => rm(dir, { recursive: true, force: true })));
    },
  };
}

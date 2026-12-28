// SPDX-License-Identifier: MPL-2.0
/** Concurrent authenticated P-402 reviews only on the disposable local lab. */
import assert from 'node:assert/strict';
import { setTimeout as pause } from 'node:timers/promises';
import { browser, cfg, enterAs, labPage, press } from './studio-web-lab.mjs';

const clients = [];
const faults = [];
const emit = (value) => process.stdout.write(JSON.stringify(value) + '\n');
const workers = cfg.workers;
const cycle = 30_000;
let stage = 'setup';
let currentWave = 0;

async function session(index, renew) {
  const name = 'trial-' + String(index).padStart(2, '0');
  const page = renew ? clients[index].page : await labPage((e) => faults.push(e));
  if (renew) {
    const lock = page.getByRole('button', { name: 'Lock workspace', exact: true });
    if (await lock.isVisible()) await press(lock);
    await page.getByRole('heading', { name: 'Workspace locked' }).waitFor();
  }
  const { reply, credentials } = await enterAs(page, name, renew ? 'resume' : 'start');
  assert.equal(reply.status(), 200);
  const identity = await reply.json();
  assert.deepEqual(identity.roles, ['author']);
  if (renew) assert.equal(identity.workspace, clients[index].owner);
  await page.getByRole('heading', { name: 'Products', exact: true }).waitFor();
  clients[index] = { page, credentials, owner: identity.workspace, until: identity.expires * 1000 };
}

async function signIn(renew) {
  stage = renew ? 'renew' : 'login';
  // Bound simultaneous login popups. All reviews below start as one wave.
  const started = performance.now();
  for (let offset = 0; offset < workers; offset += 5)
    await Promise.all(Array.from({ length: 5 }, (_, i) => session(i + offset, renew)));
  assert.equal(new Set(clients.map((c) => c.owner)).size, workers);
  emit({
    type: 'sessions',
    renew,
    users: workers,
    elapsedMs: Math.round(performance.now() - started),
  });
}

async function review({ page, credentials }, sample) {
  return page.evaluate(
    async ({ credentials, sample }) => {
      const start = performance.now();
      const at = performance.timeOrigin + start;
      const millis = () => Math.round((performance.now() - start) * 10) / 10;
      let status = 0;
      let request;
      let ms;
      let verified = false;
      try {
        const result = await fetch('/api/studio/review', {
          method: 'POST',
          credentials: 'omit',
          redirect: 'error',
          cache: 'no-store',
          headers: { Authorization: credentials, 'Content-Type': 'application/json' },
          body: sample.payload,
          signal: AbortSignal.timeout(20_000),
        });
        const bytes = await result.arrayBuffer();
        ms = millis();
        status = result.status;
        request = result.headers.get('x-request-id');
        if (status === 200) {
          const report = JSON.parse(new TextDecoder().decode(bytes));
          const data = Uint8Array.from(atob(report.data), (c) => c.charCodeAt(0));
          const hash = Array.from(
            new Uint8Array(await crypto.subtle.digest('SHA-256', data)),
            (b) => b.toString(16).padStart(2, '0')
          ).join('');
          verified =
            report.ready === true &&
            report.roundtrip === true &&
            report.reader?.status === 'passed' &&
            report.sha256 === sample.sha256 &&
            report.size === sample.size &&
            data.length === sample.size &&
            hash === sample.sha256;
        }
      } catch {
        // An unreadable HTTP 200 counts as a failed integrity check.
      }
      return { case: sample.id, at: Math.round(at), ms: ms ?? millis(), status, verified, request };
    },
    { credentials, sample }
  );
}

try {
  const plans = new Map([
    ['preflight', [25, 3]],
    ['eight-hours', [25, 961]],
    ['burst', [50, 11]],
    ['twenty-four-hours', [25, 2881]],
  ]);
  assert.deepEqual(plans.get(cfg.plan), [workers, cfg.waves]);
  assert.equal(cfg.cases.length, 4);
  const last = cfg.waves - 1;
  await signIn(false);
  const epoch = Date.now();
  const start = performance.now();
  emit({ type: 'start', utc: new Date(epoch).toISOString(), browser: browser.version() });
  for (let wave = 0; wave <= last; wave++) {
    currentWave = wave;
    const due = start + wave * cycle;
    if (
      wave &&
      ((last <= 10 && wave === last / 2) ||
        Math.min(...clients.map((c) => c.until)) < Date.now() + 120_000)
    )
      await signIn(true);
    stage = 'schedule';
    await pause(Math.max(0, due - performance.now()));
    const elapsedMs = Math.round(performance.now() - start);
    stage = 'review';
    const rows = await Promise.all(
      clients.map((client, i) => review(client, cfg.cases[(i + wave) % 4]))
    );
    const sent = rows.map((r) => r.at);
    const overlapMs = Math.round(Math.min(...rows.map((r) => r.at + r.ms)) - Math.max(...sent));
    emit({
      type: 'wave',
      wave,
      elapsedMs,
      driftMs: elapsedMs - wave * cycle,
      spreadMs: Math.max(...sent) - Math.min(...sent),
      overlapMs,
      rows,
    });
    stage = 'validate';
    assert.deepEqual(faults, []);
    if (rows.some((r) => r.status === 200 && !r.verified)) throw new Error('Review bytes differ.');
    if (rows.some((r) => [401, 403].includes(r.status))) throw new Error('Access refused.');
    if (rows.every((r) => !r.verified)) throw new Error('No successful review in a full wave.');
  }
  emit({
    type: 'finish',
    elapsedMs: Math.round(performance.now() - start),
    utc: new Date().toISOString(),
  });
} catch (error) {
  // Avoid Playwright diagnostics containing callback URLs, credentials or form contents.
  const reason = error?.name === 'TimeoutError' ? 'timeout' : 'failed';
  emit({ type: 'interrupted', stage, wave: currentWave, reason });
  process.exitCode = 1;
} finally {
  await browser.close();
}

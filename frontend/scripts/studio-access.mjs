// SPDX-License-Identifier: MPL-2.0
/** Submit identical valid operations from separate, short-lived browser profiles. */
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { expect } from '@playwright/test';
import { browser, cfg, enterAs, labPage } from './studio-web-lab.mjs';

const witness = [];
const errors = [];
const checks = {};
const sha = (data) => createHash('sha256').update(data).digest('hex');
const workspace = ['author', 'inspect', 'issue'];
const roles = (account) => (account === 'full' ? workspace : [account]);

// Run fetch in the page so TLS, CSP and the signed-in origin are exercised.
// Never return a token, input file or successful result in the final report.
async function submit({ action, json, files, token }) {
  const headers = token ? { Authorization: token } : {};
  let body;
  if (json) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(json);
  } else if (files) {
    body = new FormData();
    for (const [field, [name, data]] of Object.entries(files)) {
      const bytes = Uint8Array.from(atob(data), (c) => c.charCodeAt(0));
      body.append(field, new File([bytes], name, { type: 'application/octet-stream' }));
    }
  }
  const response = await fetch(action.path, {
    method: action.method,
    credentials: 'omit',
    redirect: 'error',
    body,
    headers,
  });
  const result = {
    request: response.headers.get('x-request-id'),
    cache: response.headers.get('cache-control'),
    status: response.status,
    mime: response.headers.get('content-type'),
  };
  if (response.ok && action.id === 'metrics') {
    result.counters = (await response.text()).includes('studio_operations_total');
  } else {
    result.value = await response.json();
  }
  return result;
}

function checkSuccess(account, id, result) {
  const { expected: pins, bodies } = cfg;
  const v = result.value;
  if (id !== 'metrics') assert.match(result.mime, /^application\/json/);
  switch (id) {
    case 'session':
      assert.deepEqual(v.roles, roles(account));
      assert.match(v.workspace, /^[0-9a-f]{64}$/);
      break;
    case 'metrics':
      assert.equal(result.counters, true);
      break;
    case 'templates':
      for (const pin of ['02003', '02006', '02004@2.0.4']) assert.ok(v[pin]);
      break;
    case 'guide':
      assert.ok(v.root && v.conceptDescriptions.length);
      break;
    case 'schema':
      assert.ok(v.properties.schemaVersion && v.properties.guides);
      assert.equal(v.additionalProperties, false);
      break;
    case 'fields':
      assert.equal(v.guide, '02003');
      assert.equal(v.version, '2.0.4');
      assert.equal(v.releaseHash, bodies.issue.guides[0].releaseHash);
      assert.ok(v.fields.length);
      break;
    case 'catalogue':
      assert.match(v.commit, /^[a-f0-9]{40}$/);
      assert.ok(v.entries.length);
      break;
    case 'validate':
    case 'issue':
    case 'request':
      assert.deepEqual(v, bodies.issue);
      break;
    case 'inspect':
    case 'measure': {
      const original = id === 'measure' ? v.inspection : v;
      assert.equal(v.passed, true);
      assert.equal(original.passed, true);
      assert.equal(original.sha256, pins.product);
      assert.equal(original.original.sha256, pins.order);
      assert.equal(original.requestMatch, 'matched');
      if (id === 'measure') {
        assert.equal(v.quantity.passed, true);
        assert.equal(v.quantity.agreementSha256, pins.terms);
      }
      break;
    }
    case 'partType':
      assert.equal(v.sha256, pins.pump);
      assert.equal(v.standard, 'CX-0126 3.0.1');
      assert.equal(v.payload.partTypeInformation.manufacturerPartId, 'P-402');
      assert.equal(v.payload.globalAssetId, 'urn:uuid:5f2c1a34-9b0e-4d57-8a61-0c3d7e9f4b20');
      break;
    case 'open':
    case 'delivery':
      assert.equal(
        v.environment.assetAdministrationShells[0].id,
        bodies.product.environment.assetAdministrationShells[0].id
      );
      assert.equal(v.files.length, pins.files);
      if (id === 'delivery') assert.deepEqual(v.delivery.buyer, bodies.issue);
      break;
    case 'draft':
      assert.equal(v.label, bodies.product.label);
      assert.deepEqual(v.buyer, bodies.issue);
      assert.equal(v.files.length, pins.files);
      break;
    case 'attachment':
      assert.equal(v.sha256, pins.file);
      assert.equal(sha(Buffer.from(v.data, 'base64')), pins.file);
      break;
    case 'source':
      assert.equal(v.sha256, pins.csv);
      assert.equal(v.rows.length, 1);
      assert.ok(JSON.stringify(v.rows).includes('"0060"'));
      break;
    case 'plant':
      assert.equal(v.elements.length, 1);
      assert.equal(v.version, '2');
      break;
    case 'product':
      assert.equal(v.ready, true);
      assert.deepEqual(v.buyer, bodies.issue);
      assert.equal(v.buyerSha256, bodies.send.expectedBuyerSha256);
      assert.equal(v.reader.status, 'passed');
      assert.equal(v.sha256, pins.product);
      assert.equal(sha(Buffer.from(v.data, 'base64')), pins.product);
      break;
    case 'send':
      assert.equal(v.fileSha256, pins.product);
      assert.equal(sha(Buffer.from(v.data, 'base64')), v.sha256);
      break;
    case 'batch':
      assert.equal(v.count, 1);
      assert.equal(v.products[0].report.sha256, pins.product);
      assert.equal(sha(Buffer.from(v.data, 'base64')), v.sha256);
      break;
    default:
      assert.fail('Unverified operation');
  }
}

try {
  assert.equal(cfg.accounts.length, 7);
  for (const account of cfg.accounts) {
    const stage = (step) => process.stderr.write('Access ' + account + ' ' + step + '\n');
    stage('openPage');
    const observed = [];
    const page = await labPage((name) => errors.push(name), false, observed);
    // Even the anonymous page loads session configuration. Closing it while
    // that response is in flight leaves a server event without a browser ID.
    stage('signInButton');
    try {
      await expect(page.getByRole('button', { name: 'Sign in', exact: true })).toBeEnabled({
        timeout: 15_000,
      });
    } catch (error) {
      const replies = observed.filter(({ route }) => route === '/api/session/config');
      const status = replies.length > 1 ? 'multiple' : (replies[0]?.status ?? 'missing');
      process.stderr.write('Session config ' + status + '\n');
      throw error;
    }
    const startup = [['/api/session/config', 200]];
    let token;
    if (account !== 'anonymous') {
      const opensWorkspace = roles(account).some((r) => workspace.includes(r));
      // The matrix includes its own catalogue request. Finish the editor's
      // automatic one first so the two cannot be mistaken for each other.
      stage('login');
      const [catalogue, { reply, credentials }] = await Promise.all([
        opensWorkspace
          ? page.waitForResponse((response) =>
              response.url().startsWith(cfg.origin + '/api/studio/templates?guides=')
            )
          : null,
        enterAs(page, account),
      ]);
      stage('sessionStatus');
      assert.equal(reply.status(), opensWorkspace ? 200 : 403);
      startup.push(['/api/session', reply.status()]);
      if (catalogue) {
        stage('catalogueReady');
        assert.equal(await catalogue.finished(), null);
        startup.push(['/api/studio/templates', 200]);
      }
      token = credentials;
    }
    stage('startupTrace');
    assert.deepEqual(observed.map(({ route, status }) => [route, status]), startup);
    const statuses = {};
    for (const action of cfg.actions) {
      const { id } = action;
      process.stderr.write('Check ' + account + ' ' + id + '\n');
      const result = await page.evaluate(submit, {
        action,
        token,
        json: cfg.bodies[id],
        files: cfg.files[id],
      });
      const ok = roles(account).some((r) => action.roles.includes(r));
      const { request, status } = result;
      assert.match(request, /^[a-f0-9]{32}$/);
      assert.equal(result.cache, 'no-store');
      assert.equal(status, account === 'anonymous' ? 401 : ok ? 200 : 403);
      if (ok) checkSuccess(account, id, result);
      else {
        assert.deepEqual(Object.keys(result.value), ['message']);
        assert.ok(result.value.message.length);
      }
      assert.equal(statuses[id], undefined);
      statuses[id] = { request, status };
    }
    checks[account] = statuses;
    stage('closePage');
    await page.context().close();
    stage('requestTrace');
    for (const { request } of Object.values(statuses)) {
      assert.ok(observed.some((entry) => entry.request === request));
    }
    witness.push(...observed);
  }
  assert.deepEqual(errors, []);
  process.stdout.write(JSON.stringify({ browser: browser.version(), witness, checks }) + '\n');
} finally {
  await browser.close();
}

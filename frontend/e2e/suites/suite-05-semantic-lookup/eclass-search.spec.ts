// SPDX-License-Identifier: MPL-2.0
import { test, expect, type APIRequestContext } from '@playwright/test';

type Provider = { id: string; status: string; demo: boolean };
type Entry = {
  canonicalId: string;
  kind: string;
  preferredName: string;
  definition?: string | null;
  unitHint?: string | null;
  provider: string;
};
type SearchBody = { query: string; total: number; results: Entry[] };
type Params = Record<string, string | number>;

const API = process.env.VITE_API_URL || 'http://localhost:8000';
const on = process.env.SEMANTIC_DEMO_ENABLED === 'true';
const IRDI = '0173-1#02-AAO677#002';
const IRDI_RE = /^\d{4}-\d#\d{2}-[A-Z]{3}\d{3}#\d{3}$/;
const EN_NAMES: string[] = ['Torque', 'Rated voltage', 'Pump'];

async function search(
  request: APIRequestContext,
  provider: 'demo' | 'eclass_offline',
  params: Params
): Promise<SearchBody> {
  const res = await request.get(`${API}/api/semantic/search`, { params: { ...params, provider } });
  if (provider === 'demo' && !on) {
    expect([200, 404]).toContain(res.status());
    const body: SearchBody =
      res.status() === 404 ? { query: String(params.q), total: 0, results: [] } : await res.json();
    expect(body.total).toBe(0);
    expect(body.results).toEqual([]);
    return body;
  }
  if (provider === 'eclass_offline') {
    expect([200, 404]).toContain(res.status());
    return res.status() === 404
      ? { query: String(params.q), total: 0, results: [] }
      : await res.json();
  }
  expect(res.status()).toBe(200);
  const body: SearchBody = await res.json();
  for (const r of body.results) {
    expect(r.canonicalId).toMatch(/^urn:demo:/);
    expect(r.canonicalId).not.toMatch(IRDI_RE);
  }
  return body;
}

test.describe('Semantic offline dictionaries (explicit providers only)', () => {
  test('provider list reflects demo toggle', async ({ request }) => {
    const res = await request.get(`${API}/api/semantic/providers`);
    expect(res.status()).toBe(200);
    const list: Provider[] = await res.json();
    const demo: Provider[] = list.filter((p) => p.id === 'demo');
    if (on) {
      expect(demo).toHaveLength(1);
      expect(demo[0].demo).toBe(true);
    } else {
      expect(demo).toHaveLength(0);
    }
  });

  test('demo search returns fictional metadata', async ({ request }) => {
    const body = await search(request, 'demo', { q: 'nominal voltage', limit: 5 });
    expect(body.query).toBe('nominal voltage');
    const hit: Entry | undefined = body.results.find(
      (r) => r.canonicalId === 'urn:demo:rated-voltage'
    );
    if (on) {
      expect(hit).toMatchObject({
        kind: 'property',
        preferredName: 'Rated voltage',
        unitHint: 'V',
        provider: 'demo',
      });
      expect(String(hit?.definition)).toContain('Fictional');
    } else {
      expect(hit).toBeUndefined();
    }
  });

  test('demo class filter and synonym punctuation', async ({ request }) => {
    const cls = await search(request, 'demo', { q: 'pump', kind: 'class' });
    const ids: string[] = cls.results.map((r) => r.canonicalId);
    expect(ids).toEqual(on ? ['urn:demo:pump'] : []);
    const punct = await search(request, 'demo', { q: 'turning moment' });
    const first: string[] = punct.results.slice(0, 1).map((r) => r.canonicalId);
    expect(first).toEqual(on ? ['urn:demo:torque'] : []);
  });

  test('demo language: lang=de falls back to English names', async ({ request }) => {
    const body = await search(request, 'demo', { q: 'torque', lang: 'de' });
    const names: string[] = body.results.map((r) => r.preferredName);
    expect(names.length > 0).toBe(on);
    for (const n of names) expect(EN_NAMES).toContain(n);
  });

  test('demo paging honours limit/offset/total', async ({ request }) => {
    const p1 = await search(request, 'demo', { q: 'demo', limit: 1, offset: 0 });
    const p2 = await search(request, 'demo', { q: 'demo', limit: 1, offset: 1 });
    expect(p1.results).toHaveLength(on ? 1 : 0);
    expect(p2.results).toHaveLength(on ? 1 : 0);
    expect(p1.total > 1).toBe(on);
    const a: string[] = p1.results.map((r) => r.canonicalId);
    const b: string[] = p2.results.map((r) => r.canonicalId);
    expect(a.filter((x) => b.includes(x))).toEqual([]);
    const none = await search(request, 'demo', { q: 'xyznonexistentterm123' });
    expect(none.total).toBe(0);
  });

  test('real IRDI: never in demo, never Torque on eclass_offline', async ({ request }) => {
    const demoRes = await request.get(`${API}/api/semantic/resolve`, {
      params: { id: IRDI, provider: 'demo' },
    });
    expect(demoRes.status()).toBe(404);
    const offRes = await request.get(`${API}/api/semantic/resolve`, {
      params: { id: IRDI, provider: 'eclass_offline' },
    });
    expect([200, 404]).toContain(offRes.status());
    const offName: string =
      offRes.status() === 200
        ? ((await offRes.json()) as { entry: Entry }).entry.preferredName
        : '';
    expect(offName).not.toBe('Torque');
    const off = await search(request, 'eclass_offline', { q: 'torque', limit: 50 });
    const torqueAtIrdi: Entry[] = off.results.filter(
      (r) => r.canonicalId === IRDI && r.preferredName === 'Torque'
    );
    expect(torqueAtIrdi).toEqual([]);
    expect(off.results.filter((r) => r.canonicalId.startsWith('urn:demo:'))).toEqual([]);
  });
});

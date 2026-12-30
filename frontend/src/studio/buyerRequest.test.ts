// @vitest-environment node
import { afterEach, describe, expect, it, vi } from 'vitest';
import { profile, reviewed, payloadDigest } from '../../tests/buyerFixtures';
import { draft, quickStarts } from '../../tests/studioFixtures';
import { quickIssues, indexIdentities } from './productChecks';
import { buyerArchive, check, checkBatch } from './api';
import {
  buyerFeedback,
  assertEvaluation,
  assertSupported,
  plateLanguages,
  sameRequest,
} from './buyerRequest';
import { mergePreferences, defaults, PreferenceConflict } from './storage';
import clientRelease from './clientRelease.json';
import { examples } from './model';
import type { Report } from './types';

afterEach(() => vi.unstubAllGlobals());

describe('buyer version identity', () => {
  it('compares v1 lists as sets and preserves every v2 rule, pin and note', () => {
    const base = profile();
    expect(
      sameRequest(examples[0], { ...examples[0], require: [...examples[0].require].reverse() })
    ).toBe(true);
    expect(sameRequest(examples[0], base)).toBe(false);
    expect(sameRequest(base, structuredClone(base))).toBe(true);
    expect(plateLanguages(base, 'TypeNameOfProduct')).toEqual(['en', 'de-DE']);
    expect(plateLanguages(base, 'CityName')).toEqual([]);
    const changed = profile();
    changed.guides[0].rules[0].note += '!';
    expect(sameRequest(base, changed)).toBe(false);
    expect(() =>
      mergePreferences({ ...defaults, buyers: [base] }, defaults, {
        ...defaults,
        buyers: [changed],
      })
    ).toThrow(PreferenceConflict);
    changed.version = '1.1';
    expect(
      mergePreferences({ ...defaults, buyers: [base] }, defaults, {
        ...defaults,
        buyers: [changed],
      }).buyers
    ).toEqual([base, changed]);
    changed.guides[0].releaseHash = '0'.repeat(64);
    expect(() => assertSupported(changed)).toThrow('matching version');
    expect(() => assertSupported(base)).not.toThrow();
    expect(() => assertSupported({ ...base, schemaVersion: 1 })).toThrow('matching version');
    const stale = profile();
    stale.guides[0].version = '3.0';
    expect(() => assertSupported(stale)).toThrow('matching version');
  });
  it('rejects unknown instructions even with an installed release', () => {
    const p = profile();
    for (const operator of ['constructor', '__proto__', 'evaluate']) {
      Object.assign(p.guides[0].rules[0], { operator });
      expect(() => assertSupported(p)).toThrow('matching version');
    }
  });
});

describe('request and report agreement', () => {
  it('points to each missing guide once when package terms overlap field rules', () => {
    const item = draft('unit');
    const order = profile();
    order.require = [...order.require, 'technical'];
    for (const guide of ['02034', '02003', '02066'] as const) {
      order.guides.push({
        guide,
        version: clientRelease.quickStarts[guide].version,
        releaseHash: clientRelease.buyerReleases[guide],
        rules: [],
      });
    }
    item.buyer = order;
    const issues = quickIssues(item, indexIdentities([item]), quickStarts);
    expect(issues.filter((issue) => issue.group === 'buyer').map((issue) => issue.key)).toEqual([
      '02006',
      '02003',
      '02034',
      '02066',
    ]);
  });
  it('explains a missing review in German and preserves unfamiliar service messages', () => {
    const de = (_: string, message: string) => message;
    const message = () => {
      try {
        assertEvaluation(profile(), { ...reviewed(), requirements: undefined });
      } catch (problem) {
        return buyerFeedback(problem, de);
      }
    };
    expect(message()).toContain('nicht vollständig geprüft');
    expect(buyerFeedback(new Error('Gateway unavailable'), de)).toBe('Gateway unavailable');
  });

  it('admits explicitly untested models and advisory misses, never a partial success', () => {
    const p = profile(),
      r = reviewed();
    expect(() => assertEvaluation(p, r)).not.toThrow();
    expect(() =>
      assertEvaluation(p, { ...r, ready: false, templates: undefined, requirements: undefined })
    ).not.toThrow();
    expect(() => assertEvaluation(p, { ...r, requirements: undefined })).toThrow('complete');
    expect(() => assertEvaluation(p, { ...r, buyer: null })).toThrow('different');
    const group = r.requirements![0];
    const row = group.rules[0];
    row.passed = false;
    row.satisfied = 0;
    row.missing = 1;
    expect(() => assertEvaluation(p, r)).toThrow('complete');
    p.guides[0].rules[0].severity = 'recommended';
    r.buyer = p;
    expect(() => assertEvaluation(p, r)).not.toThrow();
    group.matches = 0;
    expect(() => assertEvaluation(p, r)).toThrow('complete');
  });
  it.each([
    { field: 'other' },
    { checked: -1 },
    { missing: 3 },
    { satisfied: 0 },
    { checked: 2 },
    { checked: 0.1 },
    { passed: 'yes' },
  ])('rejects an inconsistent field verdict %o', (change) => {
    const r = reviewed();
    Object.assign(r.requirements![0].rules[0], change);
    expect(() => assertEvaluation(profile(), r)).toThrow('complete');
  });
  it.each([
    { ready: 'true' },
    { ready: undefined },
    { issues: null },
    { issues: [{ severity: 'error' }] },
    { roundtrip: false },
    { reader: { status: 'unreadable' } },
    { reader: undefined },
  ])('refuses inconsistent service decisions %o', (change) => {
    const buyer = profile();
    buyer.require = [...buyer.require, 'reader'];
    const report = reviewed();
    report.buyer = buyer;
    Object.assign(report, change);
    expect(() => assertEvaluation(buyer, report)).toThrow('inconsistent');
  });

  it('sends the explicit-order writer profile on both the review and archive requests', async () => {
    const writerProfile: NonNullable<Report['writerProfile']> = 'basyx-java-explicit-order';
    const item = { ...draft('1'), buyer: profile() },
      report: Report = { ...reviewed(), writerProfile, explicitOrderDefaults: 2 };
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(Response.json(report))
      .mockResolvedValueOnce(
        Response.json({ sha256: payloadDigest, fileSha256: report.sha256, data: 'e30=' })
      );
    vi.stubGlobal('fetch', fetch);
    const result = await check(item, [item], undefined, writerProfile);
    await buyerArchive(item, [item], result.sha256!, undefined, result.buyerSha256, writerProfile);
    for (const [, init] of fetch.mock.calls)
      expect(JSON.parse(init.body)).toMatchObject({ writerProfile });
  });
  it('binds an explicit instance review and archive to the same buyer format and writer', async () => {
    const writerProfile = 'aasx-json-explicit-instance' as const;
    const item = {
      ...draft('1'),
      buyer: profile(),
      environment: {
        submodels: [
          { id: 'urn:example:one', modelType: 'Submodel' as const },
          { id: 'urn:example:two', modelType: 'Submodel' as const, kind: 'Instance' },
        ],
      },
    };
    const report: Report = { ...reviewed(), writerProfile, explicitInstanceDefaults: 1 };
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(Response.json(report))
      .mockResolvedValueOnce(
        Response.json({ sha256: payloadDigest, fileSha256: report.sha256, data: 'e30=' })
      );
    vi.stubGlobal('fetch', fetch);
    const result = await check(item, [item], undefined, writerProfile);
    await buyerArchive(item, [item], result.sha256!, undefined, result.buyerSha256, writerProfile);
    for (const [, init] of fetch.mock.calls) {
      expect(JSON.parse(init.body)).toMatchObject({ writerProfile, environment: item.environment });
    }
  });

  it('blocks stale, partial or contradictory instance counts, including unsolicited defaults', async () => {
    const writerProfile = 'aasx-json-explicit-instance' as const;
    const item = {
      ...draft('1'),
      buyer: profile(),
      environment: { submodels: [{ id: 'urn:example:one', modelType: 'Submodel' as const }] },
    };
    const fetch = vi.fn();
    vi.stubGlobal('fetch', fetch);
    const changed = { ...reviewed(), writerProfile, explicitInstanceDefaults: 1 };
    for (const diff of [
      { writerProfile: undefined },
      { writerProfile: 'basyx-java-explicit-order', explicitOrderDefaults: 0 },
      { explicitOrderDefaults: 0 },
      { explicitInstanceDefaults: undefined },
      { explicitInstanceDefaults: null },
      { explicitInstanceDefaults: false },
      { explicitInstanceDefaults: '1' },
      { explicitInstanceDefaults: 0 },
      { explicitInstanceDefaults: 2 },
      { format: 'aasx-xml' },
      { target: '3.0' },
    ]) {
      fetch.mockResolvedValueOnce(Response.json({ ...changed, ...diff }));
      await expect(check(item, [item], undefined, writerProfile)).rejects.toThrow(
        'Writer profile mismatch'
      );
    }
    fetch.mockResolvedValueOnce(Response.json({ ...reviewed(), explicitInstanceDefaults: 0 }));
    await expect(check(item, [item])).rejects.toThrow('Writer profile mismatch');
    const order = 'basyx-java-explicit-order' as const;
    fetch.mockResolvedValueOnce(
      Response.json({ ...changed, writerProfile: order, explicitOrderDefaults: 0 })
    );
    await expect(check(item, [item], undefined, order)).rejects.toThrow('Writer profile mismatch');
  });

  it('rejects a ready review without the profile echo or a valid explicitOrderDefaults count', async () => {
    const writerProfile: NonNullable<Report['writerProfile']> = 'basyx-java-explicit-order';
    const item = { ...draft('1'), buyer: profile() },
      report = reviewed();
    expect(report.ready).toBe(true);
    const fetch = vi.fn();
    vi.stubGlobal('fetch', fetch);
    for (const change of [
      { explicitOrderDefaults: 0 },
      { writerProfile },
      { writerProfile, explicitOrderDefaults: -1 },
      { writerProfile, explicitOrderDefaults: 1.5 },
      { writerProfile, explicitOrderDefaults: '2' },
      { writerProfile, explicitOrderDefaults: null },
    ]) {
      fetch.mockResolvedValueOnce(Response.json({ ...report, ...change }));
      await expect(check(item, [item], undefined, writerProfile)).rejects.toThrow(
        'Writer profile mismatch'
      );
    }
  });

  it('binds the checked buyer digest to a ZIP and refuses a substituted response', async () => {
    const item = { ...draft('1'), buyer: profile() },
      report = reviewed();
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(Response.json(report))
      .mockResolvedValueOnce(
        Response.json({ sha256: payloadDigest, fileSha256: report.sha256, data: 'e30=' })
      );
    vi.stubGlobal('fetch', fetch);
    const result = await check(item, [item]);
    await expect(buyerArchive(item, [item], result.sha256!)).rejects.toThrow('Review this buyer');
    await buyerArchive(item, [item], result.sha256!, undefined, result.buyerSha256);
    expect(JSON.parse(fetch.mock.calls[1][1].body)).toMatchObject({
      expectedSha256: report.sha256,
      expectedBuyerSha256: report.buyerSha256,
    });
    fetch.mockResolvedValueOnce(Response.json({ ...report, buyerSha256: '0'.repeat(64) }));
    await expect(check(item, [item])).rejects.toThrow('digest');
    fetch.mockResolvedValueOnce(
      Response.json({ ...report, buyer: { ...item.buyer, version: '3' } })
    );
    await expect(check(item, [item])).rejects.toThrow('different');
  });
  it('checks the request on every row even when all row numbers and digests are valid', async () => {
    const other = { ...profile(), name: 'Second buyer' };
    const products = [
      { ...draft('1'), buyer: profile() },
      { ...draft('2'), buyer: other },
    ];
    const second = {
      ...reviewed(),
      buyer: other,
      buyerSha256: '0133855ff8bc055f6ac40b6f86d75010a3d9771855f29979d4cc4c32999cba9a',
    };
    const reply = (reports: Report[]) =>
      Response.json({
        products: reports.map((report, i) => ({
          index: i + 1,
          label: products[i].label,
          file: String(i) + '.aasx',
          report,
        })),
        count: 2,
        data: 'e30=',
        sha256: payloadDigest,
      });
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(reply([reviewed(), second]))
        .mockResolvedValueOnce(reply([reviewed(), reviewed()]))
        .mockResolvedValueOnce(reply([second, reviewed()]))
    );
    expect((await checkBatch(products, products)).count).toBe(2);
    await expect(checkBatch(products, products)).rejects.toThrow('different');
    await expect(checkBatch(products, products)).rejects.toThrow('different');
  });

  it('checks individual batch assignments before releasing an archive', async () => {
    const item = { ...draft('1'), buyer: profile() },
      report = reviewed();
    const response = (index: number, r: Report) =>
      Response.json({
        products: [{ index, label: item.label, report: r, file: 'one.aasx' }],
        count: 1,
        data: 'e30=',
        sha256: payloadDigest,
      });
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(response(1, report))
        .mockResolvedValueOnce(response(1, { ...report, requirements: [] }))
        .mockResolvedValueOnce(response(2, report))
        .mockResolvedValueOnce(response(1, { ...report, ready: false }))
    );
    expect((await checkBatch([item], [item])).count).toBe(1);
    await expect(checkBatch([item], [item])).rejects.toThrow('complete');
    await expect(checkBatch([item], [item])).rejects.toThrow('selected rows');
    await expect(checkBatch([item], [item])).rejects.toThrow('selected rows');
  });
});

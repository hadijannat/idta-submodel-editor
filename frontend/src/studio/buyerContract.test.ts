// @vitest-environment node
import { afterEach, describe, expect, it, vi } from 'vitest';
import { profile } from '../../tests/buyerFixtures';
import { catalogue, product } from '../../tests/inspectionFixtures';
import cases from '../../tests/contracts/buyer.json';
import { inspectDelivery, upload, validateBuyer } from './api';
import { assertSupported, operators } from './buyerRequest';
import { byteLength, designProblem, packageProblem, ruleProblem } from './designer';
import clientRelease from './clientRelease.json';
import type { Code, GuideTerms, Operator } from './types';

const english = (text: string) => text;
const { counts } = cases;
afterEach(() => vi.unstubAllGlobals());

describe('buyer contract boundaries', () => {
  it.each(cases.languageTags)(
    'checks the v2 language tag "$tag" on packages and fields',
    ({ tag, valid }) => {
      const buyer = profile();
      expect(!packageProblem({ ...buyer, languages: [tag] }, english)).toBe(valid);
      const rule = buyer.guides[0].rules[0];
      expect(!ruleProblem({ ...rule, values: [tag] }, english)).toBe(valid);
    }
  );

  for (const target of ['3.0', '3.1'] as const) {
    for (const format of ['aasx-json', 'aasx-xml', 'json', 'xml'] as const) {
      it.each([true, false])(
        'checks issuance for ' + target + ' ' + format + ' with reader=%s',
        (reader) => {
          const message = packageProblem(
            { ...profile(), target, format, require: reader ? ['reader'] : [] },
            english
          );
          const supported = format === 'aasx-json' || (target === '3.1' && format === 'aasx-xml');
          expect(!message).toBe(!reader || supported);
        }
      );
    }
  }

  it('retains the file versions and package language limits', () => {
    expect(clientRelease.buyer.legacyVersion).toBe(1);
    expect(clientRelease.buyer.schemaVersion).toBe(2);
    const [max, excess] = counts.languages;
    const tags = Array.from({ length: excess }, (_, i) => 'a' + String.fromCharCode(97 + i));
    expect(packageProblem({ ...profile(), languages: tags.slice(0, max) }, english)).toBe('');
    expect(packageProblem({ ...profile(), languages: tags }, english)).toContain(String(max));
  });

  it('covers every operator exposed by this release', () => {
    expect(cases.operators.map((row) => row.operator).sort()).toEqual(
      Object.keys(operators).sort()
    );
  });

  it.each(cases.operators)('checks $operator operand counts', ({ operator, min, max }) => {
    const rule = profile().guides[0].rules[0];
    for (const length of new Set([min, max, max + 1, Math.max(min - 1, 0)])) {
      const values = Array.from({ length }, (_, i) =>
        operator === 'languages' ? 'a' + String.fromCharCode(97 + i) : String(i)
      );
      const issue = ruleProblem({ ...rule, operator: operator as Operator, values }, english);
      expect(!issue).toBe(length >= min && length <= max);
    }
  });

  it('counts pinned releases and all rules across guides', () => {
    const buyer = profile();
    const starts: Record<string, { version: string }> = clientRelease.quickStarts;
    const guides = Object.entries(clientRelease.buyerReleases).map(
      ([key, releaseHash]): GuideTerms => ({
        guide: key as Code,
        releaseHash,
        version: starts[key]?.version ?? key.split('@')[1].split('~')[0],
        rules: [],
      })
    );
    expect(guides).toHaveLength(counts.guides[0]);
    expect(() => assertSupported({ ...buyer, guides })).not.toThrow();
    const extra = { ...buyer, guides: [...guides, guides[0]] };
    expect(extra.guides).toHaveLength(counts.guides[1]);
    expect(() => assertSupported(extra)).toThrow();
    expect(designProblem(extra, [], english)).toContain(String(counts.guides[0]));

    const template = buyer.guides[0].rules[0];
    const pair = { ...buyer, guides: guides.slice(0, 2) };
    for (const group of pair.guides) {
      group.rules = Array.from({ length: counts.rules[0] / 2 }, (_, i) => ({
        ...template,
        field: 'Field' + i,
      }));
    }
    expect(designProblem(pair, [], english)).toBe('');
    expect(() => assertSupported(pair)).not.toThrow();
    pair.guides[0].rules.push(template);
    expect(pair.guides.flatMap((g) => g.rules)).toHaveLength(counts.rules[1]);
    expect(() => assertSupported(pair)).toThrow();
    expect(designProblem(pair, [], english)).toContain(String(counts.rules[0]));
  });

  it('accepts UTF-8 bytes up to the exact limit and stops larger transfers locally', async () => {
    const [max, excess] = counts.bytes;
    const buyer = profile();
    const rule = buyer.guides[0].rules[0];
    rule.field = 'SerialNumber';
    rule.operator = 'oneOf';
    rule.values = Array.from({ length: 128 }, (_, i) => String(i));
    rule.note = '水';
    // Spread the padding over legal, distinct choices and a short UTF-8 note.
    const padding = Math.floor((max - byteLength(buyer)) / rule.values.length);
    rule.values = rule.values.map((v) => v + 'x'.repeat(padding));
    rule.note += 'x'.repeat(max - byteLength(buyer));
    expect(byteLength(buyer)).toBe(max);
    expect(designProblem(buyer, [], english)).toBe('');
    expect(() => assertSupported(buyer)).not.toThrow();
    const send = vi.fn().mockImplementation(() => Promise.resolve(Response.json(buyer)));
    vi.stubGlobal('fetch', send);
    const signal = new AbortController().signal;
    const file = () => new File([JSON.stringify(buyer)], 'order.json');
    await validateBuyer(buyer, signal);
    expect(send.mock.calls[0][0]).toContain('/requirements/issue');
    await upload(file(), 'request');
    expect(send.mock.calls[1][0]).toContain('purpose=request&buyerSchema=2');
    rule.note += 'x';
    expect(byteLength(buyer)).toBe(excess);
    expect(designProblem(buyer, [], english)).toContain('64 KiB');
    await expect(validateBuyer(buyer, signal)).rejects.toThrow('64 KiB');
    await expect(upload(file(), 'request')).rejects.toThrow('64 KiB');
    await expect(inspectDelivery(file(), product, signal, catalogue)).rejects.toThrow(
      '64 KiB'
    );
    expect(send).toHaveBeenCalledTimes(2);
  });
});

// @vitest-environment node
import { afterEach, describe, expect, it, vi } from 'vitest';
import { quickStarts } from '../../tests/studioFixtures';
import { getBuyerFields, validateBuyer } from './api';
import { examples } from './model';
import clientRelease from './clientRelease.json';
import {
  byteLength,
  changeOperator,
  copyTerms,
  designProblem,
  emptyRequest,
  fieldIndex,
  fieldTitle,
  nextRevision,
  packageProblem,
  replaceRule,
  ruleProblem,
  termChanges,
} from './designer';
import type { BuyerField, BuyerRequest, FieldRule } from './types';

const english = (en: string) => en;
const german = (_: string, de: string) => de;
const source: BuyerRequest = {
  ...emptyRequest(),
  name: 'Cooling pumps',
  guides: [
    {
      guide: '02006',
      version: '4.0',
      releaseHash: clientRelease.buyerReleases['02006'],
      rules: [],
    },
  ],
};
const field: FieldRule = {
  field: 'SerialNumber',
  operator: 'equals',
  values: ['007'],
  note: 'ID on plate',
  scope: 'every',
  severity: 'required',
};

afterEach(() => vi.unstubAllGlobals());

describe('buyer authoring', () => {
  it('creates an independent v2 copy and preserves legacy restrictions', () => {
    const saved = structuredClone(examples[0]);
    const v2 = copyTerms(saved, quickStarts);
    expect(v2.schemaVersion).toBe(2);
    expect(v2.guides.map((g) => g.guide)).toEqual(['02006']);
    v2.require.length = 0;
    v2.languages.push('nl');
    expect(saved).toEqual(examples[0]);
    expect(
      copyTerms({ ...saved, template: 'any', languages: [], require: [] }, quickStarts).guides
    ).toEqual([]);
    const revised = copyTerms(source, quickStarts);
    revised.guides[0].rules.push(field);
    expect(source.guides[0].rules).toHaveLength(0);
  });
  it('preserves leading zeros, skips taken revisions and never overwrites different terms', () => {
    const buyer = { ...source, version: 'R009' };
    expect(nextRevision(buyer, [{ ...source, version: 'R010' }])).toBe('R011');
    expect(nextRevision({ ...buyer, version: 'A'.repeat(30) }, [])).toBe('');
    expect(designProblem(buyer, [buyer], english)).toBe('');
    expect(designProblem({ ...buyer, format: 'xml' }, [buyer], english)).toContain(
      'different terms'
    );
    expect(designProblem({ ...buyer, name: ' ' + buyer.name }, [], english)).toContain(
      'outer spaces'
    );
    expect(designProblem({ ...buyer, guides: [] }, [], german)).toContain('Vorlage');
  });
  it('does not silently remove delivery conditions or issue an impossible XML reader check', () => {
    const request: BuyerRequest = {
      ...source,
      format: 'aasx-xml',
      target: '3.0',
      require: ['reader', 'embedded'],
    };
    expect(packageProblem(request, english)).toContain('BaSyx 2.1');
    expect(packageProblem({ ...request, format: 'json' }, german)).toContain('AASX');
    expect(packageProblem({ ...request, format: 'aasx-json' }, english)).toBe('');
    expect(packageProblem({ ...request, require: [] }, english)).toBe('');
    expect(request.require).toEqual(['reader', 'embedded']);
    expect(packageProblem({ ...source, languages: ['de-DE', 'en'] }, english)).toBe('');
    expect(packageProblem({ ...source, languages: ['de', 'de'] }, english)).toContain('distinct');
  });
  it('edits by complete field path and displays the differences between issued terms', () => {
    const sibling = { ...field, field: 'Order.SerialNumber' };
    const old = replaceRule(
      replaceRule(source, '02006', field.field, field),
      '02006',
      sibling.field,
      sibling
    );
    const changed: FieldRule = {
      ...field,
      values: ['007 '],
      note: 'New note',
      severity: 'recommended',
      scope: 'any',
    };
    const next = replaceRule(old, '02006', field.field, changed);
    expect(old.guides[0].rules[0]).toEqual(field);
    expect(next.guides[0].rules).toEqual([changed, sibling]);
    expect(termChanges(old, next, english)).toEqual([
      {
        label: '02006 · SerialNumber',
        before: expect.stringContaining('"007"'),
        after: expect.stringContaining(
          '"007 " · Recommended · At least one per submodel · "New note"'
        ),
      },
    ]);
    const removed = replaceRule(next, '02006', sibling.field);
    expect(removed.guides[0].rules).toEqual([changed]);
    expect(termChanges(next, removed, english)).toEqual([
      { label: '02006 · Order.SerialNumber', before: expect.any(String), after: undefined },
    ]);
    const changedOrder = { ...old, guides: [{ ...old.guides[0], rules: [sibling, field] }] };
    expect(termChanges(old, changedOrder, english)[0].label).toContain('Rule order');
    const without = {
      ...next,
      guides: [],
      version: '2.0',
      target: '3.0' as const,
      require: ['serial' as const],
    };
    expect(termChanges(next, without, english).map((c) => c.label)).toEqual([
      'Revision',
      'AAS',
      'Package terms',
      'Guide · 02006',
      '02006 · SerialNumber',
      '02006 · Order.SerialNumber',
    ]);
  });
  it('shows moves among retained guides and rules even when membership also changes', () => {
    const [plate] = source.guides;
    const second = { ...plate, guide: '02003' as const };
    const removed = { ...plate, guide: '02007@1.0.3' as const };
    const sibling = { ...field, field: 'Order.SerialNumber' };
    const added = { ...field, field: 'Customer.SerialNumber' };
    const before = { ...source, guides: [{ ...plate, rules: [field, sibling] }, removed, second] };
    const after = { ...source, guides: [second, { ...plate, rules: [sibling, added, field] }] };
    expect(termChanges(before, after, english)).toEqual([
      { label: 'Guide order', before: '02006 · 02003', after: '02003 · 02006' },
      {
        label: '02006 · Rule order',
        before: 'SerialNumber · Order.SerialNumber',
        after: 'Order.SerialNumber · SerialNumber',
      },
      { label: '02006 · Customer.SerialNumber', before: undefined, after: expect.any(String) },
      { label: 'Guide · 02007@1.0.3', before: expect.any(String), after: undefined },
    ]);
  });
  it('counts Unicode characters without shortening a value or its supplier note', () => {
    expect(ruleProblem({ ...field, note: '🔩'.repeat(280) }, english)).toBe('');
    expect(ruleProblem({ ...field, note: '🔩'.repeat(281) }, german)).toContain('280');
    expect(ruleProblem({ ...field, values: ['🚿'.repeat(512)] }, english)).toBe('');
    expect(ruleProblem({ ...field, values: ['a'.repeat(513)] }, english)).toContain('512');
    expect(ruleProblem({ ...field, operator: 'between', values: ['7', '7'] }, english)).toBe('');
    expect(ruleProblem({ ...field, operator: 'oneOf', values: ['7', '7'] }, english)).toContain(
      'duplicate'
    );
  });
  it('never coerces a lexical value into a number or a different condition', () => {
    expect(changeOperator(field, 'oneOf').values).toEqual(['007']);
    expect(changeOperator(field, 'between').values).toEqual(['', '']);
    expect(changeOperator(field, 'present').values).toEqual([]);
    expect(changeOperator(field, 'https').values).toEqual([]);
    expect(changeOperator(field, 'languages').values).toEqual(['']);
    expect(changeOperator(field, 'mediaTypes').values).toEqual(['']);
    expect(
      changeOperator({ ...field, operator: 'oneOf', values: ['007', '008'] }, 'equals').values
    ).toEqual(['007']);
  });
  it('indexes language variants, nested positions and concept identifiers', () => {
    const item: BuyerField = {
      minimum: 0,
      maximum: 1,
      repeated: false,
      choices: [],
      bounds: null,
      operators: ['present'],
      unavailableReason: null,
      alternatives: [],
      mediaTypes: [],
      nonNegative: false,
      canIdentifier: false,
      durationPrecision: false,
      requiredNames: [],
      discriminator: null,
      field: 'Motor.Speed',
      semanticId: 'urn:example:speed',
      unit: 'rpm',
      valueType: 'xs:float',
      modelType: 'Property',
      idShort: 'Speed',
      labels: { 'de-DE': 'Drehzahl', en: 'shaft speed' },
    };
    for (const word of [
      'motor.speed',
      'drehzahl',
      'urn:example:speed',
      'shaft speed',
      'rpm',
      'xs:float',
    ])
      expect(fieldIndex(item)).toContain(word);
    expect(fieldTitle(item, 'en')).toBe('Shaft speed');
    expect(fieldTitle({ ...item, idShort: 'SerialNumber' }, 'de')).toBe('Seriennummer');
  });
  it('checks size in UTF-8 before transmitting and refuses substituted responses', async () => {
    const bad = { ...source, name: '水'.repeat(23000) };
    expect(byteLength(bad)).toBeGreaterThan(65536);
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(Response.json({ ...source, version: '1.1' }))
      .mockResolvedValueOnce(Response.json(source));
    vi.stubGlobal('fetch', fetch);
    const signal = new AbortController().signal;
    await expect(validateBuyer(bad, signal)).rejects.toThrow('64 KiB');
    expect(fetch).not.toHaveBeenCalled();
    await expect(validateBuyer(source, signal)).rejects.toThrow('different terms');
    const result = await validateBuyer(source, signal);
    expect(result.data).toBe(JSON.stringify(source));
    expect(result.digest).toMatch(/^[a-f0-9]{64}$/);
    expect(fetch.mock.calls[0][1].body).toBe(JSON.stringify(source));
  });
  it('rejects altered field descriptions even when their plan ID matches', async () => {
    const fetch = vi.fn().mockResolvedValueOnce(
      Response.json({
        ...source.guides[0],
        fields: [{ field: 'SerialNumber', operators: ['https'] }],
      })
    );
    vi.stubGlobal('fetch', fetch);
    await expect(
      getBuyerFields('02006', quickStarts, new AbortController().signal)
    ).rejects.toThrow('changed');
    expect(fetch.mock.calls[0][0]).toMatch(/requirements\/fields\/02006$/);
  });
});

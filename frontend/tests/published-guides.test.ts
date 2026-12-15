// @vitest-environment node
import { readFileSync } from 'node:fs';
import { gunzipSync } from 'node:zlib';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { getPlan } from '../src/studio/api';
import {
  caption,
  ensureSlot,
  fieldSearch,
  guideTree,
  previewValue,
  roleOf,
  targetSlot,
} from '../src/studio/guideTree';
import {
  addField,
  children,
  codeOf,
  createDraft,
  instanceOf,
  compareDefinitions,
  definitionConflicts,
  includesTemplate,
  restorableReferences,
  setText,
  attachTemplate,
  removeAt,
} from '../src/studio/model';
import type { Catalogue, Plan, PublishedGuide } from '../src/studio/types';
import pins from '../src/studio/guidePins.json';

// Read exactly the plans that ship in the backend. The browser only downloads
// a single selection and cannot import these files from the frontend bundle.
const root = '../backend/app/services/studio/resources/guides/';
const index: Record<string, PublishedGuide> = JSON.parse(readFileSync(root + 'index.json', 'utf8'));
const bytes = (key: string) => gunzipSync(readFileSync(root + key + '.json.gz'));
const guide = (key: string) => ({
  ...index[key],
  plan: JSON.parse(bytes(key).toString()) as Plan,
});
const runs = '02031-2@1.0';
const dpp = '02099-1@1.0.2';

afterEach(() => vi.unstubAllGlobals());

describe('installed guides', () => {
  it('pins the complete set of client plans', () => {
    expect(Object.keys(pins).sort()).toEqual(Object.keys(index).sort());
  });
  it.each(Object.keys(pins))(
    'loads %s by digest without copying examples into a product',
    async (key) => {
      const fetch = vi.fn(async () => new Response(bytes(key)));
      vi.stubGlobal('fetch', fetch);
      const plan = await getPlan(index[key], new AbortController().signal);
      expect(fetch.mock.calls[0][0]).toContain('/api/studio/guides/' + encodeURIComponent(key));
      const selected = { ...index[key], plan };
      expect(selected.planSha256).toBe(pins[key as keyof typeof pins]);
      const draft = createDraft(selected, 'Synthetic', 'Instance');
      const sm = draft.environment.submodels![0];
      const tree = guideTree(plan.root, sm, 0);
      expect(sm.id).not.toBe(selected.sourceId);
      expect(sm.id).not.toBe(instanceOf(selected).id);
      expect(sm.kind).toBe('Instance');
      expect(codeOf(index as Catalogue, sm)).toBe(key);
      expect(tree.extra).toEqual([]);
      expect(tree.all.some((s) => previewValue(s.item))).toBe(false);
      expect(tree.all.some((s) => /__0+__$/.test(s.item?.idShort || ''))).toBe(false);
      expect(tree.all.every((s) => caption(s, 'en') && caption(s, 'de'))).toBe(true);
      // Materialize the optional branches in a stable form address space.
      const excluded = new Set<string>();
      const selectedGroups = new Set<string>();
      for (const slot of tree.all) {
        if (slot.field.unavailable) {
          expect(slot.field.element.idShort).toBe('MovingPart');
          expect(slot.required).toBe(false);
          expect(() => ensureSlot(sm, slot)).toThrow(/conflicting source/);
          excluded.add(slot.key);
          continue;
        }
        const alternative = slot.field.exclusive && slot.parent!.key + ':' + slot.field.exclusive;
        if (excluded.has(slot.parent!.key) || (alternative && selectedGroups.has(alternative))) {
          excluded.add(slot.key);
          continue;
        }
        if (alternative) selectedGroups.add(alternative);
        ensureSlot(sm, slot);
      }
      const full = guideTree(plan.root, sm, 0);
      expect(full.all.filter((s) => !s.item).map((s) => s.key)).toEqual([...excluded]);
      expect(full.extra).toHaveLength(0);
      expect(
        full.all
          .filter((s) => s.parent?.item?.modelType === 'SubmodelElementList')
          .every((s) => !s.item?.idShort)
      ).toBe(true);
      expect(plan).toEqual(guide(key).plan);
    }
  );
  it('rejects a damaged response before parsing it and supports retry', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(new Response('broken'))
        .mockResolvedValueOnce(new Response(bytes(runs)))
    );
    const signal = new AbortController().signal;
    await expect(getPlan(index[runs], signal)).rejects.toThrow(/guide has changed/);
    await expect(getPlan(index[runs], signal)).resolves.toEqual(guide(runs).plan);
    expect(() => instanceOf(index[runs])).toThrow(/Load/);
  });
  it('keeps required descendants of optional groups dormant until entry', () => {
    const selected = guide(dpp);
    const sm = instanceOf(selected);
    const before = guideTree(selected.plan.root, sm, 2);
    const hidden = before.all.find(
      (s) => s.parent?.field.element.idShort === 'contentSpecificationIds'
    )!;
    expect(hidden.item).toBeUndefined();
    expect(before.missing).not.toContain(hidden);
    const child = ensureSlot(sm, hidden);
    const after = guideTree(selected.plan.root, sm, 2);
    expect(after.missing).toHaveLength(before.missing.length + 1);
    expect(child.idShort).toBeUndefined();
    expect(ensureSlot(sm, hidden)).toBe(child);
    setText(child, 'urn:example:standard');
    const populated = guideTree(selected.plan.root, sm, 2);
    expect(populated.missing).toHaveLength(before.missing.length);
    const slot = populated.all.find((s) => s.item === child)!;
    expect(targetSlot(populated.all, 'environment.' + slot.path + '.value')).toBe(slot);
    expect(slot.path).toMatch(/^submodels\[2\]\.submodelElements\[\d+\]\.value\[0\]$/);
  });
  it('addresses independent repetitions, preserves zero and reports extensions separately', () => {
    const selected = guide(runs);
    const sm = instanceOf(selected);
    const field = selected.plan.root.children!.find((s) => s.element.idShort === 'Run__00__')!;
    const extra = addField(sm, field);
    expect(extra.idShort).toEqual('Run02');
    const rows = children(sm);
    expect(rows[0].idShort).toEqual('Run01');
    const tree = guideTree(selected.plan.root, sm, 0);
    const results = tree.all.filter((s) => s.item?.idShort === 'RunResult');
    expect(results).toHaveLength(2);
    expect(results[1].path).not.toBe(results[0].path);
    setText(results[1].item!, '0');
    expect(previewValue(results[1].item!)).toBe('0');
    expect(previewValue(results[0].item!)).toBe('');
    rows.push({
      modelType: 'Property',
      valueType: 'xs:string',
      idShort: 'RunNotes',
      value: 'Keep',
    });
    const changed = guideTree(selected.plan.root, sm, 0);
    expect(changed.extra.map(({ item }) => item.value)).toEqual(['Keep']);
    expect(changed.missing.map((s) => s.key)).toContain(results[0].key);
    expect(changed.missing.map((s) => s.key)).not.toContain(results[1].key);
  });
});

it('applies the AAS list ordering default when progress checks imported data', () => {
  for (const [key, name] of [
    [dpp, 'contentSpecificationIds'],
    ['02046@1.0.2', 'WorkstationConfigurationRecords'],
  ]) {
    const source = guide(key);
    const sm = instanceOf(source);
    const check = () => guideTree(source.plan.root, sm, 0);
    const list = check().all.find((s) => s.field.element.idShort === name)!;
    const item = ensureSlot(sm, list);
    const original = item.orderRelevant;
    const flagged = () => check().missing.some((s) => s.item === item);
    expect(flagged()).toBe(false);
    item.orderRelevant = !original;
    expect(flagged()).toBe(true);
    delete item.orderRelevant;
    expect(flagged()).toBe(original === false);
    expect(item).not.toHaveProperty('orderRelevant');
  }
});

it('includes every installed module in progress and allows removal above the minimum', () => {
  const selected = guide('02007@1.0.3');
  const draft = createDraft(selected, 'Drive firmware', 'Instance');
  const sm = draft.environment.submodels![0];
  const check = () => guideTree(selected.plan.root, sm, 0);
  const slot = check().all.find((s) => s.field.element.idShort === 'InstalledModule')!;
  const first = ensureSlot(sm, slot);
  setText(first, 'Drive');
  const parent = check().all.find((s) => s.item === first)!.parent!.item!;
  const second = addField(parent, slot.field);
  const missing = () => check().missing.find((s) => s.item === second);
  expect(missing()?.canRemove).toBe(true);
  setText(second, 'Console');
  expect(missing()).toBeUndefined();
  setText(second, '');
  const empty = missing()!;
  expect(empty.required).toBe(true);
  removeAt(draft, parent, empty.index);
  expect(missing()).toBeUndefined();
  expect(check().all.find((s) => s.item === first)?.canRemove).toBe(false);
  expect(first.value).toBe('Drive');
});

it('preserves the original product when two published definitions conflict', () => {
  const draft = createDraft(guide('02031-1@1.0'), 'Line 8', 'Type');
  const before = structuredClone(draft);
  expect(() => attachTemplate(draft, guide(runs))).toThrow(
    /conflicts with an existing concept description/
  );
  expect(draft).toEqual(before);
});

it('bounds broad results but still finds an exact repeat outside the first page', () => {
  const selected = guide(runs);
  const sm = instanceOf(selected);
  for (let i = 0; i < 101; i++) addField(sm, selected.plan.root.children![0]);
  const all = guideTree(selected.plan.root, sm, 0).all;
  const search = fieldSearch(all, 'en');
  expect(search('run', 51)).toHaveLength(51);
  expect(search('Run102', 51).map((s) => s.item?.idShort)).toEqual(['Run102']);
  expect(search('run 102', 51).map((s) => s.item?.idShort)).toEqual(['Run102']);
});

describe('combining published releases', () => {
  const battery = Object.keys(index)
    .filter((k) => k.startsWith('02035-'))
    .sort();
  const installed = Object.fromEntries(battery.map((code) => [code, guide(code)])) as Catalogue;

  it('combines all seven battery parts only after the actual conflicts have been reviewed', () => {
    const draft = createDraft(guide(battery[0]), 'Demonstrator', 'Instance');
    for (const key of battery.slice(1)) {
      const incoming = guide(key);
      const conflicts = definitionConflicts(draft, incoming);
      if (incoming.number === '02035-4') {
        expect(conflicts).toHaveLength(2);
        const before = structuredClone(draft);
        expect(() => attachTemplate(draft, incoming)).toThrow('conflicts');
        expect(() => attachTemplate(draft, incoming, conflicts.slice(0, 1))).toThrow('conflicts');
        const stale = structuredClone(conflicts);
        stale[0].current.idShort = 'AnotherDefinition';
        expect(() => attachTemplate(draft, incoming, stale)).toThrow('conflicts');
        expect(draft).toEqual(before);
      } else expect(conflicts).toHaveLength(0);
      attachTemplate(draft, incoming, conflicts);
      for (const { current } of conflicts) {
        expect(draft.environment.conceptDescriptions!.filter((c) => c.id === current.id)).toEqual([
          current,
        ]);
      }
    }
    const env = draft.environment;
    expect(env.submodels!.map((sm) => codeOf(installed, sm))).toEqual(battery);
    expect(env.assetAdministrationShells![0].submodels).toHaveLength(7);
    const ids = env.conceptDescriptions!.map((cd) => cd.id);
    expect(new Set(ids).size).toEqual(ids.length);
    const diff = compareDefinitions(draft, installed);
    expect(diff.ambiguous).toHaveLength(2);
    expect(diff.omitted).toHaveLength(2);
    expect(diff.changed).toEqual([]);
    env.conceptDescriptions = env.conceptDescriptions!.filter(
      (cd) => !diff.ambiguous.includes(cd.id)
    );
    expect(compareDefinitions(draft, installed).missing).toEqual([]);
    expect(restorableReferences(draft, installed)).toEqual([]);
  });

  it.each([
    ['02035-2@1.0.2', '02004@2.0.4'],
    ['02035-3@1.0.2', '02023@1.0.3'],
  ])('uses the exact template ID to distinguish %s from %s', (k, other) => {
    const draft = createDraft(guide(k), 'Battery', 'Instance');
    const sm = draft.environment.submodels![0];
    const c = index as Catalogue;
    expect(codeOf(c, sm)).toBe(k);
    expect(includesTemplate([sm], guide(k))).toBe(true);
    expect(includesTemplate([sm], guide(other))).toBe(false);
    attachTemplate(draft, guide(other), definitionConflicts(draft, guide(other)));
    expect(draft.environment.submodels!.map((s) => codeOf(c, s))).toEqual([k, other]);
    delete sm.administration!.templateId;
    expect(codeOf(c, sm)).toBeUndefined();
    expect(includesTemplate([sm], guide(other))).toBe(true);
  });

  it('limits mutually exclusive options to their own parent and catches stale selections', () => {
    const { plan } = guide('02032@1.0.1');
    const sm = instanceOf(guide('02032@1.0.1'));
    const all = guideTree(plan.root, sm, 0).all;
    const tube = all.find((s) => s.field.element.idShort === 'Tube')!;
    const bar = all.find((s) => s.field.element.idShort === 'RoundBar')!;
    ensureSlot(sm, tube);
    expect(() => ensureSlot(sm, bar)).toThrow('other alternative');
    const live = guideTree(plan.root, sm, 0).all.find((s) => s.key === bar.key)!;
    expect(live.alternative?.key).toBe(tube.key);
    expect(() => ensureSlot(sm, live)).toThrow('other alternative');
    const shape = ensureSlot(sm, tube.parent!);
    addField(shape, bar.field);
    const invalid = guideTree(plan.root, sm, 0);
    expect(invalid.missing.some((s) => s.key === tube.key)).toBe(true);
    expect(invalid.missing.find((s) => s.key === tube.key)?.canRemove).toBe(true);
  });
});

describe('IDTA 02020 capability choices', () => {
  function setup() {
    const selected = guide('02020@1.0.3');
    const sm = instanceOf(selected);
    const tree = () => guideTree(selected.plan.root, sm, 0);
    const slot = (id: string) => tree().all.find((s) => s.field.element.idShort === id)!;
    return { sm, tree, slot };
  }
  it('prioritises the exact name and checks role type, semantic identity and mutually exclusive truth values', () => {
    const { tree, slot } = setup();
    expect(fieldSearch(tree().all, 'en')('Capability', 51)[0].field.element.idShort).toBe(
      'Capability'
    );
    const { field, item } = slot('Capability');
    expect(roleOf(field, item!).selected).toBe('');
    const [required, offered] = field.roles!;
    const role = { kind: 'ValueQualifier', valueType: 'xs:boolean', value: '1' };
    item!.qualifiers = [
      { ...required, ...role },
      { type: 'Other', value: 'example' },
    ];
    expect(roleOf(field, item!).selected).toBe('Required');
    item!.qualifiers.push({ ...offered, ...role });
    expect(roleOf(field, item!).selected).toBe('invalid');
    expect(tree().missing.map((s) => s.item)).toContain(item);
    item!.qualifiers[0].value = 'false';
    expect(roleOf(field, item!).selected).toBe('Offered');
    item!.qualifiers[2].semanticId = required.semanticId;
    expect(roleOf(field, item!).selected).toBe('invalid');
  });
  it('keeps choices scoped to the container and blocks other representations until removal', () => {
    const { tree, sm, slot } = setup();
    expect(tree().missing).toHaveLength(0);
    const group = ensureSlot(sm, slot('PropertyContainer'));
    expect(slot('PropertyContainer').choiceIssue).toBe('missing');
    const range = ensureSlot(sm, slot('PropertyRange'));
    expect(slot('PropertyContainer').choiceIssue).toBeUndefined();
    expect(tree().missing.map((s) => s.item)).toContain(range);
    range.min = '0';
    expect(tree().missing).toHaveLength(0);
    expect(() => ensureSlot(sm, slot('PropertyProperty'))).toThrow(/other alternative/);
    range.idShort = 'StrokeLength';
    expect(slot('PropertyRange').item).toBe(range);
    expect(children(group)).toEqual([range]);
    expect(tree().extra).toHaveLength(0);
    ensureSlot(sm, slot('ConstraintSet'));
    expect(slot('ConstraintSet').choiceIssue).toBe('missing');
    const tag = ensureSlot(sm, slot('ConstraintType'));
    expect(slot('PropertyConstraintContainer').choiceIssue).toBe('missing');
    setText(tag, 'OperationConstraint');
    ensureSlot(sm, slot('BasicConstraint'));
    expect(slot('PropertyConstraintContainer').choiceIssue).toBe('mismatch');
    setText(tag, 'BasicConstraint');
    expect(slot('PropertyConstraintContainer').choiceIssue).toBeUndefined();
  });
});

it('keeps policy names numbered after an imported member and blocks a malformed alias', () => {
  const selected = guide('02056@1.0.3');
  const sm = instanceOf(selected);
  const tree = () => guideTree(selected.plan.root, sm, 0);
  const target = tree().all.find((s) => s.field.numbered)!;
  const first = ensureSlot(sm, target);
  expect(first.idShort).toBe('Policy01');
  const second = addField(target.parent!.item!, target.field);
  expect(second.idShort).toBe('Policy02');
  second.idShort = 'PolicyX';
  expect(tree().missing.map((s) => s.item)).toContain(second);
  expect(tree().extra).toHaveLength(0);
});

it('distinguishes a missing optional field from an unlisted imported code', () => {
  const g = guide('02019@1.0.4');
  const sm = instanceOf(g);
  const inspect = () => guideTree(g.plan.root, sm, 0);
  const field = inspect().all.find((s) => s.field.element.idShort === 'FailureProbability');
  if (!field) throw new Error('Missing probability field');
  const item = ensureSlot(sm, field);
  const missing = () => inspect().missing.some((s) => s.item === item);
  expect(missing()).toBe(false);
  for (const value of ['   ', '\ufeff', 'unknown']) {
    item.value = value;
    expect(missing()).toBe(true);
  }
  setText(item, 'low');
  expect(missing()).toBe(false);
  setText(item, '');
  expect(missing()).toBe(false);
});

it('recognizes the conflicting rack field by either source IRI after renaming', () => {
  const g = guide('02021@1.0.3');
  const sm = instanceOf(g);
  const inspect = () => guideTree(g.plan.root, sm, 0);
  const slot = inspect().all.find((s) => s.field.unavailable);
  if (!slot?.parent?.parent) throw new Error('Missing rack drive field');
  const rack = ensureSlot(sm, slot.parent);
  const member = { ...structuredClone(slot.field.element), idShort: 'DrivePart', value: '1' };
  (rack.statements ??= []).push(member);
  expect(inspect().missing.some((s) => s.item === member)).toBe(true);
  rack.idShort = 'FeedAxle';
  ensureSlot(sm, slot.parent.parent).idShort = 'DriveAssembly';
  const key = member.semanticId!.keys[0];
  key.value = 'https://admin-shell.io/idta/PowerDriveTrainSizing/MovingPart/1/0';
  expect(inspect().missing.some((s) => s.item === member)).toBe(true);
  key.value = 'urn:example:vendor:drive';
  expect(inspect().extra.some((s) => s.item === member)).toBe(true);
});

// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { ensureSlot, fieldSearch, guideTree, roleOf } from '../src/studio/guideTree';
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
} from '../src/studio/model';
import { guide, index, registry } from './publishedFixtures';

describe('combining published releases', () => {
  const battery = Object.keys(index)
    .filter((k) => k.startsWith('02035-'))
    .sort();
  const installed = { ...registry };
  for (const code of battery) {
    const item = guide(code);
    installed[item.key] = item;
  }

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
    expect(codeOf(registry, sm)).toBe(k);
    expect(includesTemplate([sm], guide(k))).toBe(true);
    expect(includesTemplate([sm], guide(other))).toBe(false);
    attachTemplate(draft, guide(other), definitionConflicts(draft, guide(other)));
    expect(draft.environment.submodels!.map((s) => codeOf(registry, s))).toEqual([k, other]);
    delete sm.administration!.templateId;
    expect(codeOf(registry, sm)).toBeUndefined();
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

it('preserves the original product when two published definitions conflict', () => {
  const draft = createDraft(guide('02031-1@1.0'), 'Line 8', 'Type');
  const before = structuredClone(draft);
  expect(() => attachTemplate(draft, guide('02031-2@1.0'))).toThrow(
    /conflicts with an existing concept description/
  );
  expect(draft).toEqual(before);
});

it('bounds broad results but still finds an exact repeat outside the first page', () => {
  const selected = guide('02031-2@1.0');
  const sm = instanceOf(selected);
  for (let i = 0; i < 101; i++) addField(sm, selected.plan.root.children![0]);
  const all = guideTree(selected.plan.root, sm, 0).all;
  const search = fieldSearch(all, 'en');
  expect(search('run', 51)).toHaveLength(51);
  expect(search('Run102', 51).map((s) => s.item?.idShort)).toEqual(['Run102']);
  expect(search('run 102', 51).map((s) => s.item?.idShort)).toEqual(['Run102']);
});

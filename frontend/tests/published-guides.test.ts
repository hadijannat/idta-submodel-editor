// @vitest-environment node
import { readFileSync } from 'node:fs';
import { gunzipSync } from 'node:zlib';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { getPlan, rejectedSourceGuide, upload } from '../src/studio/api';
import embedded from '../src/studio/embeddedSources.json';
import {
  caption,
  ensureSlot,
  fieldSearch,
  guideTree,
  previewValue,
  roleOf,
  outsideBounds,
  targetSlot,
} from '../src/studio/guideTree';
import { sameTarget, schemeOptions, selectedScheme } from '../src/studio/guideBindings';
import {
  addField,
  children,
  codeOf,
  createDraft,
  instanceOf,
  compareDefinitions,
  definitionConflicts,
  includesTemplate,
  lookup,
  restorableReferences,
  setText,
  attachTemplate,
  removeAt,
} from '../src/studio/model';
import type { Catalogue, Plan, PublishedGuide } from '../src/studio/types';
import pins from '../src/studio/guidePins.json';
import { attributeList, linkPlant, plantLinks } from '../src/studio/plant';

it('binds by reference type and every ordered key while retaining optional annotations', () => {
  const submodel = { type: 'Submodel', value: 'urn:demo:plant' };
  const property = { type: 'Property', value: 'Rate' };
  const target = { type: 'ModelReference', keys: [submodel, property] };
  const annotated = {
    ...structuredClone(target),
    referredSemanticId: {
      type: 'ExternalReference',
      keys: [{ type: 'GlobalReference', value: 'urn:demo:flow' }],
    },
  };
  expect(sameTarget(target, annotated)).toBe(true);
  expect(annotated.referredSemanticId.keys[0].value).toBe('urn:demo:flow');
  for (const other of [
    { ...target, type: 'ExternalReference' },
    { ...target, keys: [submodel] },
    { ...target, keys: [property, submodel] },
    { ...target, keys: [submodel, { ...property, type: 'File' }] },
    { ...target, keys: [submodel, { ...property, value: 'Speed' }] },
  ]) {
    expect(sameTarget(target, other)).toBe(false);
  }
  const empty = { ...target, keys: [] };
  expect(sameTarget(empty, empty)).toBe(false);
  expect(sameTarget()).toBe(false);
});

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
  it('offers the separate embedded guide only after an exact rejected source match', async () => {
    const [pin] = embedded;
    expect(embedded.map((p) => p.key)).toEqual(
      Object.keys(index).filter((code) => index[code].embeddedModel)
    );
    expect(index[pin.key].sha256).toBe(pin.sha256);
    const registry = index as Catalogue;
    const file = new File([new Uint8Array(pin.bytes)], 'renamed.aasx');
    const read = vi.spyOn(file, 'arrayBuffer');
    const fetch = vi
      .fn<typeof globalThis.fetch>()
      .mockImplementation(
        async () => new Response(JSON.stringify({ message: 'Not importable' }), { status: 422 })
      );
    vi.stubGlobal('fetch', fetch);
    const failure = await upload(file, 'open').catch((e: unknown) => e);
    await expect(
      rejectedSourceGuide(new Error('offline'), file, registry)
    ).resolves.toBeUndefined();
    await expect(
      rejectedSourceGuide(failure, new File(['x'], 'other.aasx'), registry)
    ).resolves.toBeUndefined();
    const cancelled = new AbortController();
    cancelled.abort();
    await expect(
      rejectedSourceGuide(failure, file, registry, cancelled.signal)
    ).resolves.toBeUndefined();
    expect(read).not.toHaveBeenCalled();
    await expect(rejectedSourceGuide(failure, file, registry)).resolves.toBeUndefined();
    // Simulate only the browser digest to test the positive route without
    // redistributing the upstream archive. Real bytes are checked offline.
    const expected = Uint8Array.from(Buffer.from(pin.sha256, 'hex')).buffer;
    const digest = vi.spyOn(crypto.subtle, 'digest').mockResolvedValue(expected);
    try {
      const inFlight = new AbortController();
      const pending = rejectedSourceGuide(failure, file, registry, inFlight.signal);
      inFlight.abort();
      await expect(pending).resolves.toBeUndefined();
      expect(digest).not.toHaveBeenCalled();
      await expect(rejectedSourceGuide(failure, file, registry)).resolves.toBe(index[pin.key]);
      for (const change of [
        { embeddedModel: false },
        { key: '02004@2.0.4' },
        { sha256: 'f'.repeat(64) },
        { planSha256: '0'.repeat(64) },
      ]) {
        const edited = { ...registry, [pin.key]: { ...index[pin.key], ...change } } as Catalogue;
        await expect(rejectedSourceGuide(failure, file, edited)).resolves.toBeUndefined();
      }
      const other = await upload(file, 'attachment').catch((e: unknown) => e);
      await expect(rejectedSourceGuide(other, file, registry)).resolves.toBeUndefined();
      expect(fetch).toHaveBeenCalledTimes(2);
    } finally {
      digest.mockRestore();
    }
  });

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

describe('asset interfaces and production data', () => {
  it.each(['1.0.1', '1.1.2', '1.2.2'])('keeps interface schemes local for %s', (version) => {
    const g = guide('02017@' + version);
    const sm = instanceOf(g);
    const inspect = () => guideTree(g.plan.root, sm, 0);
    expect(children(sm)).toHaveLength(0);
    expect(inspect().top.choiceIssue).toBe('missing');
    const scheme = inspect().all.find((s) => s.field.element.idShort === 'nosec_sc');
    if (!scheme) throw new Error('Missing sample scheme');
    const definition = ensureSlot(sm, scheme);
    definition.idShort = 'Public';
    const row = inspect().all.find((s) => s.item && s.field.schemeReference);
    if (!row?.item) throw new Error('No security reference');
    const options = schemeOptions(row);
    expect([...options.keys()]).toEqual(['Public']);
    row.item.value = options.get('Public');
    expect(selectedScheme(row, options)).toBe('Public');
    expect(inspect().top.choiceIssue).toBeUndefined();
    const copied = structuredClone(children(sm)[0]);
    copied.idShort = 'DataService';
    sm.submodelElements?.push(copied);
    const other = inspect().all.find(
      (s) =>
        s.field.schemeReference && s.item && s.path.startsWith('submodels[0].submodelElements[1]')
    );
    expect(other?.choiceIssue).toBe('mismatch');
    const protocol = inspect().top.slots.find(
      (s) => s.field.element.idShort === 'InterfaceTemplateForMQTT'
    );
    if (!protocol?.field.element.supplementalSemanticIds) throw new Error('Missing binding');
    copied.supplementalSemanticIds?.push(protocol.field.element.supplementalSemanticIds[0]);
    expect(inspect().missing.find((s) => s.item === copied)?.protocolIssue).toBe(true);
    // Unknown protocols and vendor metadata are preserved, not reinterpreted
    // as one of the guided bindings just because the Interface IRI matches.
    copied.supplementalSemanticIds = [
      {
        type: 'ExternalReference',
        keys: [{ type: 'GlobalReference', value: 'urn:vendor:interface' }],
      },
    ];
    const custom = inspect();
    expect(custom.extra.map(({ item }) => item)).toContain(copied);
    expect(custom.top.choiceIssue).toBeUndefined();
    row.item.value = 'invalid';
    expect(selectedScheme(row, options)).toBe('');
  });

  it.each(['1.0.1', '1.1.2', '1.2.2'])(
    'keeps definition names independent of scheme types in %s',
    (version) => {
      const g = guide('02017@' + version);
      for (const name of ['basic_sc', 'basic_sc_01']) {
        const sm = instanceOf(g);
        const inspect = () => guideTree(g.plan.root, sm, 0);
        const builtin = inspect().all.find((s) => s.field.element.idShort === 'nosec_sc')!;
        const definition = ensureSlot(sm, builtin);
        definition.idShort = name;
        const mechanism = lookup(definition, 'scheme')!;
        mechanism.value = 'nosec';
        const tree = inspect();
        const entry = tree.all.find((s) => s.item === definition)!;
        expect(entry.field.element.idShort).toBe('nosec_sc');
        expect(tree.missing.some((s) => s.item === mechanism)).toBe(false);
        const ref = tree.all.find((s) => s.item && s.field.schemeReference)!;
        ref.item!.value = schemeOptions(ref).get(name);
        expect(selectedScheme(ref, schemeOptions(ref))).toBe(name);
        const basic = tree.all.find((s) => s.field.element.idShort === 'basic_sc')!;
        const other = ensureSlot(sm, basic);
        expect(other.idShort).not.toBe(name);
        expect(definition.idShort).toBe(name);
        mechanism.value = 'basic';
        expect(inspect().missing.some((s) => s.item === mechanism)).toBe(true);
      }
    }
  );

  it.each(['1.0.1', '1.1.2', '1.2.2'])(
    'resolves a renamed interface by protocol URI in %s',
    (version) => {
      const g = guide('02017@' + version);
      for (const name of ['InterfaceTemplateForMQTT', 'InterfaceTemplateForMQTT_01']) {
        const sm = instanceOf(g);
        const inspect = () => guideTree(g.plan.root, sm, 0);
        const builtin = inspect().all.find((s) => s.field.element.idShort === 'nosec_sc')!;
        ensureSlot(sm, builtin);
        const http = children(sm)[0];
        http.idShort = name;
        const tree = inspect();
        const match = tree.top.slots.find((s) => s.item === http)!;
        expect(match.field.element.idShort).toBe('InterfaceTemplateForHTTP');
        expect(match.protocolIssue).toBeUndefined();
        const ref = tree.all.find((s) => s.item && s.field.schemeReference)!;
        const target = schemeOptions(ref).get('nosec_sc')!;
        expect(target.keys[1].value).toBe(name);
        ref.item!.value = target;
        const mqtt = tree.top.slots.find(
          (s) => s.field.element.idShort === 'InterfaceTemplateForMQTT'
        )!;
        const other = ensureSlot(sm, mqtt);
        expect(other.idShort).not.toBe(name);
        expect(http.idShort).toBe(name);
        expect(inspect().top.slots.find((s) => s.item === other)?.field.element.idShort).toBe(
          'InterfaceTemplateForMQTT'
        );
        const extra = {
          referredSemanticId: {
            type: 'ExternalReference',
            keys: [{ type: 'GlobalReference', value: 'urn:example:expected-type' }],
          },
        };
        Object.assign(http.semanticId!, extra);
        Object.assign(http.supplementalSemanticIds![0], extra);
        expect(inspect().top.slots.find((s) => s.item === http)?.field.element.idShort).toBe(
          'InterfaceTemplateForHTTP'
        );
        http.supplementalSemanticIds!.push({ ...other.supplementalSemanticIds![0], ...extra });
        expect(inspect().missing.find((s) => s.item === http)?.protocolIssue).toBe(true);
        http.supplementalSemanticIds!.pop();
        const protocol = http.supplementalSemanticIds!.shift()!;
        Object.assign(http.supplementalSemanticIds![0], extra);
        expect(inspect().top.choiceIssue).toBe('unknown');
        http.supplementalSemanticIds!.push(protocol);
        expect(inspect().top.choiceIssue).toBeUndefined();
        delete http.semanticId;
        expect(inspect().top.choiceIssue).toBe('unknown');
      }
    }
  );

  it.each(['1.0.1', '1.1.2', '1.2.2'])('checks application-specific schemes in %s', (version) => {
    const g = guide('02017@' + version);
    const sm = instanceOf(g);
    const inspect = () => guideTree(g.plan.root, sm, 0);
    const builtin = inspect().all.find((s) => s.field.element.idShort === 'nosec_sc')!;
    const custom = ensureSlot(sm, builtin);
    const customName =
      version === '1.0.1' ? 'basic_sc' : version === '1.1.2' ? 'basic_sc_01' : 'WorkshopAccess';
    custom.idShort = customName;
    custom.semanticId!.keys[0].value = 'urn:example:workshop:scheme';
    const mechanism = lookup(custom, 'scheme')!;
    mechanism.value = 'workshop';
    const reference = () => inspect().all.find((s) => s.item && s.field.schemeReference)!;
    const definitions = () => inspect().all.find((s) => s.item && s.field.schemes)!;
    expect(definitions().choiceIssue).toBeUndefined();
    const ref = reference();
    ref.item!.value = schemeOptions(ref).get(customName);
    expect(selectedScheme(reference(), schemeOptions(reference()))).toBe(customName);
    const standard = ensureSlot(
      sm,
      inspect().all.find((s) => s.field.element.idShort === 'nosec_sc')!
    );
    lookup(standard, 'scheme')!.value = 'nosec';
    for (const invalid of [undefined, ' \ufeff', 'nosec']) {
      mechanism.value = invalid;
      expect(definitions().choiceIssue).toBe('unknown');
      expect(schemeOptions(reference()).has(customName)).toBe(false);
      expect(reference().choiceIssue).toBe('mismatch');
    }
    mechanism.value = 'workshop';
    expect(definitions().choiceIssue).toBeUndefined();
    delete mechanism.semanticId;
    expect(definitions().choiceIssue).toBe('unknown');
  });

  it('distinguishes the OPC UA and BACnet templates from MQTT in 02017 1.1.2', () => {
    const g = guide('02017@1.1.2');
    const bindings = new Map(
      g.plan.root.children?.map(({ element: e }) => [
        e.idShort,
        e.supplementalSemanticIds?.[0].keys[0].value,
      ])
    );
    expect(bindings.get('InterfaceTemplateForOPCUA')).toBe(
      'http://opcfoundation.org/UA/WoT-Binding/'
    );
    expect(bindings.get('InterfaceTemplateForBacnet')).toBe('http://www.w3.org/2022/bacnet');
    expect(bindings.get('InterfaceTemplateForMQTT')).toBe('http://www.w3.org/2011/mqtt');
  });

  it('checks CAN identifiers, pairs and the inclusive bounds', () => {
    const g = guide('02017@1.2.2');
    const sm = instanceOf(g);
    const check = () => guideTree(g.plan.root, sm, 0);
    const form = check().all.find((s) => s.field.canForm);
    if (!form) throw new Error('Missing CAN form');
    const href = form.slots.find((s) => s.field.canIdentifier);
    if (!href) throw new Error('Missing CAN identifier');
    const item = ensureSlot(sm, href);
    for (const value of ['0x0', 'can://0x1FFFFFFF', '0x00000000'])
      expect(outsideBounds(href.field, { ...item, value })).toBe(false);
    for (const value of ['0x20000000', '0xg', '0x100000000', '-1', '1.0'])
      expect(outsideBounds(href.field, { ...item, value })).toBe(true);
    function add(name: string) {
      const slot = check().all.find(
        (s) => s.parent?.field.canForm && s.field.element.idShort === name
      );
      if (!slot) throw new Error(name);
      return ensureSlot(sm, slot);
    }
    const issue = () => check().all.find((s) => s.field.canForm)?.choiceIssue;
    add('canv_offset').value = '0';
    expect(issue()).toBe('mismatch');
    const length = add('canv_length');
    expect(issue()).toBe('mismatch');
    length.value = '1.5';
    expect(check().missing.some((s) => s.item === length)).toBe(true);
    length.value = '64';
    expect(issue()).toBeUndefined();
    length.value = '65';
    expect(check().missing.some((s) => s.item === length)).toBe(true);
    add('canv_payloadMapping');
    expect(issue()).toBe('mismatch');
  });

  it('preserves an unknown AutomationML media type as absent and flags a conflicting type', () => {
    const g = guide('02075@1.0.2');
    const sm = instanceOf(g);
    const file = lookup(sm, 'AutomationMLData')!;
    file.value = 'https://example.org/station.aml';
    const invalid = () => guideTree(g.plan.root, sm, 0).missing.some((s) => s.item === file);
    expect(file.contentType).toBeUndefined();
    expect(invalid()).toBe(false);
    file.contentType = 'image/png';
    expect(invalid()).toBe(true);
    file.contentType = 'application/xml; charset=utf-8';
    expect(invalid()).toBe(false);
  });

  it('starts three blank calendar variables and accepts a custom fourth', () => {
    const g = guide('02067@1.0.2');
    const sm = instanceOf(g);
    const check = () => guideTree(g.plan.root, sm, 0);
    const names = check().all.filter((s) => s.field.element.idShort === 'variableName');
    const group = () => check().top.slots.find((s) => s.field.requiredNames);
    expect(names.map((s) => s.item?.value)).toEqual([undefined, undefined, undefined]);
    expect(group()?.missingNames).toEqual(['X_BREAK', 'X_PRODUCTION_DAY', 'X_MAINTENANCE']);
    ['X_MAINTENANCE', 'X_BREAK', 'X_PRODUCTION_DAY'].forEach((value, i) => {
      ensureSlot(sm, names[i]).value = value;
    });
    expect(group()?.choiceIssue).toBeUndefined();
    const list = group();
    if (!list?.item) throw new Error('Missing variable list');
    const next = addField(list.item, list.slots[0].field);
    const label = lookup(next, 'variableName');
    if (!label) throw new Error('Missing variable name');
    label.value = 'X_BREAK';
    expect(group()?.choiceIssue).toBe('duplicate');
    label.value = 'X_EVENING';
    expect(group()?.choiceIssue).toBeUndefined();
  });

  it('links only empty AutomationML relationships using current list indices', () => {
    const g = guide('02075@1.0.2');
    const sm = instanceOf(g);
    const group = lookup(sm, attributeList);
    if (!group) throw new Error('Missing attribute list');
    const rows = children(group);
    expect(rows).toHaveLength(21);
    rows.reverse();
    const host = '1a4c73db-b404-40d1-a142-897769c22d0d';
    const owner = {
      id: '2f4c73db-b404-40d1-a142-897769c22d0d',
      label: 'Connector',
      attributes: ['onOff', 'ArticleNumber', 'NominalVoltage'],
    };
    const changes = plantLinks(sm, host, owner, '2');
    expect(changes?.matches.map((m) => m.name)).toEqual([
      'NominalVoltage',
      'ArticleNumber',
      'onOff',
    ]);
    const item = changes?.matches[0].rel;
    if (!item) throw new Error('Expected three matches');
    const preserved = {
      type: 'ExternalReference',
      keys: [{ type: 'GlobalReference', value: 'urn:test:owner' }],
    };
    item.first = preserved;
    linkPlant(sm, host, owner, '2');
    expect(item.first).toEqual(preserved);
    expect(item.second).toBeUndefined();
    const article = lookup(rows[19], 'RelationBetweenPropertyAndAttribute');
    expect(article?.first?.keys[2].value).toBe('AML/' + owner.id + '.ArticleNumber');
    expect(article?.second?.keys.slice(-2)).toEqual([
      { type: 'SubmodelElementCollection', value: '19' },
      { type: 'Property', value: 'ArticleNumber' },
    ]);
    expect(plantLinks(sm, host, owner, '2')?.matches).toHaveLength(0);
    expect(plantLinks(sm, owner.id, owner, '2')).toBeUndefined();
    expect(plantLinks(sm, host, owner, '1')).toBeUndefined();
    const tree = guideTree(g.plan.root, sm, 0);
    expect(tree.extra).toEqual([]);
    expect(tree.all.find((s) => s.field.memberKey === 'onOff')?.item).toBe(rows[20]);
    rows[20].value = [...children(rows[20]), children(rows[0])[0]];
    expect(guideTree(g.plan.root, sm, 0).extra.some((s) => s.item === rows[20])).toBe(true);
  });
});

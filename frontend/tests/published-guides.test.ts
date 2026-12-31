// @vitest-environment node
import { afterEach, describe, expect, it, vi } from 'vitest';
import { getPlan, rejectedSourceGuide, upload } from '../src/studio/api';
import embedded from '../src/studio/embeddedSources.json';
import { bindings } from '../src/studio/guideBindings';
import { caption, ensureSlot, guideTree, previewValue, targetSlot } from '../src/studio/guideTree';
import {
  addField,
  children,
  codeOf,
  createDraft,
  instanceOf,
  setText,
  removeAt,
} from '../src/studio/model';
import pins from '../src/studio/guidePins.json';
import { bytes, guide, index, registry } from './publishedFixtures';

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
        { key: '02004@2.0.4' as const },
        { sha256: 'f'.repeat(64) },
        { planSha256: '0'.repeat(64) },
      ]) {
        const edited = { ...registry, [pin.key]: { ...index[pin.key], ...change } };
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
      const fetch = vi.fn<typeof globalThis.fetch>(
        async () => new Response(new Uint8Array(bytes(key)))
      );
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
      expect(codeOf(registry, sm)).toBe(key);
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
        .mockResolvedValueOnce(new Response(new Uint8Array(bytes(runs))))
    );
    const signal = new AbortController().signal;
    await expect(getPlan(index[runs], signal)).rejects.toThrow(/guide has changed/);
    await expect(getPlan(index[runs], signal)).resolves.toEqual(guide(runs).plan);
    expect(() => instanceOf(index[runs])).toThrow(/Load/);
  });
  it('recognizes Classic counters without regrouping or changing the submitted elements', () => {
    const selected = guide(runs);
    const { plan } = selected;
    const sm = instanceOf(selected);
    const first = children(sm)[0];
    first.idShort = 'Run__00__';
    const names = ['Run__01__', 'Run__100__', 'Run__1__', 'Run__001__', 'Run__00____01__', 'Run02'];
    const copies = names.map((idShort) => ({ ...structuredClone(first), idShort }));
    sm.submodelElements = [...copies, first];
    const before = structuredClone(sm);
    const tree = guideTree(plan.root, sm, 0);
    const runsFound = tree.all.filter((s) => s.field.element.idShort === 'Run__00__');
    expect(runsFound.map((row) => row.index)).toEqual([0, 1, 5, 6]);
    expect(runsFound.map((row) => row.item?.idShort)).toEqual([
      'Run__01__',
      'Run__100__',
      'Run02',
      'Run__00__',
    ]);
    for (const slot of runsFound) expect(ensureSlot(sm, slot)).toBe(slot.item);
    expect(sm).toEqual(before);
  });

  it('checks nested Classic counters under a plain collection name', () => {
    const selected = guide('02020@1.0.3');
    const { plan } = selected;
    const sm = instanceOf(selected);
    const extra = structuredClone(children(sm)[0]);
    extra.idShort = 'CapabilitySet__01__';
    const repeated = structuredClone(children(extra)[0]);
    repeated.idShort = 'CapabilityContainer__01__';
    repeated.value = [];
    extra.value = [...children(extra), repeated];
    sm.submodelElements = [...children(sm), extra];
    const before = structuredClone(sm);
    const tree = guideTree(plan.root, sm, 0);
    const slot = tree.all.find((s) => s.item === repeated);
    expect(slot?.index).toBe(1);
    expect(slot?.parent?.item).toBe(extra);
    expect(tree.missing.some((s) => s.parent === slot && s.field.element.idShort === 'Capability')).toBe(true);
    expect(sm).toEqual(before);
  });

  it('leaves list extensions separate from the named list and its own items', () => {
    const selected = guide('02047@1.0.3');
    const spec = selected.plan.root;
    const sm = instanceOf(selected);
    const names = ['SpecificDescriptions', 'SpecificDescriptions__01__', 'SpecificDescriptions_02'];
    sm.submodelElements = names.map((idShort) => ({ modelType: 'SubmodelElementList', idShort }));
    const index = spec.children?.findIndex((f) => f.element.idShort === names[0]) ?? -1;
    const { indices, unknown } = bindings(spec, sm);
    expect(indices[index]).toEqual([0, 2]);
    expect(unknown).toEqual([1]);
  });

  it('keeps both PCN source addresses in their original rows without adding duplicates', () => {
    const selected = guide('02036@1.0.1');
    const { plan } = selected;
    const sm = instanceOf(selected);
    const records = plan.root.children!.find((f) => f.element.idShort === 'Records')!;
    const record = addField(addField(sm, records), records.children![0]);
    const manufacturer = children(record).find((row) => row.idShort === 'Manufacturer')!;
    const check = () => guideTree(plan.root, sm, 0);
    const original = children(manufacturer).filter((row) =>
      row.idShort?.startsWith('PhysicalAddress')
    );
    expect(original.map((row) => row.idShort)).toEqual(['PhysicalAddress0', 'PhysicalAddress1']);
    original.forEach((row, i) => {
      row.idShort = 'PhysicalAddress__' + i + '__';
    });
    children(manufacturer).reverse();
    const before = structuredClone(sm);
    const tree = check();
    for (const [i, row] of original.entries()) {
      const field = tree.all.find((s) => s.field.element.idShort === 'PhysicalAddress' + i)!;
      expect(field.item).toBe(row);
      expect(field.index).toBe(children(manufacturer).indexOf(row));
      expect(ensureSlot(sm, field)).toBe(row);
      expect(tree.missing).not.toContain(field);
    }
    expect(sm).toEqual(before);
    const spec = tree.all.find((s) => s.item === manufacturer)!.field;
    expect(bindings(spec, manufacturer).unknown).toEqual([]);
    const unrelated = structuredClone(spec);
    unrelated.element.semanticId!.keys[0].value = 'urn:example:different-manufacturer';
    expect(bindings(unrelated, manufacturer).unknown).toHaveLength(2);
    original[1].idShort = 'PhysicalAddress__2__';
    expect(check().extra.some((entry) => entry.item === original[1])).toBe(true);
    const missing = check().missing.map((slot) => slot.field.element.idShort);
    expect(missing).toContain('PhysicalAddress1');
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

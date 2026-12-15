// @vitest-environment node
import { readFileSync } from 'node:fs';
import { gunzipSync } from 'node:zlib';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { getPlan } from '../src/studio/api';
import { caption, ensureSlot, guideTree, previewValue, targetSlot } from '../src/studio/guideTree';
import { addField, children, codeOf, createDraft, instanceOf, setText } from '../src/studio/model';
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
      for (const slot of tree.all) ensureSlot(sm, slot);
      const full = guideTree(plan.root, sm, 0);
      expect(full.all.every((s) => !!s.item)).toBe(true);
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

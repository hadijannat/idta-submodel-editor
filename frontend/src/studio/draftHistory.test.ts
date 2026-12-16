import { describe, expect, it } from 'vitest';
import { modelLimit } from './modelSize';
import { editDraft, emptyHistory, moveEdit, remember, stamp } from './draftHistory';
import { lookup, nameplate, subRef } from './model';
import type { Draft } from './types';

function pump(): Draft {
  return {
    id: 'pump',
    rev: 1,
    updated: 1,
    label: 'P-403',
    buyer: null,
    target: '3.1',
    format: 'aasx-json',
    history: [{ action: 'Opened', at: 1 }],
    environment: {
      assetAdministrationShells: [
        {
          id: 'shell',
          modelType: 'AssetAdministrationShell',
          assetInformation: { assetKind: 'Instance' },
        },
      ],
      submodels: [
        {
          id: 'nameplate',
          modelType: 'Submodel',
          semanticId: subRef('https://admin-shell.io/idta/cds/nameplate/4'),
          submodelElements: [{ idShort: 'SerialNumber', modelType: 'Property', value: '403' }],
        },
      ],
      conceptDescriptions: [{ id: 'concept', modelType: 'ConceptDescription' }],
    },
    files: [
      {
        path: '/label.pdf',
        sha256: 'abc',
        role: 'file',
        data: 'AA==',
        size: 1,
        media: 'application/pdf',
      },
    ],
    citations: [
      { key: 'SerialNumber', text: 'unit', value: '403', file: 'label.pdf', sha256: 'abc' },
    ],
  };
}

describe('draft history', () => {
  it('only removes a source citation from the changed copy and restores it on undo', () => {
    const original = pump();
    const before = structuredClone(original);
    const changed = editDraft(original, (d) => {
      lookup(nameplate(d), 'SerialNumber')!.value = '404';
      d.environment.assetAdministrationShells![0].id = 'replacement';
      d.files.push({ ...d.files[0], path: '/photo.jpg' });
    })!;
    expect(original).toEqual(before);
    expect(changed.files[0]).toBe(original.files[0]);
    expect(changed.environment.conceptDescriptions).toBe(original.environment.conceptDescriptions);
    expect(changed.citations).toEqual([]);
    const current = stamp(changed, 'Edit serial', 15);
    const undo = moveEdit(remember(emptyHistory, original), current, 'undo')!;
    const restored = stamp(undo.next, 'Undid edit', 35);
    expect(restored.citations).toEqual(original.citations);
    expect(restored.files).toEqual(original.files);
    expect(restored.environment).toEqual(original.environment);
    expect(restored.rev).toBe(3);
    const redo = moveEdit(undo.history, restored, 'redo')!;
    const result = stamp(redo.next, 'Redid edit', 55);
    expect(result.citations).toEqual([]);
    expect(result.files).toHaveLength(2);
    expect(result.environment).toEqual(changed.environment);
    expect(result.rev).toBe(4);
    expect(result.history.map((item) => item.action)).toEqual([
      'Opened',
      'Edit serial',
      'Undid edit',
      'Redid edit',
    ]);
  });

  it('isolates nested extensions and inline files while preserving shared references', () => {
    const draft = pump();
    const sub = draft.environment.submodels![0];
    const payload = 'QUJD'.repeat(65_536);
    sub.submodelElements!.push({ modelType: 'Blob', value: payload, contentType: 'text/plain' });
    const details = { labels: [{ language: 'de', text: 'Pumpe' }], other: null };
    const extension = { first: details, second: details, ['__proto__']: { label: 'data' } };
    sub.extra = extension;
    const next = editDraft(draft, (d) => {
      const editable = d.environment.submodels![0];
      const extra = editable.extra as typeof extension;
      extra.first.labels[0].text = 'Pumpe 403';
      expect(extra.second.labels[0].text).toBe('Pumpe 403');
      expect(extra.first.other).toBeNull();
      expect(Object.getPrototypeOf(extra)).toBe(Object.prototype);
      expect(Object.keys(extra)).toContain('__proto__');
      editable.submodelElements![1].value = 'REVG';
    })!;
    expect(details.labels[0].text).toBe('Pumpe');
    expect(sub.submodelElements![1].value).toBe(payload);
    expect(next.environment.submodels![0].submodelElements![1].value).toBe('REVG');
  });

  it('keeps 30 edits, discards the redo branch after a new edit and isolates products', () => {
    let history = emptyHistory;
    let draft = pump();
    for (let i = 1; i <= 38; i++) {
      history = remember(history, draft);
      draft = stamp({ ...draft, label: String(i) }, 'Label', i + 1);
    }
    expect(history.back).toHaveLength(30);
    expect(history.back[0].label).toBe('8');
    expect(moveEdit(history, { ...draft, id: 'motor' }, 'undo')).toBeUndefined();
    expect(moveEdit(history, draft, 'redo')).toBeUndefined();
    const undo = moveEdit(history, draft, 'undo')!;
    expect(undo.next.label).toBe('37');
    expect(undo.history.forward).toEqual([draft]);
    const branch = remember(undo.history, undo.next);
    expect(moveEdit(branch, draft, 'redo')).toBeUndefined();
    expect(emptyHistory).toEqual({ back: [], forward: [] });
  });

  it('groups keystrokes up to the exact time boundary and bounds the saved activity log', () => {
    const first = stamp(pump(), 'Label', 100);
    const second = stamp(first, 'Label', 3099);
    expect(second.history).toEqual([
      { action: 'Opened', at: 1 },
      { action: 'Label', at: 3099 },
    ]);
    expect(second.rev).toBe(first.rev + 1);
    let next = stamp(second, 'Label', 6099);
    expect(next.history).toHaveLength(3);
    for (let i = 0; i < 151; i++) next = stamp(next, String(i), 6100 + i);
    expect(next.history).toHaveLength(150);
    expect(next.history[0].action).toBe('1');
    expect(next.updated).toBe(6250);
  });

  it('leaves the model unchanged when an edit throws or exceeds the UTF-8 limit', () => {
    const original = pump();
    const before = structuredClone(original);
    expect(() =>
      editDraft(original, (d) => {
        d.environment.submodels!.splice(0);
        d.files.pop();
        throw new Error('Rejected');
      })
    ).toThrow('Rejected');
    const tooLarge = 'ü'.repeat(modelLimit / 2);
    expect(
      editDraft(original, (d) => {
        d.environment.submodels![0].id = tooLarge;
      })
    ).toBeUndefined();
    expect(original).toEqual(before);
    original.environment.submodels![0].id = tooLarge + 'longer';
    const smaller = editDraft(original, (d) => {
      d.environment.submodels![0].id = tooLarge;
    });
    expect(smaller).toBeDefined();
    expect(original.environment.submodels![0].id.length).toBe(tooLarge.length + 6);
  });
});

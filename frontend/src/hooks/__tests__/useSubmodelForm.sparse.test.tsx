// SPDX-License-Identifier: MPL-2.0
import { act, cleanup, fireEvent, render, renderHook, screen } from '@testing-library/react';
import { FormProvider } from 'react-hook-form';
import { afterEach, describe, expect, it } from 'vitest';
import { PropertyField } from '../../components/AASRenderer/PropertyField';
import type { ElementFormData, SubmodelFormData } from '../../types/aas-elements';
import type { SubmodelUISchema, UIElementSchema } from '../../types/ui-schema';
import { useSubmodelForm } from '../useSubmodelForm';

afterEach(cleanup);

const flag: UIElementSchema = {
  idShort: 'Allowed', modelType: 'Property', cardinality: '[0..1]',
  description: null, semanticId: null, semanticLabel: null, category: null, qualifiers: [],
  inputType: 'checkbox', valueType: 'xs:boolean', value: null,
};
const documents: UIElementSchema = {
  ...flag, modelType: 'SubmodelElementList', idShort: 'Documents',
  items: [
    { ...flag, idShort: 'File1', modelType: 'File', value: '/first.pdf', contentType: 'application/pdf' },
    { ...flag, idShort: 'File2', modelType: 'File', value: '/second.pdf', contentType: 'application/pdf' },
  ],
};
const group: UIElementSchema = {
  ...flag, idShort: 'Group', modelType: 'SubmodelElementCollection', elements: [documents, flag],
};
const nested: UIElementSchema = {
  ...documents, idShort: 'Collections', items: [group, { ...group, elements: [
    { ...documents, items: documents.items?.slice(1) },
  ] }],
};
const template: SubmodelUISchema = {
  idShort: 'Sparse', submodelId: 'urn:test:sparse', kind: 'Template',
  semanticId: null, description: null, administration: null, supplementaryFiles: [],
  elements: [documents, group, { ...group, idShort: 'Asset', modelType: 'Entity', statements: [group] }, nested, flag],
};
function restore(elements: SubmodelFormData['elements']) {
  const { result } = renderHook(() => useSubmodelForm({ initialSchema: template }));
  const submitted = { elements, metadata: { idShort: 'KeepMe' } };
  const snapshot = JSON.stringify(submitted);
  act(() => result.current.activateRevision({ ...template }, submitted));
  expect(JSON.stringify(submitted)).toBe(snapshot);
  const output = result.current.form.getValues();
  expect(output.metadata?.idShort).toBe('KeepMe');
  return output.elements;
}
const names = (entry?: ElementFormData) => entry?.items?.map(row => [row.sourceItem, row.value]);

describe('Restore the original rows only when a draft omits the list', () => {
  it('restores nested lists in collections and entities while preserving other edits', () => {
    const values = restore({ Group: { elements: { Allowed: { value: false } } } });
    const expected = [[0, '/first.pdf'], [1, '/second.pdf']];
    expect(names(values.Documents)).toEqual(expected);
    expect(names(values.Group.elements?.Documents)).toEqual(expected);
    expect(names(values.Asset.statements?.Group.elements?.Documents)).toEqual(expected);
    expect(values.Group.elements?.Allowed.value).toBe(false);
  });

  it('respects explicit clear, order, additional rows and field values', () => {
    const items = [{ sourceItem: 1 as const, value: '' }, { sourceItem: 'new' as const, value: '/new.pdf' }];
    const values = restore({
      Documents: { items: [] },
      Group: { elements: { Documents: { items } }, occurrences: [{ elements: {} }] },
    });
    expect(values.Documents.items).toEqual([]);
    expect(values.Group.elements?.Documents.items).toEqual(items);
    expect(values.Group.occurrences).toEqual([{ elements: {} }]);
  });

  it('follows original positions after reordering and never copies a template into a new row', () => {
    const rows = restore({ Collections: { items: [
      { sourceItem: 1 }, { sourceItem: 'new', elements: {} }, { sourceItem: 0 },
    ] } }).Collections.items!;
    expect(names(rows[0].elements?.Documents)).toEqual([[0, '/second.pdf']]);
    expect(rows[1]).toEqual({ sourceItem: 'new', elements: {} });
    expect(names(rows[2].elements?.Documents)).toEqual([[0, '/first.pdf'], [1, '/second.pdf']]);
  });
});

let editor: ReturnType<typeof useSubmodelForm>;
const onlyFlag = { ...template, elements: [flag] };
function BooleanForm({ source = onlyFlag }: { source?: SubmodelUISchema }) {
  editor = useSubmodelForm({ initialSchema: source });
  return (
    <FormProvider {...editor.form}>
      <PropertyField schema={source.elements[0]} path="elements.Allowed.value" label="Allowed"
        required={source.elements[0].cardinality === '[1]'} />
    </FormProvider>
  );
}

describe('An absent boolean does not make an assertion', () => {
  it('keeps unspecified, true, false and explicit clear distinct after a sparse restore', async () => {
    render(<BooleanForm />);
    act(() => editor.activateRevision({ ...onlyFlag }, { elements: {} }));
    const field = screen.getByRole('combobox', { name: /Allowed/ });
    expect(field).toHaveValue('');
    expect(editor.form.getValues('elements.Allowed.value')).not.toBe(false);
    for (const [choice, saved] of [['true', true], ['false', false], ['', '']] as const) {
      fireEvent.change(field, { target: { value: choice } });
      expect(editor.form.getValues('elements.Allowed.value')).toBe(saved);
      await act(async () => { expect(await editor.form.trigger('elements.Allowed.value')).toBe(true); });
    }
  });

  it.each([[true, 'true'], [false, 'false'], ['true', 'true'], ['false', 'false'], ['1', 'true'], ['0', 'false']] as const)(
    'shows a saved value of %s without rewriting it', (saved, choice) => {
      render(<BooleanForm />);
      act(() => editor.activateRevision({ ...onlyFlag }, { elements: { Allowed: { value: saved } } }));
      expect(screen.getByRole('combobox', { name: /Allowed/ })).toHaveValue(choice);
      expect(editor.form.getValues('elements.Allowed.value')).toBe(saved);
    }
  );

  it('requires an answer on a required field and accepts a deliberate false', async () => {
    render(<BooleanForm source={{ ...onlyFlag, elements: [{ ...flag, cardinality: '[1]' }] }} />);
    await act(async () => { expect(await editor.form.trigger('elements.Allowed.value')).toBe(false); });
    fireEvent.change(screen.getByRole('combobox', { name: /Allowed/ }), { target: { value: 'false' } });
    await act(async () => { expect(await editor.form.trigger('elements.Allowed.value')).toBe(true); });
  });
});

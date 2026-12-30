// SPDX-License-Identifier: MPL-2.0
import { act, cleanup, fireEvent, render, renderHook, screen } from '@testing-library/react';
import { FormProvider } from 'react-hook-form';
import { afterEach, describe, expect, it } from 'vitest';
import ElementOccurrences from '../../components/AASRenderer/ElementOccurrences';
import ListField from '../../components/AASRenderer/ListField';
import { getListItemBounds, normalizeCardinality, type ElementFormData } from '../../types/aas-elements';
import type { SubmodelUISchema, UIElementSchema } from '../../types/ui-schema';
import { computeCompletion } from '../../utils/completion';
import { useSubmodelForm } from '../useSubmodelForm';

afterEach(cleanup);

const link: UIElementSchema = {
  idShort: 'Part', modelType: 'RelationshipElement', cardinality: 'TwoToMany',
  description: null, semanticId: null, semanticLabel: null, category: null,
  qualifiers: [], repeatable: true,
};
const axis: UIElementSchema = {
  ...link, idShort: 'X', modelType: 'Property', cardinality: '[1]',
  repeatable: false, valueType: 'xs:double',
};
const triple: UIElementSchema = {
  ...axis, idShort: 'Vector', modelType: 'SubmodelElementCollection',
  cardinality: 'Three', elements: [axis],
};
const vectors: UIElementSchema = {
  ...axis, idShort: 'Vectors', modelType: 'SubmodelElementList',
  cardinality: '[0..1]', itemTemplate: triple, items: [triple],
};
const part = (n: number) => ({ first: 'urn:a', second: 'urn:b:' + n });
const row = (n: number) => ({ elements: { X: { value: n } } });

function edit(item: UIElementSchema, data: ElementFormData) {
  const schema: SubmodelUISchema = {
    idShort: 'Example', submodelId: 'urn:demo:items', kind: 'Template', elements: [item],
    semanticId: null, description: null, administration: null, supplementaryFiles: [],
  };
  const { result } = renderHook(() => useSubmodelForm({ initialSchema: schema }));
  const { form } = result.current;
  act(() => form.setValue('elements', { [item.idShort]: data }));
  const verify = async (expected: boolean) => {
    await act(async () => { expect(await form.trigger()).toBe(expected); });
  };
  return { form, verify, completion: () => computeCompletion(schema, form.getValues()) };
}

describe('published bounds', () => {
  it('distinguishes the item bounds from presence of a list', () => {
    expect(normalizeCardinality('TwoToMany')).toBe('[2..*]');
    expect(normalizeCardinality('Three')).toBe('[3]');
    expect(getListItemBounds(vectors)).toEqual({ min: 0, max: 3 });
    expect(getListItemBounds({ ...vectors, cardinality: '[1]' })).toEqual({ min: 3, max: 3 });
  });

  it.each(['[2..*]', 'TwoToMany'])('requires the second relationship for %s', async cardinality => {
    const { verify, completion } = edit({ ...link, cardinality }, part(1));
    await verify(false);
    expect(completion()).toEqual({ required: 2, completed: 1 });
  });

  it('reports both endpoints as one completed relationship for each occurrence', async () => {
    const { verify, completion } = edit(link, { ...part(1), occurrences: [part(2), part(3)] });
    await verify(true);
    expect(completion()).toEqual({ required: 3, completed: 3 });
  });

  it('keeps an incomplete additional relationship visible', async () => {
    const { verify, completion } = edit(link, { ...part(1), occurrences: [{ first: 'urn:a' }] });
    await verify(false);
    expect(completion()).toEqual({ required: 2, completed: 1 });
  });

  it('enforces the upper bound when a saved draft bypasses the Add button', async () => {
    const item = { ...link, cardinality: '[2..3]' };
    const { verify } = edit(item, { ...part(1), occurrences: [part(2), part(3), part(4)] });
    await verify(false);
  });

  it.each([0, 1, 2, 3, 4])('checks an optional vector list with %i rows', async count => {
    const { verify, completion } = edit(vectors, { items: Array.from({ length: count }, (_, n) => row(n)) });
    await verify(count === 0 || count === 3);
    const { required, completed } = completion();
    if (count === 0 || count === 3) expect(completed).toBe(required);
    else expect(completed).toBeLessThan(required);
  });

  it('explains how to finish the second link and updates on removal', () => {
    const { form } = edit(link, part(1));
    render(<FormProvider {...form}>
      <ElementOccurrences schema={link} path="elements.Part" renderOccurrence={() => null} />
    </FormProvider>);
    expect(screen.getByText('Add 1 more entry to reach the minimum of 2.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /Add another/ }));
    expect(screen.queryByText(/minimum of 2/)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /Remove/ }));
    expect(screen.getByText(/minimum of 2/)).toBeTruthy();
  });

  it('permits clearing an optional vector list and explains the required row count', async () => {
    const { form, verify } = edit(vectors, { items: [row(0)] });
    render(<FormProvider {...form}>
      <ListField schema={vectors} path="elements.Vectors" depth={0} renderItem={() => null} />
    </FormProvider>);
    expect(screen.getByText('Supply 3 items or clear this list.')).toBeTruthy();
    const remove = screen.getByRole('button', { name: /Remove/i });
    fireEvent.click(remove);
    await verify(true);
    expect(screen.queryByText('Supply 3 items or clear this list.')).toBeNull();
  });
});

// SPDX-License-Identifier: MPL-2.0
import { act, cleanup, render, renderHook, screen } from '@testing-library/react';
import { FormProvider } from 'react-hook-form';
import { afterEach, describe, expect, it } from 'vitest';
import CollectionField from '../../components/AASRenderer/CollectionField';
import { AlternativeSummary } from '../../components/AASRenderer/AlternativeSummary';
import { FieldGuidance } from '../../components/AASRenderer/FieldGuidance';
import type { ElementFormData } from '../../types/aas-elements';
import type { SubmodelUISchema, UIElementSchema } from '../../types/ui-schema';
import { computeCompletion } from '../../utils/completion';
import { useSubmodelForm } from '../useSubmodelForm';

afterEach(cleanup);

const length: UIElementSchema = {
  idShort: 'Length', modelType: 'Property', cardinality: '[1]',
  description: null, semanticId: 'urn:test:length', semanticLabel: null, category: null,
  qualifiers: [], valueType: 'xs:double', value: null,
};
const branch = (idShort: string): UIElementSchema => ({
  ...length, idShort, modelType: 'SubmodelElementCollection', cardinality: '[0..1]',
  elements: [length, { ...length, idShort: 'Width' }], eitherOr: 'Shape',
});
const group: UIElementSchema = {
  ...length, idShort: 'Specification', modelType: 'SubmodelElementCollection',
  elements: [branch('Tube'), branch('Sheet')],
};
const template: SubmodelUISchema = {
  idShort: 'Example', submodelId: 'urn:test:shape', kind: 'Template', elements: [group],
  semanticId: null, description: null, administration: null, supplementaryFiles: [],
};
const shape = (size: number | string, width: number | string = size) => ({
  elements: { Length: { value: size }, Width: { value: width } },
});

function fill(schema = template) {
  const { result } = renderHook(() => useSubmodelForm({ initialSchema: schema }));
  const { form } = result.current;
  const set = (values: Record<string, ElementFormData>) => act(() => {
    form.setValue('elements', values);
  });
  const verify = async (expected: boolean) => {
    await act(async () => { expect(await form.trigger()).toBe(expected); });
  };
  return { form, set, verify, completion: () => computeCompletion(schema, form.getValues()) };
}

describe('exclusive sibling alternatives', () => {
  it('counts an empty group once and ignores default semantic references', async () => {
    const { completion, verify } = fill();
    expect(completion()).toEqual({ required: 1, completed: 0 });
    await verify(false);
  });

  it('requires only the active children and retains explicit clears', async () => {
    const { form, completion, set, verify } = fill();
    set({ Specification: { elements: { Tube: shape(0), Sheet: shape('') } } });
    expect(completion()).toEqual({ required: 3, completed: 3 });
    await verify(true);
    let retained: unknown;
    await act(async () => form.handleSubmit(data => {
      retained = data.elements.Specification.elements?.Sheet;
    })());
    expect(retained).toEqual(shape(''));
    set({ Specification: { elements: { Sheet: shape(4) } } });
    await verify(true);
  });

  it('keeps a blank dimension incomplete instead of coercing it to a zero', async () => {
    const { set, verify, completion } = fill();
    set({ Specification: { elements: { Tube: shape(2, ''), Sheet: shape('') } } });
    expect(completion()).toEqual({ required: 3, completed: 2 });
    await verify(false);
  });

  it('shows both conflicting shapes and preserves both until a user clears one', async () => {
    const { form, set, verify, completion } = fill();
    render(
      <FormProvider {...form}>
        <CollectionField path="elements.Specification" schema={group} depth={0}>
          <div>Controls</div>
        </CollectionField>
      </FormProvider>
    );
    expect(screen.getByRole('status')).toHaveTextContent('Choose exactly one');
    const choices = { Tube: shape(2), Sheet: shape(3) };
    set({ Specification: { elements: choices } });
    expect(screen.getByRole('status')).toHaveTextContent('Conflicting entries');
    expect(screen.getByRole('status')).toHaveTextContent('In use · Tube');
    expect(screen.getByRole('status')).toHaveTextContent('In use · Sheet');
    expect(completion()).toEqual({ required: 1, completed: 0 });
    await verify(false);
    expect(form.getValues().elements.Specification.elements).toEqual(choices);
    set({ Specification: { elements: { ...choices, Tube: shape('') } } });
    expect(screen.getByRole('status')).toHaveTextContent('One alternative in use');
    expect(screen.getByRole('status')).not.toHaveTextContent('In use · Tube');
    await verify(true);
  });

  it('treats false and numeric zero as answers even for optional root properties', async () => {
    const schema = {
      ...template,
      elements: [
        { ...length, idShort: 'Flag', cardinality: '[0..1]', valueType: 'xs:boolean', eitherOr: 'Key' },
        { ...length, idShort: 'Count', cardinality: '[0..1]', eitherOr: 'Key' },
      ],
    } satisfies SubmodelUISchema;
    const { set, verify, completion } = fill(schema);
    await verify(false);
    set({ Flag: { value: false }, Count: { value: '' } });
    expect(completion()).toEqual({ required: 1, completed: 1 });
    await verify(true);
    set({ Flag: { value: false }, Count: { value: 0 } });
    await verify(false);
    set({ Count: { value: 0 } });
    await verify(true);
  });

  it('scopes names to each holder and rejects repeated use of a choice', async () => {
    const other = { ...group, idShort: 'Other' };
    const { set, verify } = fill({ ...template, elements: [group, other] });
    const data = {
      Specification: { elements: { Tube: shape(3) } },
      Other: { elements: { Sheet: shape(1) } },
    };
    set(data);
    await verify(true);
    set({ ...data, Other: { elements: { Sheet: { ...shape(1), occurrences: [shape(2)] } } } });
    await verify(false);
  });

  it('does not turn a single optional qualifier into a new requirement', async () => {
    const { completion, verify } = fill({
      ...template, elements: [{ ...length, cardinality: '[0..1]', eitherOr: 'Single' }],
    });
    expect(completion()).toEqual({ required: 0, completed: 0 });
    await verify(true);
  });
});

describe('guidance outside a collection', () => {
  it('identifies a lone qualifier without asking for a nonexistent choice', async () => {
    const only = { ...length, cardinality: '[0..1]', eitherOr: 'Width' };
    const schema = { ...template, elements: [only] };
    const { form, verify } = fill(schema);
    render(<FormProvider {...form}>
      <FieldGuidance schema={only} />
      <AlternativeSummary siblings={schema.elements} path="elements" />
    </FormProvider>);
    expect(screen.getByText('Alternative group “Width”')).toBeInTheDocument();
    expect(screen.queryByRole('status')).toBeNull();
    await verify(true);
  });

  it('announces root-level conflicts without editing the data', () => {
    const schema = { ...template, elements: [branch('Sheet'), branch('Profile')] };
    const { form, set } = fill(schema);
    render(<FormProvider {...form}>
      <AlternativeSummary siblings={schema.elements} path="elements" />
    </FormProvider>);
    expect(screen.getByRole('status')).toHaveTextContent('Choose exactly one alternative');
    set({ Profile: shape(0) });
    expect(screen.getByRole('status')).toHaveTextContent('In use · Profile');
    const both = { Profile: shape(0), Sheet: shape(1) };
    set(both);
    expect(screen.getByRole('status')).toHaveTextContent('Conflicting entries');
    expect(form.getValues('elements')).toEqual(both);
  });
});

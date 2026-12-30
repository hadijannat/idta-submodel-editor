// SPDX-License-Identifier: MPL-2.0
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { FormProvider, useForm } from 'react-hook-form';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ElementFormData } from '../../../types/aas-elements';
import type { UIElementSchema } from '../../../types/ui-schema';
import { createDefaultItem } from '../elementDefaults';
import AASRenderer from '../index';

vi.mock('../../semantic/SemanticLookupModal', () => ({ default: () => null }));
vi.mock('../../semantic/SemanticChip', () => ({ default: () => null }));

afterEach(cleanup);

const base: UIElementSchema = {
  idShort: 'Handling',
  modelType: 'Capability',
  semanticId: 'urn:test:handling',
  semanticLabel: null,
  description: { it: 'Definition from the dictionary' },
  qualifiers: [],
  cardinality: '[1]',
  category: null,
  capabilityMetadata: {
    displayName: { de: 'Greifen', FR: 'Prise' },
    description: { fr: 'Saisir une pièce' },
  },
};
const event: UIElementSchema = {
  ...base,
  idShort: 'Signal',
  modelType: 'BasicEventElement',
  capabilityMetadata: null,
  direction: 'output',
  state: 'off',
  messageTopic: 'line/a',
  minInterval: 'PT1S',
  maxInterval: 'PT30S',
  observed: 'Meter',
  eventReferencePaths: { observed: ['urn:example:machine', 'Line', 'Meter'] },
  lastUpdate: '2025-01-01T00:00:00Z',
  messageBroker: 'urn:example:broker',
};

function setup(schema = base, defaults: ElementFormData = {}) {
  const saved = vi.fn();
  function Harness() {
    const form = useForm({ defaultValues: { elements: { Here: defaults } } });
    return (
      <FormProvider {...form}>
        <AASRenderer path="elements.Here" schema={schema} />
        <button type="button" onClick={() => saved(form.getValues().elements.Here)}>
          Save
        </button>
        <button type="button" onClick={() => form.reset()}>
          Reset
        </button>
      </FormProvider>
    );
  }
  render(<Harness />);
  return () => {
    fireEvent.click(screen.getByText('Save'));
    return saved.mock.calls[saved.mock.calls.length - 1][0] as ElementFormData;
  };
}

function fill(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label, { exact: false }), { target: { value } });
}

describe('Classic declarations', () => {
  it('keeps element texts distinct from the concept and sends only edited languages', () => {
    const save = setup();
    expect(screen.getByDisplayValue('Prise')).toHaveAttribute('lang', 'FR');
    expect(screen.getByDisplayValue('Saisir une pièce')).toBeInTheDocument();
    expect(screen.queryByDisplayValue('Definition from the dictionary')).toBeNull();
    fill('Display name (de)', 'Heben');
    fill('Description (FR)', 'Lever une pièce');
    expect(save().capability).toEqual({
      displayName: { de: 'Heben' },
      description: { fr: 'Lever une pièce' },
    });
    fill('Display name (de)', 'Greifen');
    fill('Description (FR)', '');
    expect(screen.getByText('Removed on export')).toBeInTheDocument();
    expect(save().capability).toEqual({ description: { fr: '' } });
  });

  it('adds a regional translation without altering other languages', () => {
    const save = setup();
    fill('Add a language', 'pt-BR');
    fireEvent.keyDown(screen.getByLabelText('Add a language'), { key: 'Enter' });
    fill('Display name (pt-BR)', 'Levantar');
    expect(save().capability).toEqual({ displayName: { 'pt-BR': 'Levantar' } });
    fill('Add a language', 'pt-br');
    fireEvent.click(screen.getByText('Add language'));
    expect(screen.getByRole('alert')).toHaveTextContent('already shown');
    fill('Add a language', 'bad.tag');
    fireEvent.click(screen.getByText('Add language'));
    expect(screen.getByRole('alert')).toHaveTextContent('language tag');
    expect(save().capability).toEqual({ displayName: { 'pt-BR': 'Levantar' } });
  });

  it('restores a saved language and an explicit deletion after reload', () => {
    const save = setup(base, { capability: { displayName: { FR: '', es: 'Elevar' } } });
    expect(screen.getByDisplayValue('Elevar')).toBeInTheDocument();
    expect(screen.queryByDisplayValue('Prise')).toBeNull();
    fill('Display name (es)', 'Tomar');
    fireEvent.click(screen.getByText('Reset'));
    expect(save().capability?.displayName).toEqual({ FR: '', es: 'Elevar' });
  });

  it('shows full event paths and requires an explicit clear before dropping a maximum', () => {
    const save = setup(event);
    expect(screen.getByText('urn:example:machine › Line › Meter')).toBeInTheDocument();
    expect(screen.getByText('urn:example:broker')).toBeInTheDocument();
    expect(screen.getByText('2025-01-01T00:00:00Z')).toBeInTheDocument();
    fill('Direction', 'input');
    expect(screen.getByRole('alert')).toHaveTextContent('Clear the maximum');
    expect(screen.getByDisplayValue('PT30S')).toBeEnabled();
    expect(save().event).toEqual({ direction: 'input' });
    fill('Maximum interval', '');
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.getByLabelText('Maximum interval')).toBeDisabled();
    fill('Event state', 'on');
    fill('Message topic', 'drive/speed');
    fill('Minimum interval', 'PT5S');
    expect(save().event).toEqual({
      direction: 'input',
      state: 'on',
      maxInterval: '',
      minInterval: 'PT5S',
      messageTopic: 'drive/speed',
    });
    fireEvent.click(screen.getByText('Reset'));
    expect(screen.getByDisplayValue('PT30S')).toBeEnabled();
    expect(save().event).toEqual({});
  });

  it.each([base, event])('respects read-only $modelType declarations', (shape) => {
    const save = setup({ ...shape, readOnly: true });
    expect(screen.getByText('This template is read-only here.')).toBeVisible();
    for (const control of [
      ...screen.queryAllByRole('combobox'),
      ...screen.queryAllByRole('textbox'),
    ]) {
      expect(control).toBeDisabled();
    }
    expect(screen.queryByText('Add language')).toBeNull();
    expect(save()).toEqual(shape.modelType === 'Capability' ? { capability: {} } : { event: {} });
  });

  it.each([base, event])('adds a fresh $modelType without a placeholder scalar', (shape) => {
    expect(createDefaultItem(shape)).toEqual({
      semanticId: shape.semanticId,
      valueId: null,
      semanticIdListElement: null,
    });
  });
});


describe('read-only operations', () => {
  const operation: UIElementSchema = {
    ...base,
    idShort: 'Read',
    modelType: 'Operation',
    inputVariables: [
      { ...base, idShort: 'Window', modelType: 'Range', valueType: 'xs:dateTime' },
      { ...base, idShort: 'Method', modelType: 'Property', valueType: 'xs:string' },
    ],
    outputVariables: [{ ...base, idShort: 'Result', modelType: 'SubmodelElementCollection' }],
    inoutputVariables: [{ ...base, idShort: 'Next', modelType: 'Property', valueType: 'xs:boolean' }],
  };

  it('shows each variable in its direction and keeps the submission untouched', () => {
    const save = setup(operation);
    const input = screen.getByRole('list', { name: 'Inputs for Read' });
    expect(within(input).getAllByRole('listitem').map((item) => item.textContent)).toEqual([
      'Window · Range · xs:dateTime',
      'Method · Property · xs:string',
    ]);
    const output = screen.getByRole('list', { name: 'Outputs for Read' });
    expect(within(output).getByRole('listitem').textContent).toBe('Result · SubmodelElementCollection');
    const both = screen.getByRole('list', { name: 'Inputs and outputs for Read' });
    expect(within(both).getByRole('listitem').textContent).toBe('Next · Property · xs:boolean');
    expect(screen.queryByRole('textbox')).toBeNull();
    expect(screen.queryByRole('button', { name: /invoke/i })).toBeNull();
    expect(save()).toEqual({});
  });

  it('omits empty directions when a source only declares outputs', () => {
    setup({ ...operation, inputVariables: [], inoutputVariables: undefined });
    expect(screen.getAllByRole('list')).toHaveLength(1);
    expect(screen.getByRole('list', { name: 'Outputs for Read' })).toBeTruthy();
  });
});

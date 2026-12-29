// SPDX-License-Identifier: MPL-2.0
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { FormProvider, useForm } from 'react-hook-form';
import { afterEach, describe, expect, it } from 'vitest';

import type { UIElementSchema } from '../../../types/ui-schema';
import { PropertyField } from '../PropertyField';

const schema: UIElementSchema = {
  idShort: 'Event', modelType: 'Property', semanticId: 'urn:events',
  semanticLabel: null, description: null, qualifiers: [], cardinality: '[1]',
  category: null, valueType: 'xs:string', inputType: 'text',
  value: 'one', valueId: 'urn:one',
  valueIdPairs: [
    { value: 'one', valueId: 'urn:one' },
    { value: 'two', valueId: 'urn:two' },
  ],
};

function show(
  initial = 'one', id: string | null | undefined = 'urn:one',
  concept = 'urn:events', definition = schema,
) {
  function Form() {
    const form = useForm({
      defaultValues: {
        elements: { Event: { value: initial, valueId: id, semanticId: concept } },
      },
    });
    const row = form.watch('elements.Event');
    return (
      <FormProvider {...form}>
        <PropertyField
          schema={definition} label="Event" required path="elements.Event.value"
          showSemantic={false}
        />
        <pre data-testid="data">{JSON.stringify(row)}</pre>
      </FormProvider>
    );
  }
  render(<Form />);
  const field = screen.getByRole('textbox');
  return {
    field,
    edit: (value: string) => fireEvent.change(field, { target: { value } }),
    current: () => JSON.parse(screen.getByTestId('data').textContent!),
  };
}

afterEach(() => cleanup());

describe('value ID review', () => {
  it('keeps the existing ID until the user applies the dictionary entry', () => {
    const form = show();
    expect(screen.queryByRole('group')).toBeNull();
    form.edit('two');
    const review = screen.getByRole('group', { name: 'Value ID for Event' });
    expect(within(review).getByRole('status')).toHaveTextContent('Check the value ID');
    expect(form.current().valueId).toBe('urn:one');
    fireEvent.click(within(review).getByRole('button', { name: /Use template value ID urn:two/ }));
    expect(form.current()).toEqual({ value: 'two', valueId: 'urn:two', semanticId: 'urn:events' });
    expect(document.activeElement).toBe(form.field);
    expect(screen.queryByRole('button', { name: /Use template/ })).toBeNull();
    form.edit('one');
    fireEvent.click(screen.getByRole('button', { name: /Use template value ID urn:one/ }));
    expect(form.current().valueId).toBe('urn:one');
    expect(screen.queryByRole('group')).toBeNull();
  });

  it('can remove an obsolete ID from a reopened row without changing its text', () => {
    const form = show('two');
    fireEvent.click(screen.getByRole('button', { name: 'Remove value ID' }));
    expect(form.current()).toEqual({ value: 'two', valueId: null, semanticId: 'urn:events' });
    expect(screen.getByRole('status')).toHaveTextContent('No value ID');
    expect(document.activeElement).toBe(form.field);
    fireEvent.click(screen.getByRole('button', { name: /Use template value ID/ }));
    expect(form.current().valueId).toBe('urn:two');
  });

  it.each(['Two', 'two ', 'external'])('does not guess a code for %s', value => {
    const form = show(value);
    expect(screen.queryByRole('button', { name: /Use template/ })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Remove value ID' }));
    expect(form.current().value).toBe(value);
    expect(form.current().valueId).toBeNull();
  });

  it('respects a deliberate removal when a saved draft reopens', () => {
    const form = show('two', null);
    expect(screen.getByRole('status')).toHaveTextContent('No value ID');
    expect(form.current().valueId).toBeNull();
    expect(screen.queryByRole('button', { name: 'Remove value ID' })).toBeNull();
  });

  it('does not reuse a dictionary after a semantic change', () => {
    show('two', 'urn:one', 'urn:other');
    expect(screen.queryByRole('button', { name: /Use template/ })).toBeNull();
    expect(screen.getByRole('button', { name: 'Remove value ID' })).toBeEnabled();
  });

  it('cannot change a read-only reference', () => {
    show('two', 'urn:one', 'urn:events', { ...schema, readOnly: true });
    const review = screen.getByRole('group', { name: 'Value ID for Event' });
    expect(within(review).queryByRole('button')).toBeNull();
  });

  const disputed = { ...schema, sourceValueIdConflict: true, valueIdPairs: null };

  it('asks for an explicit choice after editing a disputed code', () => {
    const form = show('one', 'urn:one', 'urn:events', disputed);
    expect(screen.queryByRole('group')).toBeNull();
    form.edit('two');
    expect(screen.getByRole('status')).toHaveTextContent('source disagrees');
    expect(screen.queryByRole('button', { name: /Use template/ })).toBeNull();
    expect(form.current().valueId).toBe('urn:one');
    fireEvent.click(screen.getByRole('button', { name: 'Remove value ID' }));
    expect(form.field).toHaveFocus();
    expect(form.current().valueId).toBeNull();
    expect(screen.queryByRole('button', { name: /Restore source/ })).toBeNull();
    form.edit('one');
    expect(form.current().valueId).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /Restore source value ID/ }));
    expect(form.current().valueId).toBe('urn:one');
    expect(screen.queryByRole('group')).toBeNull();
  });

  it('does not choose a dictionary value when the source disagrees', () => {
    show('two', 'urn:one', 'urn:events', { ...schema, sourceValueIdConflict: true });
    expect(screen.queryByRole('button', { name: /Use template/ })).toBeNull();
    expect(screen.getByRole('button', { name: 'Remove value ID' })).toBeEnabled();
  });

  it('marks a manually replaced disputed identifier for review', () => {
    const form = show('two', 'urn:new', 'urn:events', disputed);
    expect(screen.getByRole('status')).toHaveTextContent('Confirm the replacement');
    expect(form.current().valueId).toBe('urn:new');
  });

  it('cannot restore a disputed identifier under another concept', () => {
    show('one', null, 'urn:other', disputed);
    expect(screen.getByRole('status')).toHaveTextContent('No value ID');
    expect(screen.queryByRole('button', { name: /Restore source/ })).toBeNull();
  });

  it('leaves other fields unaffected', () => {
    show('two', 'urn:one', 'urn:events', { ...schema, valueIdPairs: null });
    expect(screen.queryByRole('group')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Remove value ID' })).toBeNull();
  });
});

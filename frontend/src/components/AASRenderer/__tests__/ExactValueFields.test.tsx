// SPDX-License-Identifier: MPL-2.0
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { FormProvider, useForm, useWatch } from 'react-hook-form';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { PropertyField } from '../PropertyField';
import { RangeField } from '../RangeField';
import type { UIElementSchema } from '../../../types/ui-schema';

vi.mock('../../semantic/SemanticLookupModal', () => ({ default: () => null }));
vi.mock('../../semantic/SemanticChip', () => ({ default: () => null }));

afterEach(() => {
  cleanup();
});

const ABOVE_SAFE = '9007199254740993';
const LONG_MAX = '9223372036854775807';
const UNSIGNED_LONG_MAX = '18446744073709551615';

const property = (extra: Partial<UIElementSchema>): UIElementSchema => ({
  idShort: 'Serial',
  modelType: 'Property',
  semanticId: null,
  semanticLabel: null,
  label: 'Serial',
  description: null,
  qualifiers: [],
  cardinality: '[0..1]',
  category: null,
  valueType: 'xs:long',
  inputType: 'number',
  step: '1',
  value: null,
  constraints: { min: null, max: null },
  ...extra,
});

const range = (extra: Partial<UIElementSchema>): UIElementSchema => ({
  ...property({}),
  idShort: 'Window',
  modelType: 'Range',
  label: 'Window',
  min: null,
  max: null,
  ...extra,
});

/** Renders one field and shows the form values as the JSON the editor would send. */
function renderField(schema: UIElementSchema) {
  const State = () => <output data-testid="sent">{JSON.stringify(useWatch())}</output>;
  const Harness = () => {
    const form = useForm({
      mode: 'onChange',
      defaultValues: {
        elements: {
          [schema.idShort]:
            schema.modelType === 'Range'
              ? { min: schema.min ?? '', max: schema.max ?? '' }
              : { value: schema.value ?? '' },
        },
      },
    });
    return (
      <FormProvider {...form}>
        {schema.modelType === 'Range' ? (
          <RangeField path={`elements.${schema.idShort}`} schema={schema} label="Window" required={false} />
        ) : (
          <PropertyField
            path={`elements.${schema.idShort}.value`}
            schema={schema}
            label="Serial"
            required={false}
            showSemantic={false}
          />
        )}
        <State />
      </FormProvider>
    );
  };
  return render(<Harness />);
}

const sent = () => JSON.parse(screen.getByTestId('sent').textContent ?? '{}').elements;
const sentText = () => screen.getByTestId('sent').textContent ?? '';
const type = (input: HTMLElement, value: string) => fireEvent.change(input, { target: { value } });

describe('a property with a wide integer', () => {
  it('shows the digits the schema sent and sends them back untouched', () => {
    renderField(property({ value: ABOVE_SAFE }));

    const input = screen.getByRole('spinbutton') as HTMLInputElement;
    expect(input.type).toBe('number');
    expect(input.value).toBe(ABOVE_SAFE);
    expect(sent().Serial.value).toBe(ABOVE_SAFE);
  });

  it.each([ABOVE_SAFE, `-${ABOVE_SAFE}`, LONG_MAX, '-9223372036854775808'])(
    'keeps %s exactly as typed',
    (typed) => {
      renderField(property({}));

      const input = screen.getByRole('spinbutton') as HTMLInputElement;
      type(input, typed);

      expect(input.value).toBe(typed);
      expect(sent().Serial.value).toBe(typed);
      expect(sentText()).toContain(`"value":"${typed}"`);
    }
  );

  it('keeps the largest xs:unsignedLong exactly as typed', () => {
    renderField(property({ valueType: 'xs:unsignedLong' }));

    const input = screen.getByRole('spinbutton') as HTMLInputElement;
    type(input, UNSIGNED_LONG_MAX);

    expect(input.value).toBe(UNSIGNED_LONG_MAX);
    expect(sentText()).toContain(`"value":"${UNSIGNED_LONG_MAX}"`);
    expect(screen.queryByText(/Must be at/)).toBeNull();
  });

  it('still sends an ordinary value as a number', () => {
    renderField(property({ valueType: 'xs:int', constraints: { min: -2147483648, max: 2147483647 } }));

    const input = screen.getByRole('spinbutton') as HTMLInputElement;
    type(input, '42');
    expect(sentText()).toContain('"value":42');
    type(input, '9007199254740991');
    expect(sentText()).toContain('"value":9007199254740991');
    type(input, '0.5');
    expect(sentText()).toContain('"value":0.5');
    type(input, '');
    expect(sentText()).toContain('"value":""');
  });

  it('refuses one past each end of xs:long', async () => {
    renderField(property({}));
    const input = screen.getByRole('spinbutton');

    type(input, '9223372036854775808');
    expect(await screen.findByText(`Must be at most ${LONG_MAX}`)).toBeTruthy();

    type(input, LONG_MAX);
    await waitFor(() => expect(screen.queryByText(/Must be at/)).toBeNull());

    type(input, '-9223372036854775809');
    expect(await screen.findByText('Must be at least -9223372036854775808')).toBeTruthy();
  });

  it('refuses one past each end of xs:unsignedLong', async () => {
    renderField(property({ valueType: 'xs:unsignedLong' }));
    const input = screen.getByRole('spinbutton');

    type(input, '18446744073709551616');
    expect(await screen.findByText(`Must be at most ${UNSIGNED_LONG_MAX}`)).toBeTruthy();

    type(input, '-1');
    expect(await screen.findByText('Must be at least 0')).toBeTruthy();
  });

  it('holds neighbours above 2^53 to the declared range', async () => {
    renderField(
      property({
        valueType: 'xs:unsignedLong',
        allowedRange: { min: '9007199254740992', max: ABOVE_SAFE },
      })
    );
    const input = screen.getByRole('spinbutton') as HTMLInputElement;

    expect(input.getAttribute('min')).toBe('9007199254740992');
    expect(input.getAttribute('max')).toBe(ABOVE_SAFE);
    expect(screen.getByText(`Allowed range: 9007199254740992 to ${ABOVE_SAFE}`)).toBeTruthy();

    type(input, '9007199254740994');
    expect(await screen.findByText(`Must be at most ${ABOVE_SAFE}`)).toBeTruthy();

    type(input, ABOVE_SAFE);
    await waitFor(() => expect(screen.queryByText(/Must be at/)).toBeNull());

    type(input, '9007199254740991');
    expect(await screen.findByText('Must be at least 9007199254740992')).toBeTruthy();
  });

  it('keeps a decimal with more digits than a double holds', () => {
    renderField(property({ valueType: 'xs:decimal', step: 'any' }));

    type(screen.getByRole('spinbutton'), '0.1000000000000000055511151231257827');

    expect(sentText()).toContain('"value":"0.1000000000000000055511151231257827"');
  });
});

describe('a range with wide ends', () => {
  const ends = () => screen.getAllByRole('spinbutton') as HTMLInputElement[];

  it('shows the digits the schema sent and sends them back untouched', () => {
    renderField(range({ min: ABOVE_SAFE, max: LONG_MAX }));

    expect(ends().map((input) => input.value)).toEqual([ABOVE_SAFE, LONG_MAX]);
    expect(sent().Window).toEqual({ min: ABOVE_SAFE, max: LONG_MAX });
  });

  it('keeps each end exactly as typed', () => {
    renderField(range({ valueType: 'xs:unsignedLong' }));
    const [min, max] = ends();

    type(min, ABOVE_SAFE);
    type(max, UNSIGNED_LONG_MAX);

    expect(sent().Window).toEqual({ min: ABOVE_SAFE, max: UNSIGNED_LONG_MAX });
    type(min, '7');
    type(max, '');
    expect(sentText()).toContain('"min":7,"max":""');
  });

  it('steps a 64-bit range in whole numbers', () => {
    renderField(range({ valueType: 'xs:unsignedLong' }));
    expect(ends().map((input) => input.step)).toEqual(['1', '1']);

    cleanup();
    renderField(range({ valueType: 'xs:double' }));
    expect(ends().map((input) => input.step)).toEqual(['any', 'any']);
  });

  // The classic form validates through its schema resolver, which does not
  // run this rule: there the server reports swapped ends. This test holds
  // the rule of the field itself, which runs only without that resolver.
  it('orders neighbours above 2^53 where the rule of the field itself runs', async () => {
    renderField(range({}));
    const [min, max] = ends();

    type(max, '9007199254740992');
    type(min, ABOVE_SAFE);
    expect(await screen.findByText('Minimum must be less than or equal to maximum')).toBeTruthy();

    type(min, '9007199254740992');
    await waitFor(() => expect(screen.queryByText(/Minimum must be/)).toBeNull());

    type(min, '9007199254740991');
    await waitFor(() => expect(screen.queryByText(/must be/)).toBeNull());
  });

  it('orders the ends of a range of doubles as the doubles they are written as', async () => {
    renderField(range({ valueType: 'xs:double' }));
    const [min, max] = ends();

    // 2^53 + 1 is written as 2^53, so these two ends are the same double.
    type(max, '9007199254740992');
    type(min, ABOVE_SAFE);
    await waitFor(() => expect(sent().Window.min).toBe(ABOVE_SAFE));
    expect(screen.queryByText(/must be/)).toBeNull();

    type(min, '9007199254740994');
    expect(await screen.findByText('Minimum must be less than or equal to maximum')).toBeTruthy();

    type(min, '0.30000000000000001');
    type(max, '0.3');
    await waitFor(() => expect(screen.queryByText(/must be/)).toBeNull());

    type(min, '0.30000000000000004');
    expect(await screen.findByText('Minimum must be less than or equal to maximum')).toBeTruthy();
  });

  it('accepts a range with one blank end', async () => {
    renderField(range({}));
    const [min, max] = ends();

    type(min, ABOVE_SAFE);
    type(max, '5');
    expect(await screen.findByText('Maximum must be greater than or equal to minimum')).toBeTruthy();

    type(max, '');
    await waitFor(() => expect(screen.queryByText(/must be/)).toBeNull());
    expect(sent().Window).toEqual({ min: ABOVE_SAFE, max: '' });
  });
});

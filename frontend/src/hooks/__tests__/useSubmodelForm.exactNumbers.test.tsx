// SPDX-License-Identifier: MPL-2.0
import { act, renderHook } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { useSubmodelForm } from '../useSubmodelForm';
import type { SubmodelUISchema, UIElementSchema } from '../../types/ui-schema';

const element = (overrides: Partial<UIElementSchema>): UIElementSchema => ({
  idShort: 'Field',
  modelType: 'Property',
  semanticId: null,
  semanticLabel: null,
  description: null,
  qualifiers: [],
  cardinality: '[1]',
  category: null,
  ...overrides,
});

const submodel = (elements: UIElementSchema[]): SubmodelUISchema => ({
  submodelId: 'urn:test:submodel',
  idShort: 'TestSubmodel',
  semanticId: null,
  description: null,
  administration: { version: null, revision: null, creator: null, templateId: null },
  elements,
  supplementaryFiles: [],
});

// The server sends an integer beyond 2^53 as text, because a JSON number
// would be rounded while the browser reads it.
const wide = submodel([
  element({ idShort: 'Serial', valueType: 'xs:long', value: '9007199254740993' }),
  element({ idShort: 'Counter', valueType: 'xs:unsignedLong', value: '18446744073709551615' }),
  element({ idShort: 'Lowest', valueType: 'xs:long', value: '-9223372036854775808' }),
  element({ idShort: 'Whole', valueType: 'xs:integer', value: '123456789012345678901234567890' }),
  element({ idShort: 'Small', valueType: 'xs:int', value: 42 }),
  element({ idShort: 'Short', valueType: 'xs:short', cardinality: '[0..1]' }),
  element({
    idShort: 'Window',
    modelType: 'Range',
    valueType: 'xs:long',
    min: '-9007199254740993',
    max: '9223372036854775807',
  }),
  element({ idShort: 'Gap', modelType: 'Range', valueType: 'xs:double', cardinality: '[0..1]' }),
  element({
    idShort: 'Steps',
    modelType: 'Range',
    valueType: 'xs:positiveInteger',
    cardinality: '[0..1]',
  }),
]);

type FieldName = Parameters<ReturnType<typeof useSubmodelForm>['form']['trigger']>[0];

async function errorFor(schema: SubmodelUISchema, name: string, value: unknown) {
  const { result } = renderHook(() => useSubmodelForm({ initialSchema: schema }));
  let valid = false;
  await act(async () => {
    result.current.form.setValue(name as never, value as never);
    valid = await result.current.form.trigger(name as FieldName);
  });
  const message = result.current.form.getFieldState(name as never).error?.message;
  return { valid, message, stored: result.current.form.getValues(name as never) as unknown };
}

describe('the form check of integers', () => {
  it('finds no fault in a form whose values lie beyond 2^53', async () => {
    const { result } = renderHook(() => useSubmodelForm({ initialSchema: wide }));
    let valid = false;
    await act(async () => {
      valid = await result.current.form.trigger();
    });

    expect(result.current.form.formState.errors).toEqual({});
    expect(valid).toBe(true);
  });

  it('leaves the values the server sent as they are', async () => {
    const { result } = renderHook(() => useSubmodelForm({ initialSchema: wide }));
    await act(async () => {
      await result.current.form.trigger();
    });

    const { elements } = result.current.form.getValues();
    expect(elements.Serial).toMatchObject({ value: '9007199254740993' });
    expect(elements.Counter).toMatchObject({ value: '18446744073709551615' });
    expect(elements.Lowest).toMatchObject({ value: '-9223372036854775808' });
    expect(elements.Whole).toMatchObject({ value: '123456789012345678901234567890' });
    expect(elements.Small).toMatchObject({ value: 42 });
    expect(elements.Window).toMatchObject({
      min: '-9007199254740993',
      max: '9223372036854775807',
    });
  });

  it.each([
    ['elements.Serial.value', '9007199254740992'],
    ['elements.Serial.value', 9007199254740992],
    ['elements.Serial.value', '9223372036854775807'],
    ['elements.Serial.value', '-9007199254740993'],
    ['elements.Counter.value', '9223372036854775808'],
    ['elements.Whole.value', '-123456789012345678901234567890'],
    ['elements.Whole.value', '1e30'],
    ['elements.Window.min', '-9223372036854775808'],
    ['elements.Window.max', '9007199254740993'],
  ])('accepts %s = %s as entered', async (name, value) => {
    expect(await errorFor(wide, name, value)).toEqual({
      valid: true,
      message: undefined,
      stored: value,
    });
  });

  it.each([
    ['elements.Serial.value', '9223372036854775808', 'Must be at most 9223372036854775807'],
    ['elements.Lowest.value', '-9223372036854775809', 'Must be at least -9223372036854775808'],
    ['elements.Counter.value', '18446744073709551616', 'Must be at most 18446744073709551615'],
    ['elements.Counter.value', '-1', 'Must be at least 0'],
    ['elements.Small.value', '9007199254740993', 'Must be at most 2147483647'],
    ['elements.Window.min', '-9223372036854775809', 'Must be at least -9223372036854775808'],
    ['elements.Window.max', '9223372036854775808', 'Must be at most 9223372036854775807'],
    ['elements.Steps.min', '0', 'Must be at least 1'],
    ['elements.Steps.max', '-9007199254740993', 'Must be at least 1'],
  ])('holds %s = %s to the limit of its type', async (name, value, message) => {
    expect(await errorFor(wide, name, value)).toMatchObject({ valid: false, message });
  });

  it.each([
    ['elements.Small.value', 12.5],
    ['elements.Small.value', '12.5'],
    ['elements.Serial.value', '9007199254740993.5'],
    ['elements.Whole.value', '123456789012345678901234567890.25'],
    ['elements.Window.min', '9007199254740993.5'],
  ])('refuses the fraction %s = %s whatever its size', async (name, value) => {
    expect(await errorFor(wide, name, value)).toMatchObject({
      valid: false,
      message: 'Invalid input: expected int, received number',
    });
  });

  it.each([
    ['xs:byte', 7],
    ['xs:short', 7],
    ['xs:int', 7],
    ['xs:long', 7],
    ['xs:integer', 7],
    ['xs:unsignedByte', 7],
    ['xs:unsignedShort', 7],
    ['xs:unsignedInt', 7],
    ['xs:unsignedLong', 7],
    ['xs:nonNegativeInteger', 7],
    ['xs:positiveInteger', 7],
    ['xs:nonPositiveInteger', -7],
    ['xs:negativeInteger', -7],
  ])('takes a whole number and no fraction for %s', async (valueType, whole) => {
    const schema = submodel([
      element({ idShort: 'Value', valueType, cardinality: '[0..1]' }),
      element({ idShort: 'Span', modelType: 'Range', valueType, cardinality: '[0..1]' }),
    ]);
    for (const name of ['elements.Value.value', 'elements.Span.min', 'elements.Span.max']) {
      expect(await errorFor(schema, name, String(whole))).toMatchObject({ valid: true });
      expect(await errorFor(schema, name, whole)).toMatchObject({ valid: true });
      for (const fraction of [whole + 0.5, String(whole + 0.5)]) {
        expect(await errorFor(schema, name, fraction)).toMatchObject({
          valid: false,
          message: 'Invalid input: expected int, received number',
        });
      }
    }
  });

  it.each([
    ['elements.Small.value', 7],
    ['elements.Small.value', '7'],
    ['elements.Small.value', -2147483648],
    ['elements.Short.value', ''],
    ['elements.Short.value', null],
    ['elements.Short.value', undefined],
    ['elements.Short.value', 32767],
    ['elements.Window.min', 5],
    ['elements.Window.max', '5'],
    ['elements.Gap.min', ''],
    ['elements.Gap.max', null],
    ['elements.Gap.max', 1.5],
    // A blank end of an optional range is not held to the limits of its type.
    ['elements.Steps.min', ''],
    ['elements.Steps.max', null],
    ['elements.Steps.max', undefined],
    ['elements.Steps.min', '1'],
  ])('accepts the ordinary value %s = %s as before', async (name, value) => {
    expect(await errorFor(wide, name, value)).toMatchObject({ valid: true, message: undefined });
  });

  it.each([
    ['elements.Whole.value', '1e401'],
    ['elements.Whole.value', '1e4299'],
    ['elements.Serial.value', '1E+401'],
    ['elements.Window.max', '1e401'],
  ])('refuses %s = %s, which the server would not expand', async (name, value) => {
    expect(await errorFor(wide, name, value)).toMatchObject({ valid: false });
  });

  it.each([
    ['elements.Window.min', undefined],
    ['elements.Window.max', undefined],
  ])('refuses the missing end %s = %s of a required range', async (name, value) => {
    expect(await errorFor(wide, name, value)).toMatchObject({ valid: false });
  });

  it.each([
    ['elements.Window.min', ''],
    ['elements.Window.max', null],
  ])(
    'leaves the blank end %s = %s of a required range to the server, as before',
    async (name, value) => {
      expect(await errorFor(wide, name, value)).toMatchObject({ valid: true });
    }
  );

  it('accepts an exponent the server reads', async () => {
    expect(await errorFor(wide, 'elements.Whole.value', '1e400')).toMatchObject({ valid: true });
  });

  it.each([
    ['elements.Small.value', 'twelve'],
    ['elements.Serial.value', 'twelve'],
    ['elements.Window.max', 'twelve'],
  ])('refuses the text %s = %s as before', async (name, value) => {
    expect(await errorFor(wide, name, value)).toMatchObject({
      valid: false,
      message: 'Invalid input: expected number, received NaN',
    });
  });
});

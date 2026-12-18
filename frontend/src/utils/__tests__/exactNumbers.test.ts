// SPDX-License-Identifier: MPL-2.0
import { describe, expect, it } from 'vitest';

import cases from '../../../tests/contracts/classic-numbers.json';
import type { UIElementSchema } from '../../types/ui-schema';
import {
  MAX_DIGITS,
  compareExact,
  compareToLimit,
  exactNumber,
  integerLimits,
  isWideInteger,
  numberForForm,
  plainNumber,
} from '../exactNumbers';
import { limitError, requirementError } from '../fieldRequirements';

const ABOVE_SAFE = '9007199254740993';
const LONG_MAX = '9223372036854775807';
const UNSIGNED_LONG_MAX = '18446744073709551615';

function read(text: unknown) {
  const number = exactNumber(text);
  return number ? plainNumber(number) : null;
}

describe('cases shared with backend/tests/test_exact_number_contract.py', () => {
  it.each(cases.numbers)('reads $text', ({ text, plain }) => {
    expect(read(text)).toBe(plain);
  });

  it.each(cases.longNumbers.cases)('reads a long number: $name', ({ text, plain }) => {
    const built = (parts: (string | number)[][] | null) =>
      parts ? parts.map(([digits, times]) => String(digits).repeat(Number(times))).join('') : null;
    expect(read(built(text))).toBe(built(plain));
  });

  it.each(cases.order)('orders $a and $b', ({ a, b, order }) => {
    const [first, second] = [exactNumber(a)!, exactNumber(b)!];
    expect(Math.sign(compareExact(first, second))).toBe(order);
    expect(Math.sign(compareExact(second, first))).toBe(order === 0 ? 0 : -order);
    expect(compareToLimit(a, b)).toBe(compareExact(first, second));
  });

  it.each(cases.limits)('holds $value to the limits of $valueType', (entry) => {
    const { value, refused, ...declared } = entry;
    const schema = { idShort: 'Value', modelType: 'Property', ...declared } as UIElementSchema;
    expect(requirementError(schema, value)).toBe(
      refused ? `Must be at ${refused.end} ${refused.limit}` : null
    );
  });

  it('has the same limits for every integer type', () => {
    for (const [type, limits] of Object.entries(cases.integerLimits)) {
      expect(integerLimits(type)).toEqual(limits);
    }
    for (const type of cases.notIntegerTypes) expect(integerLimits(type)).toBeNull();
    expect(integerLimits('xsd:long')).toEqual(integerLimits('xs:long'));
    expect(integerLimits(' xsd:unsignedLong ')).toEqual(integerLimits('xs:unsignedLong'));
  });
});

describe('exactNumber', () => {
  it('reads JavaScript numbers as they print', () => {
    expect(read(0.1)).toBe('0.1');
    expect(read(1e21)).toBe('1000000000000000000000');
    expect(read(1e-7)).toBe('0.0000001');
    expect(read(-0)).toBe('0');
    expect(read(2 ** 53)).toBe('9007199254740992');
    expect(read(Number.MAX_VALUE)).toMatch(/^17976931348623157[0-9]{292}$/);
    expect(read(Number.MIN_VALUE)).toMatch(/^0\.0{323}5$/);
  });

  it.each([null, undefined, true, false, NaN, Infinity, -Infinity, {}, [], ['1'], 10n, () => 1])(
    'does not read %s',
    (value) => {
      expect(exactNumber(value)).toBeNull();
    }
  );

  it('reads the longest numbers the server reads, and no longer ones', () => {
    expect(read('9'.repeat(MAX_DIGITS))).toBe('9'.repeat(MAX_DIGITS));
    expect(read(`-${'9'.repeat(MAX_DIGITS)}`)).toBe(`-${'9'.repeat(MAX_DIGITS)}`);
    expect(read(`0.${'0'.repeat(MAX_DIGITS - 1)}1`)).toBe(`0.${'0'.repeat(MAX_DIGITS - 1)}1`);
    expect(read(`1${'0'.repeat(MAX_DIGITS)}`)).toBeNull();
    expect(read('9'.repeat(MAX_DIGITS + 3))).toBeNull();
    expect(read(`0.${'0'.repeat(MAX_DIGITS)}1`)).toBeNull();
    expect(read(`${'0'.repeat(MAX_DIGITS + 3)}7`)).toBeNull();
    // Too long to read, whatever it would amount to.
    expect(read(`${'0'.repeat(2200)}.${'0'.repeat(2200)}1`)).toBeNull();
  });

  it('does not expand an exponent it will refuse', () => {
    const started = performance.now();
    for (const text of ['1e2000000', '1e-2000000', '1e999999', '1e-999999', '1e9999999999']) {
      expect(exactNumber(text)).toBeNull();
    }
    expect(performance.now() - started).toBeLessThan(200);
  });

  it('has no sign on zero', () => {
    for (const text of ['-0', '-0.0', '-0e5', '-.0']) {
      expect(exactNumber(text)).toEqual({ negative: false, whole: '', fraction: '' });
    }
  });
});

describe('compareToLimit', () => {
  it('is null when either side is not a number', () => {
    expect(compareToLimit('5', null)).toBeNull();
    expect(compareToLimit('5', undefined)).toBeNull();
    expect(compareToLimit('5', '')).toBeNull();
    expect(compareToLimit('5', 'abc')).toBeNull();
    expect(compareToLimit('', '5')).toBeNull();
    expect(compareToLimit(null, '5')).toBeNull();
    expect(compareToLimit('abc', '5')).toBeNull();
    expect(compareToLimit('NaN', '5')).toBeNull();
    expect(compareToLimit(true, '5')).toBeNull();
  });

  it('takes a value too large to read as infinite', () => {
    expect(compareToLimit('1e5000', UNSIGNED_LONG_MAX)).toBe(1);
    expect(compareToLimit('-1e5000', '-9223372036854775808')).toBe(-1);
    expect(compareToLimit('Infinity', '5')).toBe(1);
    expect(compareToLimit('-Infinity', '5')).toBe(-1);
    expect(compareToLimit('1e-5000', '0')).toBe(0);
  });

  it('reads a limit that is still a number', () => {
    expect(compareToLimit('64', 63)).toBe(1);
    expect(compareToLimit(63, 63)).toBe(0);
    expect(compareToLimit('0x10', 16)).toBe(0);
  });
});

describe('numberForForm', () => {
  it.each([
    ['42', 42],
    ['-7', -7],
    ['0', 0],
    ['0.5', 0.5],
    ['0.10', 0.1],
    ['2.50', 2.5],
    ['1e3', 1000],
    ['9007199254740991', 9007199254740991],
    ['9007199254740992', 9007199254740992],
    ['-9007199254740992', -9007199254740992],
    ['4294967295', 4294967295],
    ['1.7976931348623157e308', Number.MAX_VALUE],
  ])('stores %s as a number', (text, expected) => {
    const stored = numberForForm(text);
    expect(stored).toBe(expected);
    expect(JSON.parse(JSON.stringify({ stored })).stored).toBe(expected);
  });

  it.each([
    ABOVE_SAFE,
    `-${ABOVE_SAFE}`,
    '9007199254740995',
    LONG_MAX,
    '-9223372036854775807',
    UNSIGNED_LONG_MAX,
    '12345678901234567890123',
    '0.1000000000000000055511151231257827',
    '0.30000000000000000001',
    '1e400',
    '1e-400',
  ])('stores %s as the digits typed', (text) => {
    const stored = numberForForm(text);
    expect(stored).toBe(text);
    expect(JSON.stringify({ stored })).toBe(`{"stored":"${text}"}`);
  });

  it('never stores a number that differs from the text', () => {
    for (const text of ['9007199254740993', '18446744073709551615', '0.1', '1e21', '123.456']) {
      const stored = numberForForm(text);
      if (typeof stored === 'number') expect(read(stored)).toBe(read(text));
    }
  });

  it('keeps what is not a number as the browser gave it', () => {
    expect(numberForForm('abc')).toBe('abc');
    expect(numberForForm('1e')).toBe(1);
    expect(numberForForm(' 9007199254740993 ')).toBe('9007199254740993');
  });
});

describe('requirementError with wide values', () => {
  const field = (extra: Partial<UIElementSchema>) =>
    ({ idShort: 'Value', modelType: 'Property', ...extra }) as UIElementSchema;

  it('tells neighbours above 2^53 apart', () => {
    const schema = field({
      valueType: 'xs:unsignedLong',
      allowedRange: { min: '9007199254740992', max: ABOVE_SAFE },
    });
    expect(requirementError(schema, ABOVE_SAFE)).toBeNull();
    expect(requirementError(schema, '9007199254740994')).toBe(`Must be at most ${ABOVE_SAFE}`);
    expect(requirementError(schema, '9007199254740991')).toBe('Must be at least 9007199254740992');
  });

  it('still enforces a range whose limits arrive as numbers', () => {
    // A server from before this change, or a schema saved then, sends numbers.
    const schema = field({
      valueType: 'xs:int',
      allowedRange: { min: 0, max: 63 } as unknown as UIElementSchema['allowedRange'],
    });
    expect(requirementError(schema, 63)).toBeNull();
    expect(requirementError(schema, '0')).toBeNull();
    expect(requirementError(schema, 64)).toBe('Must be at most 63');
    expect(requirementError(schema, '-1')).toBe('Must be at least 0');
  });

  it('holds the 64-bit types to their limits without a constraint from the schema', () => {
    expect(requirementError(field({ valueType: 'xs:long' }), LONG_MAX)).toBeNull();
    expect(requirementError(field({ valueType: 'xs:long' }), '9223372036854775808')).toBe(
      `Must be at most ${LONG_MAX}`
    );
    expect(requirementError(field({ valueType: 'xs:unsignedLong' }), UNSIGNED_LONG_MAX)).toBeNull();
    expect(requirementError(field({ valueType: 'xs:unsignedLong' }), '18446744073709551616')).toBe(
      `Must be at most ${UNSIGNED_LONG_MAX}`
    );
    expect(requirementError(field({ valueType: 'xs:unsignedLong' }), '-1')).toBe(
      'Must be at least 0'
    );
  });

  it('leaves text and blank values alone', () => {
    const schema = field({ valueType: 'xs:long', allowedRange: { min: '0', max: '5' } });
    for (const value of ['', '   ', null, undefined, 'abc']) {
      expect(requirementError(schema, value)).toBeNull();
    }
    expect(requirementError(field({ valueType: 'xs:string' }), '99999999999999999999')).toBeNull();
  });

  it('holds each end of a range to the same limits', () => {
    const range = field({ modelType: 'Range', valueType: 'xs:long' });
    expect(limitError(range, LONG_MAX)).toBeNull();
    expect(limitError(range, '9223372036854775808')).toBe(`Must be at most ${LONG_MAX}`);
    expect(limitError(range, '-9223372036854775809')).toBe('Must be at least -9223372036854775808');
    for (const value of ['', '   ', null, undefined, 'abc']) {
      expect(limitError(range, value)).toBeNull();
    }
  });
});

describe('isWideInteger', () => {
  it.each([
    '9007199254740992',
    '-9007199254740992',
    ABOVE_SAFE,
    UNSIGNED_LONG_MAX,
    '-9223372036854775808',
    '1e16',
    '90071992547409920e-1',
    ' 9007199254740993 ',
    '+9007199254740993',
    '0009007199254740993',
    '10000000000000000',
    9007199254740992,
    1e21,
    -1e300,
  ])('is true for %s, which a number cannot be trusted with', (value) => {
    expect(isWideInteger(value)).toBe(true);
  });

  it.each([
    '9007199254740991',
    '-9007199254740991',
    '0009007199254740991',
    '0',
    '-0',
    '42',
    42,
    '1e15',
    '9007199254740993.5',
    '90071992547409935e-1',
    '0.5',
    '',
    '   ',
    'abc',
    '0x20000000000001',
    'Infinity',
    Infinity,
    NaN,
    null,
    undefined,
    true,
    9007199254740993n,
    '9'.repeat(MAX_DIGITS + 1),
  ])('is false for %s', (value) => {
    expect(isWideInteger(value)).toBe(false);
  });

  it('is true up to the longest number the server reads', () => {
    expect(isWideInteger('9'.repeat(MAX_DIGITS))).toBe(true);
  });
});

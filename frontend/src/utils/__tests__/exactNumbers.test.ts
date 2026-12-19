// SPDX-License-Identifier: MPL-2.0
import { describe, expect, it } from 'vitest';

import cases from '../../../tests/contracts/classic-numbers.json';
import type { UIElementSchema } from '../../types/ui-schema';
import {
  MAX_DIGITS,
  asDouble,
  compareEnds,
  compareExact,
  compareForType,
  compareToLimit,
  exactNumber,
  integerLimits,
  isWideInteger,
  keepsEveryDigit,
  numberForForm,
  plainNumber,
  stripSpace,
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

  it('reads zeros before a last place without trying each of them again', () => {
    // As a pattern for zeros at the end, each of these took six milliseconds.
    const texts = [
      `0.${'0'.repeat(MAX_DIGITS - 1)}1`,
      `1.${'0'.repeat(MAX_DIGITS - 1)}1`,
      `${'0'.repeat(2100)}.${'0'.repeat(2100)}1`,
    ];
    const started = performance.now();
    for (let turn = 0; turn < 200; turn += 1) {
      for (const text of texts) expect(exactNumber(text)?.fraction.endsWith('1')).toBe(true);
    }
    expect(performance.now() - started).toBeLessThan(1000);
  });

  it('refuses long text that is not a number without trying every split', () => {
    const texts = [
      `${'1'.repeat(MAX_DIGITS + 1)}x`,
      `${'1'.repeat(MAX_DIGITS)}e`,
      `${'1'.repeat(2150)}.${'1'.repeat(2150)}x`,
      `.${'1'.repeat(MAX_DIGITS)}x`,
    ];
    const started = performance.now();
    for (let turn = 0; turn < 200; turn += 1) {
      for (const text of texts) expect(exactNumber(text)).toBeNull();
    }
    expect(performance.now() - started).toBeLessThan(1000);
  });

  it('keeps zeros inside the places and drops those at the end', () => {
    expect(read('1.0010')).toBe('1.001');
    expect(read('1.000')).toBe('1');
    expect(read('0.000')).toBe('0');
    expect(read('10.0100e1')).toBe('100.1');
    expect(exactNumber('1.0010')).toEqual({ negative: false, whole: '1', fraction: '001' });
  });

  it('removes the space the server removes, and no other', () => {
    expect(stripSpace('  5\t\n')).toBe('5');
    expect(stripSpace('\u001c5\u001f\u0085\u00a0')).toBe('5');
    expect(stripSpace('\u1680\u2000\u200a5 6\u2028\u2029\u202f\u205f\u3000')).toBe('5 6');
    expect(stripSpace('\ufeff5')).toBe('\ufeff5');
    expect(stripSpace('\u200b5\u180e')).toBe('\u200b5\u180e');
    expect(stripSpace(' \t ')).toBe('');
    expect(stripSpace('')).toBe('');
    // Every character from U+0000 to U+3001 is space here exactly when Python strips it.
    const space = [];
    for (let code = 0; code <= 0x3001; code += 1) {
      if (stripSpace(String.fromCharCode(code)) === '') space.push(code);
    }
    expect(space).toEqual([
      0x09, 0x0a, 0x0b, 0x0c, 0x0d, 0x1c, 0x1d, 0x1e, 0x1f, 0x20, 0x85, 0xa0, 0x1680, 0x2000,
      0x2001, 0x2002, 0x2003, 0x2004, 0x2005, 0x2006, 0x2007, 0x2008, 0x2009, 0x200a, 0x2028,
      0x2029, 0x202f, 0x205f, 0x3000,
    ]);
  });

  it('stores a number typed with space around it as the server will read it', () => {
    expect(numberForForm(' 42 ')).toBe(42);
    expect(numberForForm(`\u001c${ABOVE_SAFE}\u0085`)).toBe(ABOVE_SAFE);
    expect(numberForForm('\u001c5')).toBe('5');
    expect(numberForForm('\ufeff5')).toBe(5);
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

describe('a type that does not keep every digit', () => {
  it.each([
    ['xs:integer', true],
    ['xs:long', true],
    ['xsd:unsignedLong', true],
    ['xs:short', true],
    ['xs:byte', true],
    ['xs:decimal', true],
    ['XS:Decimal', true],
    ['bigint', true],
    ['Int64', true],
    ['xs:double', false],
    ['xs:float', false],
    ['xs:string', false],
    ['xs:boolean', false],
    ['', false],
    [null, false],
    [undefined, false],
  ])('%s keeps every digit: %s', (valueType, expected) => {
    expect(keepsEveryDigit(valueType)).toBe(expected);
  });

  it('reads a double as the server does', () => {
    expect(asDouble(' 2.5 ')).toBe(2.5);
    expect(asDouble(2.5)).toBe(2.5);
    expect(asDouble('1e5000')).toBe(Infinity);
    expect(asDouble('-1e5000')).toBe(-Infinity);
    expect(asDouble('9007199254740993')).toBe(2 ** 53);
    expect(asDouble('0.30000000000000001')).toBe(0.3);
    expect(asDouble('5.')).toBe(5);
    expect(asDouble('.5')).toBe(0.5);
    expect(asDouble('1.e2')).toBe(100);
    expect(asDouble('+1_000.2_5e0_1')).toBe(10002.5);
    expect(asDouble('9'.repeat(5000))).toBe(Infinity);
    for (const text of ['inf', '+INF', 'Infinity', 'infinity'])
      expect(asDouble(text)).toBe(Infinity);
    for (const text of ['-inf', '-Infinity']) expect(asDouble(text)).toBe(-Infinity);
    // The space the server removes: the four separators and the next line
    // are space there, a byte order mark is not.
    expect(asDouble('\u001c2.5\u0085')).toBe(2.5);
    expect(asDouble('\u001f\u001e\u001d2.5')).toBe(2.5);
    expect(asDouble('\ufeff2.5')).toBeNull();
    expect(asDouble('2.5\u200b')).toBeNull();
  });

  it.each([
    '',
    ' ',
    'x',
    '.',
    'e5',
    '1e',
    '1_',
    '_1',
    '1__0',
    '1._5',
    '0x10',
    '0b1',
    '1,5',
    'nan',
    'NaN',
    'infinit',
    '--1',
    '1 2',
    null,
    undefined,
    true,
    NaN,
    [5],
    {},
    10n,
  ])('takes %s for no double', (value) => {
    expect(asDouble(value)).toBeNull();
  });

  it('refuses long text that is no double in a time that grows with its length', () => {
    for (const text of ['7'.repeat(1_000_000) + 'x', '1_'.repeat(500_000), '.'.repeat(1_000_000)]) {
      const started = performance.now();
      expect(asDouble(text)).toBeNull();
      expect(performance.now() - started).toBeLessThan(1000);
    }
  });

  it('reads as a double exactly the texts that the pattern of a double matches', () => {
    // The pattern the reader was written from. It is not used to read: on
    // some millions of digits it runs out of stack.
    const digits = '[0-9](?:_?[0-9])*';
    const pattern = new RegExp(
      `^[+-]?(?:${digits}(?:\\.(?:${digits})?)?|\\.${digits})(?:[eE][+-]?${digits})?$`
    );
    const letters = ['1', '_', '.', 'e', '-', '0'];
    let texts = [''];
    let read = 0;
    for (let length = 1; length <= 6; length += 1) {
      texts = texts.flatMap((text) => letters.map((letter) => text + letter));
      for (const text of texts) {
        expect(asDouble(text) !== null, text).toBe(pattern.test(text));
        read += 1;
      }
    }
    expect(read).toBe(55986);
    // Longer than the texts above, and with the letters they do not have.
    const read_ = ['+1', '1E5', '1e+5', '+.5e-0_1', '1.e2', '9_9.9_9E9_9', '5.', '.5'];
    for (const text of [...read_, '1_1.1e1', '1.1e-1_1', '-1_0.0_1e-1_0', '-.1e-10', '.1e-1_1']) {
      expect(pattern.test(text), text).toBe(true);
      expect(asDouble(text), text).toBe(Number(text.replace(/_/g, '')));
    }
    const refused = ['+', '+-1', '1e+', '1e+-1', '.e1', '._1', '1_.5', '1e_1', '1e1_', '1+1'];
    // The letters beside the digits in the table of letters are no digits.
    const beside = ['1/', '1:', '/1', ':1', '1_:', '1_/', '1./', '1e:', '1e/1'];
    for (const text of [
      ...refused,
      ...beside,
      '1_1.1e1_',
      '1.1e-1__1',
      '1_1._1e1',
      '1.1e1.1',
      '1e1e1',
    ]) {
      expect(pattern.test(text), text).toBe(false);
      expect(asDouble(text), text).toBeNull();
    }
  });

  it('reads text of millions of characters without running out of stack', () => {
    // The pattern ran out of stack at about 8.4 million digits in Node 25, so
    // the twelve million here would fail it. No time is measured here: the
    // test above holds the time to the length.
    const digits = '1'.repeat(12_000_000);
    const split = '1_'.repeat(100_000) + '1';
    const none = { min: null, max: null };
    const field = (valueType: string, limits: object) =>
      ({ idShort: 'Value', modelType: 'Property', valueType, ...limits }) as UIElementSchema;
    expect(asDouble(digits)).toBe(Infinity);
    // A field as a parsed schema gives it, with limits that are empty.
    expect(limitError(field('xs:string', { constraints: none }), digits)).toBeNull();
    expect(limitError(field('xs:double', { constraints: none }), digits)).toBeNull();
    expect(compareForType(undefined, digits, null)).toBeNull();
    // A field with a limit and the other forms of a double, in shorter text.
    const shorter = digits.slice(0, 200_000);
    expect(
      limitError(field('xs:double', { allowedRange: { min: null, max: '63' } }), shorter)
    ).toBe('Must be at most 63');
    expect(asDouble(split)).toBe(Infinity);
    expect(asDouble(`-${shorter}.${shorter}e${shorter}`)).toBe(-Infinity);
    expect(asDouble(shorter + 'x')).toBeNull();
    expect(asDouble(split + '_')).toBeNull();
    expect(compareEnds('xs:float', shorter, split)).toBe(0);
  });

  it('orders a double against a limit as the doubles both round to', () => {
    expect(compareForType('xs:double', '0.30000000000000001', '0.3')).toBe(0);
    expect(compareForType('xs:decimal', '0.30000000000000001', '0.3')).toBe(1);
    expect(compareForType('xs:double', '0.3', '0.30000000000000001')).toBe(0);
    expect(compareForType('xs:decimal', '0.3', '0.30000000000000001')).toBe(-1);
    expect(compareForType('xs:float', ABOVE_SAFE, '9007199254740992')).toBe(0);
    expect(compareForType('xs:long', ABOVE_SAFE, '9007199254740992')).toBe(1);
    expect(compareForType(undefined, ABOVE_SAFE, '9007199254740992')).toBe(0);
    expect(compareForType('xs:double', '0.30000000000000004', '0.3')).toBe(1);
    expect(compareForType('xs:double', 0.1, 0.2)).toBe(-1);
    // A limit beyond every double holds nothing back.
    expect(compareForType('xs:double', '1e5000', '1e400')).toBe(0);
    expect(compareForType('xs:double', '1e308', '1e400')).toBe(-1);
    expect(compareForType('xs:double', '-1e5000', '-1e400')).toBe(0);
    expect(compareForType('xs:double', '1e5000', '1e308')).toBe(1);
  });

  it('is null when the value or the limit of a double is no number', () => {
    expect(compareForType('xs:double', 'x', '1')).toBeNull();
    expect(compareForType('xs:double', '', '1')).toBeNull();
    expect(compareForType('xs:double', 'nan', '1')).toBeNull();
    expect(compareForType('xs:double', '1', null)).toBeNull();
    expect(compareForType('xs:double', '1', 'x')).toBeNull();
    // A limit is a number the server reads exactly, or no limit.
    expect(compareForType('xs:double', '1', 'inf')).toBeNull();
    expect(compareForType('xs:double', '1', '1_0')).toBeNull();
  });

  it('orders the ends of a Range as their type is written', () => {
    expect(compareEnds('xs:double', '0.30000000000000001', '0.3')).toBe(0);
    expect(compareEnds('xs:decimal', '0.30000000000000001', '0.3')).toBe(1);
    expect(compareEnds('xs:double', ABOVE_SAFE, '9007199254740992')).toBe(0);
    expect(compareEnds('xs:unsignedLong', ABOVE_SAFE, '9007199254740992')).toBe(1);
    expect(compareEnds('xs:double', '0.30000000000000004', '0.3')).toBe(1);
    expect(compareEnds('xs:double', '1', '2')).toBe(-1);
    expect(compareEnds('xs:float', ABOVE_SAFE, '9007199254740992')).toBe(0);
    expect(compareEnds('xs:float', '0.30000000000000001', '0.3')).toBe(0);
    expect(compareEnds('xs:string', ABOVE_SAFE, '9007199254740992')).toBe(0);
    expect(compareEnds('xs:double', '1e5000', '1e308')).toBe(1);
    expect(compareEnds('xs:double', '1e5000', '9'.repeat(400))).toBe(0);
    expect(compareEnds('xs:double', '-inf', '1')).toBe(-1);
    expect(compareEnds('xs:double', '', '1')).toBeNull();
    expect(compareEnds('xs:double', '1', undefined)).toBeNull();
    expect(compareEnds('xs:long', '', '1')).toBeNull();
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

  it('applies no limits of a value type that is not text', () => {
    // A schema from elsewhere may carry anything where the type belongs.
    for (const valueType of [5, {}, [], true]) {
      const schema = field({ valueType: valueType as unknown as string });
      expect(limitError(schema, '99999999999999999999')).toBeNull();
    }
    const limited = field({
      valueType: 5 as unknown as string,
      allowedRange: { min: '0', max: '5' },
    });
    expect(limitError(limited, '6')).toBe('Must be at most 5');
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

// SPDX-License-Identifier: MPL-2.0
/**
 * Numbers in the classic editor, without rounding.
 *
 * A JavaScript number holds every integer only up to 2^53. `9007199254740993`
 * becomes `9007199254740992`, and so does any xs:long or xs:unsignedLong near
 * its limit. Numbers are therefore read and compared digit by digit, and a
 * value the browser cannot hold exactly stays the text the user typed.
 *
 * The server checks every value again. These checks only give early feedback.
 */

/** A finite decimal number: `-12.5` is `{ negative: true, whole: '12', fraction: '5' }`. */
export interface ExactNumber {
  negative: boolean;
  /** Digits before the point, without leading zeros. Empty for less than one. */
  whole: string;
  /** Digits after the point, without trailing zeros. */
  fraction: string;
}

/** The server reads no number with more digits than this before or after the point. */
export const MAX_DIGITS = 4300;

/**
 * The server reads no exponent beyond this, so that a short text cannot stand
 * for a long number. Every finite xs:double lies within it.
 */
export const MAX_EXPONENT = 400;

const NUMBER = /^([+-]?)([0-9]*)(?:\.([0-9]*))?(?:[eE]([+-]?[0-9]{1,6}))?$/;

// What Python's str.strip removes. String.prototype.trim also removes U+FEFF
// and keeps U+001C to U+001F and U+0085, so it would read other texts as
// numbers than the server does.
function isSpace(code: number): boolean {
  return (
    (code >= 0x09 && code <= 0x0d) ||
    (code >= 0x1c && code <= 0x20) ||
    code === 0x85 ||
    code === 0xa0 ||
    code === 0x1680 ||
    (code >= 0x2000 && code <= 0x200a) ||
    code === 0x2028 ||
    code === 0x2029 ||
    code === 0x202f ||
    code === 0x205f ||
    code === 0x3000
  );
}

/** Remove the space around a value that the server removes. */
export function stripSpace(text: string): string {
  let start = 0;
  let end = text.length;
  while (start < end && isSpace(text.charCodeAt(start))) start += 1;
  while (end > start && isSpace(text.charCodeAt(end - 1))) end -= 1;
  return text.slice(start, end);
}

/**
 * Read a number exactly. Returns null for a blank, for text that is not a
 * plain or scientific decimal number, for Infinity and NaN, for a number
 * longer than the server reads, and for an exponent beyond `MAX_EXPONENT`.
 */
export function exactNumber(value: unknown): ExactNumber | null {
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) return null;
  } else if (typeof value !== 'string') {
    return null;
  }
  const text = stripSpace(String(value));
  if (!text || text.length > MAX_DIGITS + 2) return null;
  const match = NUMBER.exec(text);
  if (!match || (!match[2] && !match[3])) return null;
  const exponent = Number(match[4] ?? 0);
  if (Math.abs(exponent) > MAX_EXPONENT) return null;
  // Places after the point as written, zeros at the end included, as the server counts them.
  if ((match[3] ?? '').length - exponent > MAX_DIGITS) return null;

  const digits = match[2] + (match[3] ?? '');
  const point = match[2].length + exponent;

  let whole: string;
  let fraction: string;
  if (point <= 0) {
    whole = '';
    fraction = '0'.repeat(-point) + digits;
  } else if (point >= digits.length) {
    whole = digits + '0'.repeat(point - digits.length);
    fraction = '';
  } else {
    whole = digits.slice(0, point);
    fraction = digits.slice(point);
  }
  whole = whole.replace(/^0+/, '');
  // Counted from the end. As a pattern, a run of zeros that stops short of
  // the end was tried again from each of its zeros.
  let end = fraction.length;
  while (end > 0 && fraction.charCodeAt(end - 1) === 48) end -= 1;
  fraction = fraction.slice(0, end);
  if (whole.length > MAX_DIGITS) return null;
  return { negative: match[1] === '-' && (whole !== '' || fraction !== ''), whole, fraction };
}

function compareMagnitude(a: ExactNumber, b: ExactNumber): number {
  if (a.whole.length !== b.whole.length) return a.whole.length < b.whole.length ? -1 : 1;
  if (a.whole !== b.whole) return a.whole < b.whole ? -1 : 1;
  if (a.fraction === b.fraction) return 0;
  // Digit strings of unequal length compare correctly after the point.
  return a.fraction < b.fraction ? -1 : 1;
}

/** Order two numbers: negative when `a` is smaller, zero when they are equal. */
export function compareExact(a: ExactNumber, b: ExactNumber): number {
  if (a.negative !== b.negative) return a.negative ? -1 : 1;
  const order = compareMagnitude(a, b);
  return a.negative ? -order : order;
}

/** Write a number in plain digits: `1e2` is `100` and `0.50` is `0.5`. */
export function plainNumber(number: ExactNumber): string {
  return (
    (number.negative ? '-' : '') +
    (number.whole || '0') +
    (number.fraction ? `.${number.fraction}` : '')
  );
}

/**
 * Order a form value against a limit. Returns null when either is not a
 * number. A value too large to read exactly is taken as infinite, as the
 * server does, so that `1e5000` still exceeds every maximum.
 */
export function compareToLimit(value: unknown, limit: unknown): number | null {
  const bound = exactNumber(limit);
  if (!bound) return null;
  const exact = exactNumber(value);
  if (exact) return compareExact(exact, bound);
  if (typeof value !== 'string' && typeof value !== 'number') return null;
  const text = stripSpace(String(value));
  if (!text) return null;
  const rounded = Number(text);
  if (rounded === Infinity) return 1;
  if (rounded === -Infinity) return -1;
  const approximate = exactNumber(rounded);
  return approximate ? compareExact(approximate, bound) : null;
}

/**
 * Whether a value of the type is written out digit for digit. That holds for
 * the integer types and for xs:decimal. A value of any other type is written
 * as the double it rounds to, and is held to its limits as that double.
 */
export function keepsEveryDigit(valueType: string | null | undefined): boolean {
  const name = typeof valueType === 'string' ? valueType.toLowerCase() : '';
  return integerLimits(valueType) !== null || name.includes('int') || name.includes('decimal');
}

/**
 * Where a run of digits ends that begins at `from`: digits with single
 * underscores between them. Returns `from` when no digit stands there.
 */
function digitsEnd(text: string, from: number): number {
  let at = from;
  for (;;) {
    const code = text.charCodeAt(at);
    if (code >= 48 && code <= 57) {
      at += 1;
    } else if (code === 95 && at > from && isDigit(text.charCodeAt(at + 1))) {
      at += 2;
    } else {
      return at;
    }
  }
}

function isDigit(code: number): boolean {
  return code >= 48 && code <= 57;
}

/**
 * Whether text is a number as the server reads a double: a sign, digits
 * with a point before, between or after them, and an exponent. Read from
 * left to right in one pass, so that text of any length takes time in
 * proportion to its length and no more memory: a pattern ran out of stack
 * on some millions of digits.
 */
function isDoubleText(text: string): boolean {
  let at = text[0] === '+' || text[0] === '-' ? 1 : 0;
  const whole = digitsEnd(text, at);
  let digits = whole > at;
  at = whole;
  if (text[at] === '.') {
    const places = digitsEnd(text, at + 1);
    digits = digits || places > at + 1;
    at = places;
  }
  if (!digits) return false;
  if (text[at] === 'e' || text[at] === 'E') {
    const start = text[at + 1] === '+' || text[at + 1] === '-' ? at + 2 : at + 1;
    at = digitsEnd(text, start);
    if (at === start) return false;
  }
  return at === text.length;
}

const INFINITE = /^[+-]?(?:inf|infinity)$/i;

/**
 * A form value as the double it rounds to, or null when it is no number.
 * Reads what the server reads as one. The server decides.
 */
export function asDouble(value: unknown): number | null {
  if (typeof value === 'number') return Number.isNaN(value) ? null : value;
  if (typeof value !== 'string') return null;
  const text = stripSpace(value);
  if (isDoubleText(text)) return Number(text.includes('_') ? text.replace(/_/g, '') : text);
  if (INFINITE.test(text)) return text.startsWith('-') ? -Infinity : Infinity;
  return null;
}

/**
 * Order a form value against a limit as the type of the value is written:
 * digit for digit, or as the doubles that both round to. Returns null when
 * either is not a number.
 */
export function compareForType(
  valueType: string | null | undefined,
  value: unknown,
  limit: unknown
): number | null {
  if (keepsEveryDigit(valueType)) return compareToLimit(value, limit);
  const bound = exactNumber(limit);
  // Without a limit the value is not read at all.
  if (!bound) return null;
  const double = asDouble(value);
  if (double === null) return null;
  const other = Number(plainNumber(bound));
  return double < other ? -1 : double > other ? 1 : 0;
}

/**
 * Order the two ends of a Range as their type is written. Returns null when
 * either is not a number.
 */
export function compareEnds(
  valueType: string | null | undefined,
  end: unknown,
  other: unknown
): number | null {
  if (keepsEveryDigit(valueType)) return compareToLimit(end, other);
  const [a, b] = [asDouble(end), asDouble(other)];
  if (a === null || b === null) return null;
  return a < b ? -1 : a > b ? 1 : 0;
}

/**
 * What a number input stores for the text it holds. The number, when a
 * JavaScript number holds it exactly. Otherwise the text itself, so that the
 * digits reach the server unchanged.
 */
export function numberForForm(text: string): number | string {
  const exact = exactNumber(text);
  const number = Number(text);
  const held = exactNumber(number);
  if (exact && held && compareExact(exact, held) === 0) return number;
  if (exact) return stripSpace(text);
  const parsed = parseFloat(text);
  return Number.isNaN(parsed) ? text : parsed;
}

const MAX_SAFE_INTEGER = String(Number.MAX_SAFE_INTEGER);

/**
 * Whether a form value is a whole number beyond what a JavaScript number
 * holds exactly. A validator built on JavaScript numbers cannot judge it.
 */
export function isWideInteger(value: unknown): boolean {
  const exact = exactNumber(value);
  if (!exact || exact.fraction) return false;
  return (
    exact.whole.length > MAX_SAFE_INTEGER.length ||
    (exact.whole.length === MAX_SAFE_INTEGER.length && exact.whole > MAX_SAFE_INTEGER)
  );
}

type Limits = { min: string | null; max: string | null };

/**
 * The limits of every integer type, as digits. The schema sends limits as
 * JSON numbers in `constraints`, which cannot hold those of the 64-bit types.
 */
const INTEGER_LIMITS: Record<string, Limits> = {
  'xs:integer': { min: null, max: null },
  'xs:long': { min: '-9223372036854775808', max: '9223372036854775807' },
  'xs:int': { min: '-2147483648', max: '2147483647' },
  'xs:short': { min: '-32768', max: '32767' },
  'xs:byte': { min: '-128', max: '127' },
  'xs:unsignedLong': { min: '0', max: '18446744073709551615' },
  'xs:unsignedInt': { min: '0', max: '4294967295' },
  'xs:unsignedShort': { min: '0', max: '65535' },
  'xs:unsignedByte': { min: '0', max: '255' },
  'xs:nonNegativeInteger': { min: '0', max: null },
  'xs:positiveInteger': { min: '1', max: null },
  'xs:nonPositiveInteger': { min: null, max: '0' },
  'xs:negativeInteger': { min: null, max: '-1' },
};

/** The exact limits of an integer type, or null for any other type. */
export function integerLimits(valueType: string | null | undefined): Limits | null {
  if (typeof valueType !== 'string' || !valueType) return null;
  const name = valueType.trim().replace(/^xsd:/, 'xs:');
  return Object.prototype.hasOwnProperty.call(INTEGER_LIMITS, name) ? INTEGER_LIMITS[name] : null;
}

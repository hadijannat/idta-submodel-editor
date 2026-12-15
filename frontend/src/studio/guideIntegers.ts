// The labels and validation share the same limits. Digit strings avoid
// rounding 64-bit integers or constructing a BigInt from a long pasted value.
type Limits = { min?: string; max?: string };
const limits = new Map<string, Limits>([
  ['xs:integer', {}],
  ['xs:positiveInteger', { min: '1' }],
  ['xs:nonNegativeInteger', { min: '0' }],
  ['xs:long', { min: '-9223372036854775808', max: '9223372036854775807' }],
  ['xs:int', { min: '-2147483648', max: '2147483647' }],
  ['xs:short', { min: '-32768', max: '32767' }],
  ['xs:unsignedLong', { min: '0', max: '18446744073709551615' }],
  ['xs:unsignedInt', { min: '0', max: '4294967295' }],
  ['xs:unsignedShort', { min: '0', max: '65535' }],
]);

function exceeds(digits: string, maximum: string) {
  return digits.length > maximum.length || (digits.length === maximum.length && digits > maximum);
}

// Studio's AAS engines convert fixed-width values using Python's int().
// Count the original characters before trimming leading zeros, excluding the sign.
function excessiveDigits(type: string | undefined, value: string | undefined) {
  return !!(
    type &&
    limits.get(type)?.max &&
    value &&
    value.length > 4300 + Number(value.startsWith('+') || value.startsWith('-'))
  );
}

export function lengthHint(
  type: string | undefined,
  value: string | undefined,
  t: (en: string, de: string) => string
) {
  if (value && excessiveDigits(type, value) && /^[+-]?[0-9]+$/.test(value))
    return t(
      'Use at most 4300 digits. Remove leading zeros and check the allowed range.',
      'Höchstens 4300 Ziffern eingeben. Führende Nullen entfernen und den Wertebereich prüfen.'
    );
}

export function invalidInteger(type: string | undefined, value: string | undefined) {
  if (!type || value === undefined) return false;
  const rule = limits.get(type);
  if (!rule) return false;
  if (excessiveDigits(type, value) || !/^[+-]?[0-9]+$/.test(value)) return true;
  // Match aas-core's lexical form for unsigned types, including exactly -0.
  if (value.startsWith('-') && rule.min === '0') return value !== '-0';
  if (!rule.min) return false;
  const digits = value.replace(/^[+-]?0*/, '') || '0';
  if (rule.min === '1') return value.startsWith('-') || digits === '0';
  if (!rule.max) return false;
  return exceeds(digits, value.startsWith('-') ? rule.min.slice(1) : rule.max);
}

export function integerHint(type: string | undefined, t: (en: string, de: string) => string) {
  const rule = type && limits.get(type);
  if (!rule) return;
  if (rule.max)
    return (
      t('Enter a whole number in this range · ', 'Ganze Zahl in diesem Bereich eingeben · ') +
      rule.min +
      ' – ' +
      rule.max
    );
  if (rule.min === '0')
    return t('Enter a whole number of zero or more.', 'Eine ganze Zahl ab null eingeben.');
  if (rule.min === '1')
    return t('Enter a whole number of one or more.', 'Eine ganze Zahl ab eins eingeben.');
  return t('Enter a whole number.', 'Eine ganze Zahl eingeben.');
}

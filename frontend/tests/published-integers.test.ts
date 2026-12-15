// @vitest-environment node
import { expect, it } from 'vitest';
import { guideTree, ensureSlot, outsideBounds } from '../src/studio/guideTree';
import { instanceOf } from '../src/studio/model';
import { guide } from './publishedFixtures';

it.each([
  [
    '02017@1.2.2',
    'iolv_byteOffset',
    'value',
    ['-0', '0', '+001', '900719925474099300001'],
    ['1.5', '-1', '1e2'],
  ],
  ['02011@1.0.3', 'AspectNumber', 'value', ['0', '+00065535'], ['65536', '-3', '1.5']],
  ['02076@1.0.3', 'modulationNumber', 'min', ['0', '1'], ['-1', '1.5']],
  ['02076@1.0.3', 'modulationNumber', 'max', ['2', '3'], ['-1', '2.0']],
] as const)('checks %s %s.%s without template bounds', (code, name, key, good, bad) => {
  const g = guide(code);
  const sm = instanceOf(g);
  const tree = () => guideTree(g.plan.root, sm, 0);
  const slot = tree().all.find((s) => s.field.element.idShort === name);
  if (!slot) throw new Error(name);
  expect(slot.field.bounds).toBeUndefined();
  const item = ensureSlot(sm, slot);
  const missing = () => tree().missing.some((s) => s.item === item);
  if (key !== 'value') item[key === 'min' ? 'max' : 'min'] = key === 'min' ? '2' : '1';
  for (const value of bad) {
    item[key] = value;
    expect(missing(), value).toBe(true);
    expect(item[key]).toBe(value);
  }
  for (const value of good) {
    item[key] = value;
    expect(missing(), value).toBe(false);
    expect(item[key]).toBe(value);
  }
});

it.each([
  ['integer', '99999999999999999999999999', '-1.0'],
  ['positiveInteger', '+0001', '0'],
  ['nonNegativeInteger', '-0', '-00'],
  ['long', '-9223372036854775808', '-9223372036854775809'],
  ['long', '9223372036854775807', '9223372036854775808'],
  ['unsignedLong', '18446744073709551615', '18446744073709551616'],
  ['int', '-2147483648', '2147483648'],
  ['unsignedInt', '4294967295', '4294967296'],
  ['short', '32767', '-32769'],
  ['unsignedShort', '00065535', '65536'],
])('respects %s without rounding or losing precision', (type, good, bad) => {
  const element = { modelType: 'Property', valueType: 'xs:' + type };
  const field = { element, minimum: 0 };
  expect(outsideBounds(field, element)).toBe(false);
  for (const value of [bad, '0.5', '2e3', '1_2', '+', ' 1', '12\n', '٢', ''])
    expect(outsideBounds(field, { ...element, value }), value).toBe(true);
  expect(outsideBounds(field, { ...element, value: good })).toBe(false);
});

it.each(['short', 'int', 'long', 'unsignedShort', 'unsignedInt', 'unsignedLong'])(
  'counts fixed-width %s digits before removing leading zeros, excluding the sign',
  (kind) => {
    const element = { modelType: 'Range', valueType: 'xs:' + kind };
    const field = { element, minimum: 0 };
    const min = '+' + '0'.repeat(4299) + '1';
    const max = '+' + '0'.repeat(4300) + '1';
    expect(outsideBounds(field, { ...element, min })).toBe(false);
    expect(outsideBounds(field, { ...element, min, max })).toBe(true);
    element.valueType = 'xs:integer';
    expect(outsideBounds(field, { ...element, min, max })).toBe(false);
  }
);

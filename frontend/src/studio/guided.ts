import { append, children, langValues, lookup, setText, textOf } from './model';
import type { Element, Submodel } from './types';

export function filled(element?: Element) {
  return !!textOf(element).trim() || langValues(element).some((v) => !!v.text.trim());
}
export function variableKey(spec: Element) {
  return textOf(lookup(spec, 'key'));
}

// Copy only the standard abbreviation. Current values and comments belong to the supplier.
export function addVariable(sm: Submodel, spec: Element) {
  if (!spec.idShort || lookup(sm, spec.idShort)) throw new Error('Variable already included.');
  append(sm, spec);
  const added = lookup(sm, spec.idShort)!;
  setText(lookup(added, 'key')!, variableKey(spec));
}

export function variableIssue(group: Element, spec: Element, name: string) {
  const item = lookup(group, name);
  if (!filled(item)) return 'missing';
  const value = textOf(item);
  if (name === 'key' && value !== variableKey(spec)) return 'key';
  if (name !== 'currentValue') return;
  const type = lookup(spec, name)?.valueType;
  if (type === 'xs:decimal' && !/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/.test(value)) return 'decimal';
  if (
    type === 'xs:duration' &&
    !/^-?P(?=\d|T\d)(?:\d+Y)?(?:\d+M)?(?:\d+D)?(?:T(?=\d)(?:\d+H)?(?:\d+M)?(?:\d+(?:\.\d{1,12})?S)?)?$/.test(
      value
    )
  )
    return 'duration';
}

export function materialValues(sm: Submodel, template: Submodel) {
  const group = lookup(sm, 'MaterialSystemProperties');
  const spec = lookup(template, 'MaterialSystemProperties')!;
  return children(spec).filter((field) => filled(lookup(group, field.idShort!))).length;
}

// Review paths use either model indices or names such as Markings[1].MarkingFile.
// If the field itself is absent, focus its closest existing container.
export function fieldIndices(sm: Submodel, path: string) {
  let node: Element = sm;
  const indices: number[] = [];
  function descend(i: number) {
    const next = children(node)[i];
    if (!next) return false;
    indices.push(i);
    node = next;
    return true;
  }
  const relative = path.replace(/^(?:environment\.)?submodels\[\d+\]\.?/, '');
  for (const token of relative.split('.')) {
    const numeric = /^(?:submodelElements|submodel_elements|value)\[(\d+)\]$/.exec(token);
    if (numeric) {
      if (!descend(Number(numeric[1]))) break;
      continue;
    }
    const row = /^(.+)\[(\d+)\]$/.exec(token);
    const key = row ? row[1] : token;
    if (!descend(children(node).findIndex((child) => child.idShort === key))) break;
    if (row && (node.modelType !== 'SubmodelElementList' || !descend(Number(row[2])))) break;
  }
  return indices;
}

export const fieldId = (index: number, path: number[]) =>
  path.length ? 'element-' + index + '-' + path.join('-') : '';

export function fieldTarget(sm: Submodel, index: number, path: string) {
  return fieldId(index, fieldIndices(sm, path));
}

// IDTA 02066 §1.6.3 lists these quantity units. The v1.0.1 files omit the unit
// definitions, so use explicit external QUDT references only on user selection.
export const quantityUnits = [
  ['NUM', 'Pieces', 'Stück'],
  ['KiloGM', 'kg', 'kg'],
  ['M2', 'm²', 'm²'],
  ['M', 'm', 'm'],
  ['L', 'L', 'L'],
  ['M3', 'm³', 'm³'],
] as const;
const qudt = 'http://qudt.org/vocab/unit/';

// An imported, richer definition or an unrelated supplemental reference stays intact.
export function quantityUnit(field: Element) {
  const refs = field.supplementalSemanticIds;
  if (!refs?.length) return '';
  const [ref] = refs;
  const key = ref?.keys?.[0];
  if (!key) return null;
  if (
    refs.length !== 1 ||
    ref.type !== 'ExternalReference' ||
    Object.keys(ref).length !== 2 ||
    ref.keys.length !== 1 ||
    key.type !== 'GlobalReference' ||
    Object.keys(key).length !== 2
  )
    return null;
  return quantityUnits.find(([unit]) => key.value === qudt + unit)?.[0] ?? null;
}

export function setQuantityUnit(field: Element, unit: string) {
  if (
    field.idShort !== 'currentValue' ||
    field.valueType !== 'xs:decimal' ||
    quantityUnit(field) === null ||
    (unit && !quantityUnits.some(([id]) => id === unit))
  )
    throw new Error('Cannot replace this unit.');
  if (unit)
    field.supplementalSemanticIds = [
      { type: 'ExternalReference', keys: [{ type: 'GlobalReference', value: qudt + unit }] },
    ];
  else delete field.supplementalSemanticIds;
}

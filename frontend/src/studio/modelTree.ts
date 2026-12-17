import type { Element, LangString, Submodel } from './types';

export const children = (e: Element): Element[] =>
  e.modelType === 'Submodel'
    ? ((e as Submodel).submodelElements ?? [])
    : e.modelType === 'Entity'
      ? (e.statements ?? [])
      : e.modelType === 'SubmodelElementList' || e.modelType === 'SubmodelElementCollection'
        ? ((e.value as Element[] | undefined) ?? [])
        : [];
export const isGroup = (e: Element) =>
  ['Submodel', 'SubmodelElementCollection', 'SubmodelElementList', 'Entity'].includes(e.modelType);
export const required = (e?: Element) =>
  !!e?.qualifiers?.some(
    (q) => q.type === 'SMT/Cardinality' && (q.value === 'One' || q.value === 'OneToMany')
  );
export const resolve = (root: Element | undefined, path: number[]) =>
  path.reduce<Element | undefined>((node, index) => node && children(node)[index], root);
export function fields(root?: Element, path: number[] = []): { node: Element; path: number[] }[] {
  return root
    ? children(root).flatMap((node, i) => {
        const next = [...path, i];
        return [{ node, path: next }, ...fields(node, next)];
      })
    : [];
}
const addressFields = new Set(['StreetName', 'StreetNo', 'PostalCode', 'CityName', 'CountryCode']);
const markingFields = new Set([
  'TypeOfConformityRegulation',
  'IdentifierOfCertificate',
  'CertificateSupplement',
  'DateOfIssue',
  'EndOfValidity',
  'MarkingFile',
  'AdditionalMarkingText',
]);

// Guided fields refer to the product, its address and its first marking. A nested
// component may legally reuse the same idShort in a completely different scope.
export function lookup(root: Element | undefined, id: string): Element | undefined {
  if (!root) return;
  let parent = root;
  if (root.modelType === 'Submodel') {
    if (addressFields.has(id)) {
      const address = children(root).find((item) => item.idShort === 'AddressInformation');
      if (address?.modelType !== 'SubmodelElementCollection') return;
      parent = address;
    } else if (markingFields.has(id)) {
      const list = children(root).find((item) => item.idShort === 'Markings');
      if (list?.modelType !== 'SubmodelElementList') return;
      const first = children(list)[0];
      if (first?.modelType !== 'SubmodelElementCollection') return;
      parent = first;
    }
  }
  return children(parent).find((item) => item.idShort === id);
}

export function textOf(e?: Element, language = 'en'): string {
  if (e?.modelType === 'MultiLanguageProperty')
    return (
      (e.value as LangString[] | undefined)?.find(
        (v) => v.language.toLowerCase() === language.toLowerCase()
      )?.text ?? ''
    );
  return typeof e?.value === 'string' ? e.value : '';
}
export const langValues = (e?: Element) =>
  (e?.modelType === 'MultiLanguageProperty' ? (e.value as LangString[] | undefined) : undefined) ??
  [];
export function setText(e: Element, value: string, language = 'en') {
  // A coded value only describes the literal for which it was supplied.
  if (textOf(e, language) !== value) delete e.valueId;
  if (e.modelType === 'MultiLanguageProperty') {
    const items = langValues(e);
    const same = items.find((row) => row.language.toLowerCase() === language.toLowerCase());
    const next = value
      ? same
        ? items.map((row) => (row === same ? { ...row, text: value } : row))
        : [...items, { language, text: value }]
      : items.filter((row) => row !== same);
    if (next.length) e.value = next;
    else delete e.value;
  } else if (value) e.value = value;
  else delete e.value;
}

export function setChildren(e: Element, values: Element[]) {
  if (e.modelType === 'Submodel') {
    if (values.length) (e as Submodel).submodelElements = values;
    else delete (e as Submodel).submodelElements;
  } else if (e.modelType === 'Entity') {
    if (values.length) e.statements = values;
    else delete e.statements;
  } else if (values.length) e.value = values;
  else delete e.value;
}

export function walk(
  value: unknown,
  visit: (node: Record<string, unknown>) => void,
  skip?: Set<string>
) {
  if (Array.isArray(value)) value.forEach((v) => walk(v, visit, skip));
  else if (value && typeof value === 'object') {
    const node = value as Record<string, unknown>;
    visit(node);
    for (const [k, v] of Object.entries(node)) if (!skip?.has(k)) walk(v, visit, skip);
  }
}

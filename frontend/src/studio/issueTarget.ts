import { plateLanguages } from './buyerRequest';
import { fieldId, fieldIndices, fieldTarget } from './guided';
import { codeOf, fields, keyFor, lookup, nameplate, resolve, textOf } from './model';
import type { Catalogue, Code, Draft, Guide, Issue, Screen, Submodel } from './types';

interface Location {
  screen: Screen;
  key: string;
  index?: number;
}
type DialogTarget = { dialog: 'inspect' | 'definitions' | 'buyer' | 'add'; code?: Code };

const groups: Record<Exclude<Screen, 'fields' | 'structure'>, string[]> = {
  maker: [
    'ManufacturerName',
    'CityName',
    'PostalCode',
    'CountryCode',
    'StreetName',
    'StreetNo',
    'ManufacturerId',
  ],
  product: [
    'TypeNameOfProduct',
    'SerialNumber',
    'UniqueProductIdentifier',
    'ModelNameOfProduct',
    'ArticleNumber',
    'DateOfManufacture',
    'CountryOfOrigin',
    'ProductTypeId',
    'OrderCodeOfProduct',
  ],
  files: [
    'CompanyLogo',
    'MarkingFile',
    'Markings',
    'TypeOfConformityRegulation',
    'IdentifierOfCertificate',
    'DateOfIssue',
    'EndOfValidity',
  ],
  identity: ['shell', 'asset', 'kind', 'source'],
};
export function destination(key: string): Screen {
  if (/^submodels\[\d+\]\.id$/.test(key)) return 'identity';
  if (/^submodels\[\d+\]/.test(key) || key.startsWith('Markings[')) return 'fields';
  if (key.startsWith('TypeNameOfProduct.')) return 'product';
  const normalized = key.split('.').pop() || key;
  return (
    (Object.entries(groups).find(([, ids]) => ids.includes(normalized))?.[0] as Screen) ?? 'fields'
  );
}

type LocalIssue = Pick<Issue, 'message' | 'group'> & { key: string };

export function indexIssues(issues: LocalIssue[]) {
  const first = new Map<string, LocalIssue>();
  const counts = new Map<Screen, number>();
  const groups = new Map<string, LocalIssue[]>();
  for (const item of issues) {
    if (!first.has(item.key)) first.set(item.key, item);
    const screen = destination(item.key);
    counts.set(screen, (counts.get(screen) ?? 0) + 1);
    const entries = groups.get(item.group);
    if (entries) entries.push(item);
    else groups.set(item.group, [item]);
  }
  return { first, counts, groups };
}

export function missingTemplate(catalogue: Catalogue, path: string) {
  if (Object.prototype.hasOwnProperty.call(catalogue, path)) return path as Code;
  const match = Object.values(catalogue).find((template) => template.number === path);
  return match && keyFor(match);
}

// A published plan uses its full model path. The material and KPI editors
// identify repeated fields by their element indices instead.
function guidedLocation(
  sub: Submodel,
  guide: Guide | undefined,
  path: string,
  index: number
): Location | undefined {
  if (guide && 'key' in guide) return { index, screen: 'fields', key: path };
  if (guide?.number === '02034' || guide?.number === '02066')
    return { index, screen: 'fields', key: fieldTarget(sub, index, path) };
}

function guideOf(catalogue: Catalogue, sub: Submodel) {
  const code = codeOf(catalogue, sub);
  return code && catalogue[code];
}

function plateIndex(draft: Draft) {
  const plate = nameplate(draft);
  return plate ? draft.environment.submodels?.indexOf(plate) : undefined;
}

export function fieldLocation(draft: Draft, catalogue: Catalogue, key: string): Location {
  if (key.startsWith('Markings[')) {
    const index = plateIndex(draft);
    if (index !== undefined) {
      const sub = draft.environment.submodels?.[index];
      if (sub) return { screen: 'fields', index, key: fieldTarget(sub, index, key) };
    }
  }
  const screen = destination(key);
  const match = /^submodels\[(\d+)\]/.exec(key);
  if (match && screen === 'fields') {
    const index = Number(match[1]);
    const sub = draft.environment.submodels?.[index];
    if (sub)
      return (
        guidedLocation(sub, guideOf(catalogue, sub), key, index) ?? {
          screen,
          index,
          key: fieldTarget(sub, index, key),
        }
      );
  }
  return { screen, key, index: screen === 'identity' ? undefined : plateIndex(draft) };
}

export function reviewTarget(
  draft: Draft,
  catalogue: Catalogue,
  item: Issue
): Location | DialogTarget {
  const { group, path } = item;
  const missing = missingTemplate(catalogue, path);
  if (missing) return { dialog: 'add', code: missing };
  if (group === 'buyer' && !path) return { dialog: 'buyer' };
  if (path === 'definitions') return { dialog: 'definitions' };
  if (
    group === 'reader' ||
    path.endsWith('administration.templateId') ||
    path.startsWith('$.') ||
    path.startsWith('/')
  )
    return { dialog: 'inspect' };
  if (group === 'identity') return { screen: 'identity', key: path };
  if (group === 'input') return { screen: 'maker', index: 0, key: '' };
  const index = Number(path.match(/submodels\[(\d+)\]/)?.[1] ?? plateIndex(draft) ?? 0);
  const sub = draft.environment.submodels?.[index];
  if (!sub) return { dialog: 'inspect' };
  const guide = guideOf(catalogue, sub);
  const guided = guidedLocation(sub, guide, path, index);
  if (guided) return guided;
  const indices = fieldIndices(sub, path);
  const field = indices.length ? resolve(sub, indices) : undefined;
  const name = path.startsWith('TypeNameOfProduct.')
    ? path
    : (field?.idShort ?? path.split('.').pop() ?? '');
  if (guide?.number === '02006') {
    // The short form edits only the first marking. Route other occurrences to the tree.
    if (
      field &&
      (!field.idShort ||
        lookup(sub, field.idShort) !== field ||
        (field.idShort === 'Markings' && path.includes('Markings[')))
    ) {
      return { screen: 'fields', index, key: fieldId(index, indices) };
    }
    const screen = destination(name);
    if (group === 'buyer' && (screen === 'maker' || screen === 'product' || screen === 'files')) {
      const missingLanguage = plateLanguages(draft.buyer, name).find(
        (lang) => !textOf(field, lang).trim()
      );
      if (missingLanguage && (name === 'TypeNameOfProduct' || missingLanguage !== 'en'))
        return { screen, index, key: name + '.' + missingLanguage };
    }
    if (screen === 'maker' || screen === 'product' || screen === 'files')
      return { screen, index, key: name };
    if (group === 'files') return { screen: 'files', index, key: name };
  }
  return {
    screen: 'fields',
    index,
    key: fields(sub).some((f) => f.node.idShort === name) ? name : '',
  };
}

import { indexIdentities, quickIssues } from './catalogue';
import { titles } from './language';
import { searchText } from './libraryIndex';
import {
  children,
  codeOf,
  identities,
  langValues,
  lookup,
  nameplate,
  textOf,
  titleFor,
} from './model';
import type { Catalogue, Draft, Element } from './types';

export type ProductScope = 'all' | 'input' | 'pending' | 'ready';

function addFields(terms: (string | undefined)[], root: Element | undefined, keys: string[]) {
  if (!root) return;
  for (const key of keys) {
    const field = lookup(root, key);
    if (field?.modelType === 'MultiLanguageProperty') {
      for (const value of langValues(field)) terms.push(value.text);
    } else {
      terms.push(textOf(field));
    }
  }
}

// Build searchable terms once per draft list, including identifiers that may
// be hidden on cards at narrow widths. A quick check is never an export review.
export function indexProducts(drafts: Draft[], catalogue: Catalogue) {
  const owners = indexIdentities(drafts);
  return drafts
    .slice()
    .sort((a, b) => b.updated - a.updated)
    .map((d) => {
      const issues = quickIssues(d, owners, catalogue);
      const plate = nameplate(d);
      const terms = [d.label, d.buyer?.name, ...identities(d)];
      addFields(terms, plate, [
        'SerialNumber',
        'ArticleNumber',
        'UniqueProductIdentifier',
        'ProductTypeId',
        'OrderCodeOfProduct',
        'TypeNameOfProduct',
        'ModelNameOfProduct',
        'ManufacturerName',
      ]);
      let pending = false;
      for (const sm of d.environment.submodels ?? []) {
        const code = codeOf(catalogue, sm);
        if (!code) {
          terms.push(titleFor(catalogue, sm));
          continue;
        }
        const guide = catalogue[code];
        pending ||= 'key' in guide && !guide.plan;
        terms.push('IDTA ' + guide.number, ...titles(guide));
        if (code === '02034') {
          const material = lookup(sm, 'MaterialSystemProperties');
          addFields(terms, material, ['MaterialNumber', 'ProductName']);
        }
        if (code === '02066') {
          for (const group of children(sm)) terms.push(textOf(lookup(group, 'key')));
        }
      }
      const status: Exclude<ProductScope, 'all'> = issues.length
        ? 'input'
        : pending
          ? 'pending'
          : 'ready';
      return { d, issues, status, text: searchText(...terms) };
    });
}

export function filterProducts(
  rows: ReturnType<typeof indexProducts>,
  query: string,
  scope: ProductScope
) {
  const term = searchText(query).trim();
  return rows.filter((row) => (scope === 'all' || scope === row.status) && row.text.includes(term));
}

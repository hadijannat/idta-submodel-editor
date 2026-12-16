import { indexIdentities, quickIssues } from './productChecks';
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
      const primary = plate ?? d.environment.submodels?.[0];
      let heading: readonly string[] | undefined;
      let pending = false;
      for (const sm of d.environment.submodels ?? []) {
        const code = codeOf(catalogue, sm);
        if (!code) {
          const name = titleFor(catalogue, sm);
          if (sm === primary) heading = [name, name];
          terms.push(name);
          continue;
        }
        const guide = catalogue[code];
        pending ||= 'key' in guide && !guide.plan;
        const names = titles(guide);
        if (sm === primary) heading = names;
        terms.push('IDTA ' + guide.number, ...names);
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
      return {
        d,
        issues,
        status,
        heading: heading ?? ['Submodel', 'Submodel'],
        text: searchText(...terms),
      };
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

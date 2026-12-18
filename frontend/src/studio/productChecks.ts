import { requiresProductLink } from './buyerRequest';
import { caption, guideTree, type GuideTree } from './guideTree';
import { filled, materialValues, variableIssue, variableKey } from './guided';
import { children, codeOf, fields, lookup, nameplate, textOf } from './model';
import type { Catalogue, Draft } from './types';
import { isProductLink } from './webAddress';
import { identities, linksMatch, shellOf } from './modelIdentity';
import { localFileProblem } from './modelFiles';

// The service strips Python's whitespace set. String.prototype.trim also removes
// U+FEFF and keeps U+001C to U+001F and U+0085, so it would disagree at the edges.
const space =
  '[\\t-\\r\\x1c-\\x20\\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000]';
const blank = new RegExp('^' + space + '*$');
const edge = new RegExp('^' + space);
// Every character in the set is one UTF-16 unit, so only the two ends are read.
const padded = (value: string) => edge.test(value) || edge.test(value.slice(-1));

// A missing entry is unused, a draft owns a unique identifier, and null marks
// an ambiguity, including collisions across shell, asset and submodel roles.
export type IdentityIndex = ReadonlyMap<string, Draft | null>;
export function indexIdentities(drafts: Draft[]): IdentityIndex {
  const owners = new Map<string, Draft | null>();
  for (const draft of drafts) {
    for (const id of identities(draft)) owners.set(id, owners.has(id) ? null : draft);
  }
  return owners;
}

export function quickIssues(
  d: Draft,
  owners: IdentityIndex,
  catalogue: Catalogue,
  activeTree?: GuideTree
) {
  const np = nameplate(d);
  const items: {
    key: string;
    group: 'template' | 'identity' | 'buyer' | 'files' | 'input';
    message: string;
  }[] = [];
  if (np) {
    for (const [key, label] of [
      ['ManufacturerName', 'manufacturer name'],
      ['PostalCode', 'postal code'],
      ['CityName', 'city'],
      ['CountryCode', 'country code'],
    ]) {
      const el = lookup(np, key);
      const has =
        el?.modelType === 'MultiLanguageProperty'
          ? Array.isArray(el.value) &&
            el.value.some((v) => 'text' in v && typeof v.text === 'string' && v.text.trim())
          : textOf(el).trim();
      if (!has) items.push({ key, group: 'template', message: 'Enter the ' + label + '.' });
    }
    for (const key of ['CountryCode', 'CountryOfOrigin']) {
      const code = textOf(lookup(np, key));
      if (code && !/^[A-Z]{2}$/.test(code))
        items.push({ key, group: 'template', message: 'Use a two-letter uppercase country code.' });
    }
    const marking = lookup(np, 'Markings');
    if (marking)
      children(marking).forEach((item, index) => {
        for (const [key, label] of [
          ['TypeOfConformityRegulation', 'marking description'],
          ['MarkingFile', 'marking file'],
        ]) {
          if (!textOf(lookup(item, key)).trim())
            items.push({
              key: index ? 'Markings[' + index + '].' + key : key,
              group: 'template',
              message: 'Add the ' + label + ' for marking ' + (index + 1) + '.',
            });
        }
      });
    const index = d.environment.submodels!.indexOf(np);
    for (const { node: el, path: indices } of fields(np)) {
      if (el.modelType !== 'File') continue;
      const message = localFileProblem(el, d.files);
      if (message) {
        const key =
          el.idShort && lookup(np, el.idShort) === el
            ? el.idShort
            : `submodels[${index}].submodelElements[${indices.join('].value[')}]`;
        items.push({
          key,
          group: 'files',
          message,
        });
      }
    }
  }
  const subs = d.environment.submodels ?? [];
  const codes = subs.map((sm) => codeOf(catalogue, sm));
  let withMaterial = false;
  let withVariable = false;
  subs.forEach((sm, index) => {
    const code = codes[index];
    const guide = code && catalogue[code];
    if (guide && 'key' in guide && guide.plan) {
      const tree = activeTree?.top.item === sm ? activeTree : guideTree(guide.plan.root, sm, index);
      for (const field of tree.missing)
        items.push({
          key: field.path,
          group: 'template',
          message: 'Check ' + caption(field, 'en') + '.',
        });
    }
    if (code === '02034') {
      const spec = catalogue['02034'].environment.submodels![0];
      if (sm.idShort !== spec.idShort)
        items.push({
          key: 'submodels[' + index + '].idShort',
          group: 'template',
          message: 'Use the material name ' + spec.idShort + '.',
        });
      withMaterial ||= materialValues(sm, spec) > 0;
    }
    if (code !== '02066') return;
    const process = catalogue['02066'].environment.submodels![0];
    for (const group of children(sm)) {
      const spec = lookup(process, group.idShort || '');
      if (!spec) continue;
      withVariable ||= filled(lookup(group, 'currentValue'));
      for (const item of children(spec)) {
        const name = item.idShort!;
        if (variableIssue(group, spec, name))
          items.push({
            key: 'submodels[' + index + '].' + group.idShort + '.' + name,
            group: 'template',
            message: variableKey(spec) + ' · Check ' + name + '.',
          });
      }
    }
  });
  if (d.buyer) {
    if (
      !np &&
      (d.buyer.template === '02006-4.0' ||
        d.buyer.languages.length ||
        d.buyer.require.some((rule) => ['serial', 'link', 'logo', 'marking'].includes(rule)))
    )
      items.push({ key: '02006', group: 'buyer', message: 'Add Digital Nameplate v4.0.' });
    if (np) {
      for (const lang of d.buyer.languages)
        if (!textOf(lookup(np, 'TypeNameOfProduct'), lang).trim())
          items.push({
            key: 'TypeNameOfProduct.' + lang,
            group: 'buyer',
            message: 'Add the ' + lang.toUpperCase() + ' product name.',
          });
      if (
        requiresProductLink(d.buyer) &&
        !isProductLink(textOf(lookup(np, 'UniqueProductIdentifier')))
      )
        items.push({
          key: 'UniqueProductIdentifier',
          group: 'buyer',
          message: 'Enter an HTTPS product link.',
        });
      for (const rule of d.buyer.require) {
        const key = {
          serial: 'SerialNumber',
          logo: 'CompanyLogo',
          marking: 'MarkingFile',
        }[rule as string];
        if (!key) continue;
        if (!textOf(lookup(np, key)).trim())
          items.push({
            key,
            group: 'buyer',
            message: {
              serial: 'Add a serial number.',
              logo: 'Attach the company logo.',
              marking: 'Add a marking file.',
            }[rule as string]!,
          });
      }
    }
    for (const [rule, code] of [
      ['technical', '02003'],
      ['handover', '02004'],
      ['materials', '02034'],
      ['manufacturing', '02066'],
    ] as const) {
      if (!d.buyer.require.includes(rule)) continue;
      const i = codes.findIndex((key) => key && catalogue[key].number === code);
      if (i < 0) {
        items.push({ key: code, group: 'buyer', message: 'Add ' + catalogue[code].title + '.' });
      } else if ((code === '02034' && !withMaterial) || (code === '02066' && !withVariable)) {
        items.push({
          key: 'submodels[' + i + ']',
          group: 'buyer',
          message: code === '02034' ? 'Enter a material value.' : 'Enter a process variable.',
        });
      }
    }
    if (d.buyer.schemaVersion === 2) {
      const accounted = new Set<string | undefined>([...codes, ...items.map((item) => item.key)]);
      for (const { guide, version } of d.buyer.guides) {
        if (!accounted.has(guide)) {
          accounted.add(guide);
          items.push({
            key: guide,
            group: 'buyer',
            message: 'Add ' + (catalogue[guide]?.title ?? guide) + ' v' + version + '.',
          });
        }
      }
    }
  }
  // A product being edited can be newer than its entry in the saved catalogue.
  const local = indexIdentities([d]);
  const s = shellOf(d);
  const structure = d.environment.assetAdministrationShells?.length !== 1 || !s || !subs.length;
  if (structure)
    items.push({
      key: 'shell',
      group: 'identity',
      message: 'A product needs one shell and at least one submodel.',
    });
  const ids = [
    s?.id,
    s?.assetInformation.globalAssetId,
    ...(d.environment.submodels ?? []).map((sm) => sm.id),
  ];
  ids.forEach((value, i) => {
    const key = i === 0 ? 'shell' : i === 1 ? 'asset' : 'submodels[' + (i - 2) + '].id';
    if (!value || blank.test(value))
      items.push({ key, group: 'identity', message: 'Provide a unique identifier.' });
    else if (padded(value))
      items.push({ key, group: 'identity', message: 'Remove spaces around this identifier.' });
    else if (local.get(value) === null || (owners.has(value) && owners.get(value)?.id !== d.id))
      items.push({ key, group: 'identity', message: 'This ID is already in use.' });
    else if (
      value.includes('/SubmodelTemplate/') ||
      /admin-shell.io\/idta\/(asset|aas)\/(DigitalNameplate|TechnicalData|HandoverDocumentation)\/\d/.test(
        value
      )
    )
      items.push({ key, group: 'identity', message: 'Replace this template ID.' });
  });
  // Report a problem with an ID before the links that depend on it.
  if (!structure && s && !linksMatch(s, subs))
    items.push({
      key: 'shell',
      group: 'identity',
      message: 'Relink the shell to these submodels.',
    });
  if (subs.some((sm) => sm.kind === 'Template'))
    items.push({
      key: 'shell',
      group: 'identity',
      message: 'Create a product instance before delivery.',
    });
  d.importIssues?.forEach((message) => items.push({ key: 'source', group: 'input', message }));
  return items;
}

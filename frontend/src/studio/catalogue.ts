import {
  assureField,
  changeId,
  children,
  codeOf,
  createDraft,
  examples,
  fields,
  identities,
  lookup,
  nameplate,
  partPath,
  putFile,
  semantic,
  setText,
  shellOf,
  textOf,
} from './model';
import { attachment, exampleFile, upload } from './api';
import { caption, guideTree, type GuideTree } from './guideTree';
import { filled, materialValues, variableIssue, variableKey } from './guided';
import type { Buyer, Catalogue, Draft, FilePart, Mapping, Sheet } from './types';

export const columns = [
  ['unit', 'Product label', 'product', 'item', 'label', 'Produkt'],
  ['manufacturer_en', 'Manufacturer · EN', 'manufacturer', 'ManufacturerName', 'Hersteller'],
  ['manufacturer_de', 'Manufacturer · DE', 'ManufacturerName_de'],
  ['city_en', 'City · EN', 'city', 'cityName', 'Ort', 'Stadt'],
  ['postal_code', 'Postal code', 'PostalCode', 'zip', 'PLZ'],
  ['country_code', 'Country code', 'country', 'countryCode', 'Land'],
  ['product_name_en', 'Product name · EN', 'product name', 'typeNameOfProduct', 'name'],
  ['product_name_de', 'Product name · DE', 'Produktname', 'typeNameOfProduct_de'],
  ['serial_number', 'Serial number', 'serial', 'serialNumber', 'Seriennummer'],
  ['product_link', 'Product link', 'URL', 'UniqueProductIdentifier'],
  ['article_number', 'Article number', 'articleNumber', 'Artikelnummer', 'SKU'],
  ['model_name_en', 'Model name · EN', 'model', 'modelNameOfProduct'],
  ['date_of_manufacture', 'Manufacture date', 'DateOfManufacture', 'Herstellungsdatum'],
  ['shell_id', 'Shell ID', 'AAS ID'],
  ['global_asset_id', 'Global asset ID', 'asset ID'],
  ['submodel_id', 'Nameplate ID', 'submodel ID'],
  ['asset_kind', 'Kind of asset', 'assetKind'],
  ['logo', 'Company logo', 'CompanyLogo'],
  ['marking_description', 'Marking description', 'TypeOfConformityRegulation'],
  ['marking_image', 'Marking image', 'MarkingFile'],
];
const keys: Record<string, string> = {
  manufacturer_en: 'ManufacturerName',
  manufacturer_de: 'ManufacturerName',
  city_en: 'CityName',
  postal_code: 'PostalCode',
  country_code: 'CountryCode',
  product_name_en: 'TypeNameOfProduct',
  product_name_de: 'TypeNameOfProduct',
  serial_number: 'SerialNumber',
  product_link: 'UniqueProductIdentifier',
  article_number: 'ArticleNumber',
  model_name_en: 'ModelNameOfProduct',
  date_of_manufacture: 'DateOfManufacture',
  marking_description: 'TypeOfConformityRegulation',
};
export function guess(headers: string[]): Mapping {
  const clean = (s: string) => s.toLowerCase().replace(/[\s._·-]/g, '');
  const result: Mapping = {};
  columns.forEach((spec) => {
    const i = headers.findIndex((h) => spec.some((s) => clean(s) === clean(h)));
    if (i >= 0) result[spec[0]] = i;
  });
  return result;
}

export function toDrafts(
  catalogue: Catalogue,
  sheet: Sheet,
  mapping: Mapping,
  parts: FilePart[],
  sourceName: string,
  buyer: Buyer | null
): Draft[] {
  return sheet.rows.map((row, index) => {
    const read = (key: string) => row[mapping[key]]?.trim() || '';
    const d = createDraft(
      catalogue['02006'],
      read('unit') || read('serial_number') || 'Row ' + (index + 2),
      'Instance',
      buyer
    );
    d.sourceRow = {
      name: sourceName,
      sha256: sheet.sha256,
      row: index + 2,
      columns: sheet.columns,
      cells: row,
    };
    const problems = [];
    if (!row.some((cell) => cell.trim()))
      problems.push('Empty row. Enter the product details or remove this draft.');
    for (const [key, field] of Object.entries(keys)) {
      const value = read(key);
      if (!value) continue;
      const language = key.endsWith('_de') ? 'de' : 'en';
      setText(assureField(d, catalogue, field), value, language);
      d.citations.push({
        key: field + '.' + language,
        value,
        text: sheet.columns[mapping[key]] + ' · ' + value,
        file: sourceName,
        row: index + 2,
        sha256: sheet.sha256,
      });
    }
    const kind = read('asset_kind');
    if (kind && !['Instance', 'Type'].includes(kind))
      problems.push('Unknown asset kind “' + kind + '”. Confirm the asset kind under Identifiers.');
    if (kind === 'Type') shellOf(d)!.assetInformation.assetKind = 'Type';
    for (const [key, index] of [
      ['shell_id', 'shell'],
      ['global_asset_id', 'asset'],
      ['submodel_id', 0],
    ] as const) {
      if (read(key)) changeId(d, index, read(key));
    }
    for (const [key, field] of [
      ['logo', 'CompanyLogo'],
      ['marking_image', 'MarkingFile'],
    ]) {
      const value = read(key);
      if (!value) continue;
      const file = parts.find((p) => p.path.split('/').pop() === value);
      const el = assureField(d, catalogue, field);
      if (file) putFile(d, el, file);
      else if (/^https?:\/\//i.test(value)) putFile(d, el, undefined, { value, media: '' });
      else {
        const name = value.split(/[\\/]/).pop() || 'missing';
        el.value = '/aasx/files/' + name;
        problems.push('Attach ' + name + ' under Files or confirm it is not needed.');
      }
    }
    if (problems.length) d.importIssues = problems;
    return d;
  });
}

// A missing entry is unused, a draft owns a unique identifier, and null marks
// an ambiguity, including collisions across shell, asset and submodel roles.
type IdentityIndex = ReadonlyMap<string, Draft | null>;
export function indexIdentities(drafts: Draft[]): IdentityIndex {
  const owners = new Map<string, Draft | null>();
  for (const draft of drafts) {
    for (const id of identities(draft)) owners.set(id, owners.has(id) ? null : draft);
  }
  return owners;
}

// Two supplier-provided identifiers are needed to propose an update. A missing
// ID that was generated for a new record can never turn it into a match.
export function proposeUpdate(
  catalogue: Catalogue,
  fresh: Draft,
  drafts: IdentityIndex,
  incoming: IdentityIndex,
  mapping: Mapping
): Draft | undefined {
  const row = fresh.sourceRow;
  if (!row || fresh.importIssues?.length) return;
  const supplied = (key: string) => row.cells[mapping[key]]?.trim();
  const asset = supplied('global_asset_id'),
    shell = supplied('shell_id'),
    sub = supplied('submodel_id');
  if (!asset || !shell) return;
  const existing = drafts.get(shell);
  if (
    !existing ||
    drafts.get(asset) !== existing ||
    incoming.get(shell) !== fresh ||
    incoming.get(asset) !== fresh
  )
    return;
  const currentShell = shellOf(existing);
  const currentNameplate = nameplate(existing);
  const multiple =
    existing.environment.submodels?.filter((sm) => semantic(sm) === semantic(currentNameplate))
      .length !== 1;
  if (
    !currentShell ||
    !currentNameplate ||
    multiple ||
    existing.example ||
    existing.importIssues?.length ||
    currentShell.id !== shell ||
    currentShell.assetInformation.globalAssetId !== asset ||
    (sub && sub !== currentNameplate.id) ||
    (supplied('asset_kind') &&
      supplied('asset_kind') !== currentShell.assetInformation.assetKind) ||
    (fresh.buyer && JSON.stringify(fresh.buyer) !== JSON.stringify(existing.buyer))
  )
    return;
  // Keep immutable base64 strings shared while previewing many updates.
  const next = { ...structuredClone({ ...existing, files: [] }), files: existing.files.slice() };
  next.sourceRow = row;
  if (supplied('unit')) next.label = fresh.label;
  try {
    // Blank cells deliberately leave local values, identifiers, buyer rules,
    // additional submodels and unmapped fields intact.
    const group = lookup(currentNameplate, 'Markings');
    const several = group && children(group).length > 1;
    for (const note of fresh.citations) {
      const [key, lang] = note.key.split('.');
      if (key === 'TypeOfConformityRegulation' && several) return;
      setText(assureField(next, catalogue, key), note.value, lang);
      next.citations = next.citations.filter((entry) => entry.key !== note.key);
      next.citations.push(note);
    }
    for (const [key, field] of [
      ['logo', 'CompanyLogo'],
      ['marking_image', 'MarkingFile'],
    ]) {
      if (!supplied(key)) continue;
      if (field === 'MarkingFile' && several) return;
      const source = lookup(nameplate(fresh), field);
      const value = textOf(source);
      const part = fresh.files.find((f) => f.path === partPath(value));
      if (!part && !/^https?:\/\//i.test(value)) return;
      const target = assureField(next, catalogue, field);
      if (!part && textOf(target) === value) continue;
      putFile(next, target, part, part ? undefined : { value, media: source?.contentType || '' });
    }
    return next;
  } catch {
    return;
  }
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
      const path = partPath(textOf(el));
      if (path.startsWith('/') && !d.files.some((f) => f.path === path)) {
        const key =
          el.idShort && lookup(np, el.idShort) === el
            ? el.idShort
            : `submodels[${index}].submodelElements[${indices.join('].value[')}]`;
        items.push({
          key,
          group: 'files',
          message: 'Select the missing file ' + path.split('/').pop() + '.',
        });
      }
    }
  }
  const subs = d.environment.submodels ?? [];
  const codes = subs.map((sm) => codeOf(catalogue, sm));
  const process = catalogue['02066'].environment.submodels![0];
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
    if (codes[index] === '02034') {
      const spec = catalogue['02034'].environment.submodels![0];
      if (sm.idShort !== spec.idShort)
        items.push({
          key: 'submodels[' + index + '].idShort',
          group: 'template',
          message: 'Use the material name ' + spec.idShort + '.',
        });
      withMaterial ||= materialValues(sm, spec) > 0;
    }
    if (codes[index] !== '02066') return;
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
      for (const rule of d.buyer.require) {
        const key = {
          serial: 'SerialNumber',
          link: 'UniqueProductIdentifier',
          logo: 'CompanyLogo',
          marking: 'MarkingFile',
        }[rule as string];
        if (!key) continue;
        const value = textOf(lookup(np, key)).trim();
        if (!value || (rule === 'link' && !/^https:\/\/[^/\s]+/.test(value)))
          items.push({
            key,
            group: 'buyer',
            message: {
              serial: 'Add a serial number.',
              link: 'Enter an HTTPS product link.',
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
  }
  // A product being edited can be newer than its entry in the saved catalogue.
  const local = indexIdentities([d]);
  const s = shellOf(d);
  const ids = [
    s?.id,
    s?.assetInformation.globalAssetId,
    ...(d.environment.submodels ?? []).map((sm) => sm.id),
  ];
  ids.forEach((value, i) => {
    const key = i === 0 ? 'shell' : i === 1 ? 'asset' : 'submodels[' + (i - 2) + '].id';
    if (!value?.trim())
      items.push({ key, group: 'identity', message: 'Provide a unique identifier.' });
    else if (local.get(value) === null || (owners.has(value) && owners.get(value)?.id !== d.id))
      items.push({ key, group: 'identity', message: 'This ID is already in use.' });
    else if (
      value.includes('admin-shell.io/idta/SubmodelTemplate/') ||
      /admin-shell.io\/idta\/(asset|aas)\/(DigitalNameplate|TechnicalData|HandoverDocumentation)\/\d/.test(
        value
      )
    )
      items.push({ key, group: 'identity', message: 'Replace this template ID.' });
  });
  d.importIssues?.forEach((message) => items.push({ key: 'source', group: 'input', message }));
  return items;
}

export async function makeExamples(catalogue: Catalogue) {
  const [csv, logo, mark] = await Promise.all(
    ['example-catalogue.csv', 'company-logo.svg', 'test-marking.svg'].map(exampleFile)
  );
  const [sheet, parts] = await Promise.all([
    upload<Sheet>(csv, 'source'),
    Promise.all([attachment(logo), attachment(mark)]),
  ]);
  const drafts = toDrafts(catalogue, sheet, guess(sheet.columns), parts, csv.name, examples[0]);
  for (const d of drafts) {
    d.example = true;
    d.label = 'Pump ' + d.label;
    shellOf(d)!.idShort = d.label.replace(/[^A-Za-z0-9]/g, '');
  }
  const first = drafts[0];
  setText(lookup(nameplate(first), 'PostalCode')!, '');
  first.citations = first.citations.filter((c) => c.key !== 'PostalCode.en');
  return drafts;
}

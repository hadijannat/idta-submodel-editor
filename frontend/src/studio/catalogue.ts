import {
  assureField,
  changeId,
  children,
  createDraft,
  examples,
  lookup,
  nameplate,
  partPath,
  putFile,
  semantic,
  setText,
  shellOf,
  textOf,
} from './model';
import { attachment, upload } from './api';
import { exampleFile } from './http';
import type { IdentityIndex } from './productChecks';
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

export async function makeExamples(catalogue: Catalogue) {
  const [csv, logo, mark] = await Promise.all(
    ['example-catalogue.csv', 'company-logo.svg', 'test-marking.svg'].map(exampleFile)
  );
  const [sheet, parts] = await Promise.all([
    upload(csv, 'source'),
    Promise.all([attachment(logo), attachment(mark)]),
  ]);
  if (!('columns' in sheet)) throw new Error('The example catalogue is not a spreadsheet.');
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

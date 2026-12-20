import type { Catalogue, Code, Operator } from './types';
import clientRelease from './clientRelease.json';
import bundledSupport from './buyerFieldSupport.json';
import { label, titles } from './language';
import { children } from './model';
import { variableKey } from './guided';
import { aliases, lineVersion, pea, queryFilter, templateText } from './releaseSearch';

export { matches, searchText } from './releaseSearch';

export interface TemplateSource {
  name: string;
  bytes: number;
  sha256: string;
  opens: boolean;
  sample: boolean;
}
export interface Release {
  version: string;
  path: string;
  primary: string;
  pdf: string | null;
  files: TemplateSource[];
  checks: {
    schema: boolean;
    idShort?: string;
    semanticId?: string;
    readWarnings?: number;
    blockers: string[];
    fields?: string[];
    preserved: boolean;
    exported: boolean;
    reopened: boolean;
    reader: boolean;
    instance: boolean;
    model: boolean;
    transfer: 'reopened' | 'blocked' | 'ineligible';
  };
}
export interface TemplateLine {
  number: string;
  name: string;
  title: string;
  status: 'published' | 'deprecated';
  releases: Release[];
}
export interface Library {
  commit: string;
  entries: TemplateLine[];
}
const textList = (values: unknown) =>
  Array.isArray(values) && values.every((value) => typeof value === 'string');

function validChecks(c: Release['checks']) {
  return (
    !!c &&
    [c.schema, c.preserved, c.exported, c.reopened, c.reader, c.instance, c.model].every(
      (flag) => typeof flag === 'boolean'
    ) &&
    (c.idShort === undefined || typeof c.idShort === 'string') &&
    (c.semanticId === undefined || typeof c.semanticId === 'string') &&
    (c.readWarnings === undefined ||
      (Number.isSafeInteger(c.readWarnings) && c.readWarnings >= 0)) &&
    (c.fields === undefined || textList(c.fields)) &&
    textList(c.blockers) &&
    ['ineligible', 'blocked', 'reopened'].includes(c.transfer)
  );
}

// A stale server may return a different manifest. Keep the guided form usable on failure.
export function isLibrary(data: Library) {
  return (
    typeof data?.commit === 'string' &&
    /^[a-f0-9]{40}$/.test(data.commit) &&
    Array.isArray(data.entries) &&
    data.entries.length > 0 &&
    data.entries.every(
      (e) =>
        typeof e?.number === 'string' &&
        typeof e.title === 'string' &&
        typeof e.name === 'string' &&
        ['published', 'deprecated'].includes(e.status) &&
        Array.isArray(e.releases) &&
        e.releases.length > 0 &&
        e.releases.every(
          (r) =>
            typeof r?.version === 'string' &&
            typeof r.path === 'string' &&
            (r.pdf === null || typeof r.pdf === 'string') &&
            typeof r.primary === 'string' &&
            Array.isArray(r.files) &&
            r.files.every(
              (f) =>
                typeof f?.name === 'string' &&
                typeof f.opens === 'boolean' &&
                typeof f.sample === 'boolean' &&
                typeof f.sha256 === 'string' &&
                Number.isSafeInteger(f.bytes) &&
                f.bytes > 0 &&
                /^[a-f0-9]{64}$/.test(f.sha256)
            ) &&
            r.files.some((f) => f.name === r.primary) &&
            validChecks(r.checks)
        )
    )
  );
}
export interface HubEntry {
  number: string;
  title: string;
  version: string;
  status: string;
}

export const upstream = 'https://github.com/admin-shell-io/submodel-templates';
export function sourceUrl(commit: string, path: string, type: 'tree' | 'blob' = 'blob') {
  return [upstream, type, commit, ...path.split('/').map(encodeURIComponent)].join('/');
}
export function classicUrl(entry: TemplateLine, release: Release) {
  return (
    '/?' +
    new URLSearchParams({
      template: entry.name,
      version: release.version,
      status: entry.status,
    })
  );
}
export function identifier(number: string) {
  return number === 'ZVEI' ? number : 'IDTA ' + number;
}

// Quick starts ship the model itself, without the release catalogue. Keep
// these five filenames tied to the exact releases and checked against the snapshot.
const quickPdfs: Record<string, string> = {
  '02003@2.0.4': 'IDTA 02003_2-0-1_Template_TechnicalData.pdf',
  '02004@2.0.3': 'IDTA 02004-2-0_Submodel_Handover Documentation.pdf',
  '02006@4.0': 'IDTA 02006-4-0_Submodel_Digital Nameplate.pdf',
  '02034@1.0.1': 'IDTA 02034-1-0 Submodel_CreationAndClassificationOfMaterial.pdf',
  '02066@1.0.1': 'IDTA 02066_Submodel_PVM.pdf',
};

function guidedTerms(catalogue: Catalogue, code: Code) {
  const item = catalogue[code];
  const terms = [...titles(item)];
  if ('key' in item) return item.key === pea.key ? [...terms, pea.terms] : terms;
  const root = item.environment.submodels?.[0];
  if (root && (code === '02034' || code === '02066')) {
    for (const group of children(root)) {
      if (code === '02066') terms.push(variableKey(group));
      for (const field of [group, ...children(group)]) {
        const name = field.idShort || '';
        terms.push(name, label(name, 'en'), label(name, 'de'));
      }
    }
  }
  return terms;
}

// What a buyer request can refer to in one guided release: every position of
// the compiled field catalogue, the checks a request may ask for, and each
// position that cannot be required, with the reason the build recorded.
export interface FieldSupport {
  fields: number;
  usable: number;
  operators: [Operator, number][];
  excluded: { field: string; reason: string }[];
}
export interface SupportPins {
  version: string;
  buyerFields: Record<string, string>;
}
export type SupportLookup = (code: Code, version: string) => FieldSupport | null;

const operatorOrder: readonly Operator[] = [
  'present',
  'equals',
  'oneOf',
  'between',
  'languages',
  'mediaTypes',
  'https',
];
const own = (value: object, key: string) => Object.prototype.hasOwnProperty.call(value, key);
const record = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value);
const count = (value: unknown): value is number =>
  Number.isSafeInteger(value) && (value as number) >= 0;

// The report is compiled together with the field pins of this client. Use an
// entry only when it names the same client release, the same guide release
// and the same field catalogue digest. Anything else means the two files
// went apart, and the page then shows no figures instead of wrong ones.
export function fieldSupport(
  code: string,
  version: string,
  report: unknown = bundledSupport,
  pins: SupportPins = clientRelease
): FieldSupport | null {
  if (!record(report) || report.version !== pins.version || !record(report.guides)) return null;
  if (!own(report.guides, code) || !own(pins.buyerFields, code)) return null;
  const entry = report.guides[code];
  if (
    !record(entry) ||
    entry.release !== version ||
    typeof entry.fieldsSha256 !== 'string' ||
    entry.fieldsSha256 !== pins.buyerFields[code]
  )
    return null;
  const { fields, usable, operators, excluded } = entry;
  if (!count(fields) || !count(usable) || !record(operators) || !Array.isArray(excluded))
    return null;
  const paths = new Set<string>();
  for (const item of excluded) {
    if (!record(item) || typeof item.field !== 'string' || typeof item.reason !== 'string')
      return null;
    if (!item.field || !item.reason || paths.has(item.field)) return null;
    paths.add(item.field);
  }
  if (usable + excluded.length !== fields) return null;
  const names = Object.keys(operators);
  if (names.some((name) => !operatorOrder.includes(name as Operator))) return null;
  const counted = operatorOrder
    .filter((name) => own(operators, name))
    .map((name): [Operator, number] => [name, operators[name] as number]);
  if (counted.some(([, n]) => !count(n) || n < 1 || n > usable)) return null;
  // A usable position accepts at least one check, and an unusable one accepts none.
  if (usable > 0 !== counted.length > 0) return null;
  // The compiler gives every usable position the presence check.
  if (counted.length && (!own(operators, 'present') || operators.present !== usable)) return null;
  return {
    fields,
    usable,
    operators: counted,
    excluded: excluded.map(({ field, reason }) => ({ field, reason })),
  };
}

export function classicPassed({ checks: c }: Release) {
  return c.schema && c.preserved && c.exported && c.reopened && c.reader && c.instance && c.model;
}

export function indexLibrary(
  library: Library,
  catalogue: Catalogue,
  support: SupportLookup = fieldSupport
) {
  return library.entries.map((entry) => {
    const pins = Object.values(catalogue).filter(
      (t) => entry.status === 'published' && t.number === entry.number
    );
    return entry.releases.map((release, index) => {
      const pin = pins.find(
        (candidate) =>
          candidate.version === release.version &&
          candidate.semanticId === release.checks.semanticId &&
          release.files.some(
            (f) =>
              (f.opens || ('key' in candidate && candidate.embeddedModel === true)) &&
              !f.sample &&
              f.sha256 === candidate.sha256 &&
              (!('key' in candidate) ||
                (library.commit === candidate.commit &&
                  candidate.source === release.path + '/' + f.name))
          )
      );
      const guided = pin && ('key' in pin ? pin.key : pin.number);
      // One published file contains two different templates. A companion
      // requires the same exact provenance as the primary model.
      const companion =
        guided === pea.primary && pin && 'key' in pin
          ? pins.find(
              (candidate) =>
                'key' in candidate &&
                candidate.key === pea.key &&
                candidate.version === release.version &&
                candidate.source === pin.source &&
                candidate.commit === pin.commit &&
                candidate.sha256 === pin.sha256 &&
                candidate.semanticId === pea.semanticId
            )
          : undefined;
      const secondary = companion && 'key' in companion ? companion.key : undefined;
      const formats = Array.from(
        new Set(
          release.files
            .filter((f) => f.opens && !f.sample)
            .map((f) => (f.name.toLowerCase().endsWith('.aasx') ? 'AASX' : 'JSON'))
        )
      ).sort();
      const text = templateText(
        identifier(entry.number),
        entry.title,
        entry.name,
        aliases[entry.number],
        release.version,
        release.checks.idShort,
        release.checks.semanticId,
        ...(release.checks.fields ?? []),
        ...release.files.flatMap((f) => [f.name, f.sha256]),
        ...(guided ? guidedTerms(catalogue, guided) : []),
        ...(secondary
          ? [...guidedTerms(catalogue, secondary), catalogue[secondary].semanticId]
          : [])
      );
      // Both templates of a shared file have their own field catalogue.
      const requestFields = [guided, secondary]
        .filter((code): code is Code => !!code)
        .map((code) => ({ code, support: support(code, release.version) }));
      return {
        entry,
        release,
        guided,
        secondary,
        requestFields,
        formats,
        text,
        current: index === 0,
      };
    });
  });
}
export type LibraryRow = ReturnType<typeof indexLibrary>[number][number];
export type Coverage =
  'any' | 'guided' | 'limits' | 'inspect' | 'blocked' | 'classic' | 'attention' | 'zip' | 'both';
export type Status = TemplateLine['status'] | 'all';
// A guide whose figures cannot be shown counts as limited. Hiding it would
// read as "no limits" to someone who filters for them.
export function limited({ requestFields }: Pick<LibraryRow, 'requestFields'>) {
  return requestFields.some(({ support }) => !support || support.excluded.length > 0);
}
export function findRows(
  index: LibraryRow[][],
  query: string,
  status: Status,
  coverage: Coverage,
  history: boolean
) {
  const filter = queryFilter(query);
  return index.flatMap((versions) => {
    const selected = versions.filter((row) => {
      const { entry, release, text, guided, formats, current } = row;
      if (status !== 'all' && entry.status !== status) return false;
      // A guide is pinned to one exact patch, which need not be the newest.
      const pinned = coverage === 'guided' || coverage === 'limits';
      if (!current && !history && !filter.exactPatch && !pinned) return false;
      if (
        !filter.accepts(entry.number, release.version, text, entry.name, row.secondary, release.pdf)
      )
        return false;
      switch (coverage) {
        case 'guided':
          return !!guided;
        case 'limits':
          return limited(row);
        case 'inspect':
          return !!formats.length;
        case 'blocked':
          return !formats.length;
        case 'classic':
          return classicPassed(release);
        case 'attention':
          return !classicPassed(release);
        case 'zip':
          return release.checks.transfer === 'reopened';
        case 'both':
          return classicPassed(release) && release.checks.transfer === 'reopened';
        default:
          return true;
      }
    });
    return selected;
  });
}

export function compareHub(hub: HubEntry[], index: LibraryRow[][]) {
  return hub.map((item) => {
    // Hub and Git use different identifiers for the extension and the DPP.
    // Related series and other versions are deliberately left unmatched.
    const number =
      ({ '02011-1': '02011', '02099': '02099-1' } as Record<string, string>)[item.number] ||
      item.number;
    const candidates = index.filter(
      ([row]) =>
        row.entry.number === number &&
        lineVersion(row.release.version) === lineVersion(item.version) &&
        (number !== '02011' || row.entry.name.includes('81346') === (item.number === '02011-1'))
    );
    const row = candidates.length === 1 ? candidates[0][0] : undefined;
    const relation = !row
      ? 'unmatched'
      : item.number !== number
        ? 'identifier'
        : item.status.toLowerCase() !== row.entry.status
          ? 'status'
          : 'matched';
    return {
      item,
      row,
      relation,
      text: templateText(item.title, identifier(item.number), item.version, item.status),
    };
  });
}

export function findHubRows(comparison: ReturnType<typeof compareHub>, query: string) {
  const filter = queryFilter(query);
  return comparison.filter(({ item, text }) =>
    filter.accepts(item.number, item.version, text, item.title)
  );
}

// Keep exact IDTA numbers, file hashes and versions as text. Neutralise spreadsheet formulas.
function cell(value: string) {
  const safe = /^[\s\p{Cc}]*[=+\-@]/u.test(value) ? "'" + value : value;
  return '"' + safe.replace(/"/g, '""') + '"';
}
export function csv(rows: string[][]) {
  return '\ufeff' + rows.map((row) => row.map(cell).join(',')).join('\r\n') + '\r\n';
}
export function releaseCsv(rows: LibraryRow[], commit: string) {
  const header = [
    'Identifier',
    'Template',
    'Status',
    'Release',
    'Guided',
    'Studio inspection',
    'Classic export checks',
    'Buyer ZIP test',
    'ZIP blockers',
    'Read warnings',
    'Semantic ID',
    'Source release',
    'Primary AASX SHA-256',
    'Buyer request guide',
    'Buyer fields',
    'Usable buyer fields',
    'Buyer checks',
    'Unavailable buyer fields',
  ];
  // One row can hold two guides. Their values keep the same order in each cell.
  const each = (list: LibraryRow['requestFields'], value: (support: FieldSupport) => string) =>
    list.map(({ support }) => (support ? value(support) : 'Not available')).join(' | ');
  return csv([
    header,
    ...rows.map(({ entry, release, guided, formats, requestFields }) => [
      identifier(entry.number),
      entry.title,
      entry.status,
      'v' + release.version,
      guided ? 'Yes' : 'No',
      formats.join(' + ') || 'None',
      classicPassed(release) ? 'Pass' : 'Check details',
      release.checks.transfer,
      release.checks.blockers.join(' + '),
      String(release.checks.readWarnings ?? ''),
      release.checks.semanticId ?? '',
      sourceUrl(commit, release.path, 'tree'),
      release.files.find((f) => f.name === release.primary)?.sha256 || '',
      requestFields.map(({ code }) => code).join(' | '),
      each(requestFields, (s) => String(s.fields)),
      each(requestFields, (s) => String(s.usable)),
      each(
        requestFields,
        (s) => s.operators.map(([name, n]) => name + ' ' + n).join(', ') || 'None'
      ),
      each(
        requestFields,
        (s) => s.excluded.map((x) => x.field + ' (' + x.reason + ')').join(', ') || 'None'
      ),
    ]),
  ]);
}
export function quickSearch(catalogue: Catalogue, query: string) {
  const filter = queryFilter(query);
  return (code: Code) => {
    const t = catalogue[code];
    return filter.accepts(
      t.number,
      t.version,
      templateText(
        identifier(t.number),
        ...guidedTerms(catalogue, code),
        aliases[t.number],
        t.title,
        t.version,
        t.semanticId,
        'key' in t ? (t.templateId ?? '') : t.environment.submodels?.[0].administration?.templateId
      ),
      'key' in t ? t.source : t.title,
      code,
      'key' in t ? t.pdf : quickPdfs[t.number + '@' + t.version]
    );
  };
}

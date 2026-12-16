import type { Catalogue, Code } from './types';
import { label, titles } from './language';
import { children } from './model';
import { variableKey } from './guided';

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

const aliases: Record<string, string> = {
  '02001': 'mtp module type package modul',
  '02003': 'technical data technische daten',
  '02004': 'handover documentation übergabedokumentation',
  '02006': 'digitales typenschild nameplate',
  '02011': 'bom bill of materials stückliste',
  '02020': 'capability skills fähigkeit',
  '02029-1': 'sensor4.0',
  '02034': 'material master erp pdm plm pim materialstamm materialnummer',
  '02036': 'pcn product change notification produktänderung',
  '02048': 'predictive maintenance zustandsüberwachung',
  '02053': 'cnc nc',
  '02056': 'retention aufbewahrungsfrist',
  '02066': 'kpi kpis pvm oee prozessvariablen produktionskennzahlen iso 22400',
  '02099-1': 'dpp digitaler produktpass',
};
export function searchText(...terms: (string | undefined)[]) {
  return terms
    .join(' ')
    .toLowerCase()
    .normalize('NFD')
    .replace(/\p{M}/gu, '')
    .replace(/idta(?=\d)/g, 'idta ')
    .replace(/\bv(?=\d+\.\d+)/g, '');
}
export function matches(text: string, query: string) {
  return searchText(query)
    .trim()
    .split(/\s+/)
    .every((token) => text.includes(token));
}

// Content Hub and the repository spell this title differently. Its 4.0 is
// part of the name of the sensor series, not the release of the template.
function templateText(...terms: (string | undefined)[]) {
  return searchText(terms.join(' ').replace(/\bsensor\s+4\.0\b(?!\.\d)/gi, 'sensor4.0'));
}
const lineVersion = (version: string) => version.split('.').slice(0, 2).join('.');

// Quick starts ship the model itself, without the release catalogue. Keep
// these five filenames tied to the exact releases and checked against the snapshot.
const quickPdfs: Record<string, string> = {
  '02003@2.0.4': 'IDTA 02003_2-0-1_Template_TechnicalData.pdf',
  '02004@2.0.3': 'IDTA 02004-2-0_Submodel_Handover Documentation.pdf',
  '02006@4.0': 'IDTA 02006-4-0_Submodel_Digital Nameplate.pdf',
  '02034@1.0.1': 'IDTA 02034-1-0 Submodel_CreationAndClassificationOfMaterial.pdf',
  '02066@1.0.1': 'IDTA 02066_Submodel_PVM.pdf',
};

function specificationMatch(pdf: string | null | undefined, code: string) {
  const name = pdf?.split('/').pop();
  const printed = /^IDTA[ _-]*(02\d{3}(?:[-_]\d+)*)/i.exec(name || '');
  if (printed?.[1].replace(/_/g, '-') === code) return true;
  // The covers of these two PDFs differ from their filenames. Scope the
  // alternate identifiers to these documents, never to an inferred patch.
  return (
    (code === '02002-1-0-1' &&
      pdf ===
        'published/Contact Information/1/0/2/IDTA 02002-1-0_Submodel_ContactInformation.pdf') ||
    (code === '02012-1-0' && pdf === 'published/DEXPI/1/0/2/IDTA 02012-1-0-2_Submodel_DEXPI.pdf')
  );
}

function queryFilter(query: string) {
  const numbers: string[] = [];
  const versions: string[] = [];
  const terms: string[] = [];
  const companions: string[] = [];
  const specifications: string[] = [];
  const input = templateText(query)
    .trim()
    .replace(/^idta[-_](?=02\d{3})/, 'idta ')
    .replace(/\bversion\s+(?=\d+\.\d+)/g, '');
  const file = /\.(?:aasx|json|pdf)$/.test(input);
  const pdfName = /^(?:idta[ _-]*\d|smt_).*\.pdf$/.test(input) ? searchText(query.trim()) : '';
  for (const word of input.split(/\s+/)) {
    if (!word || word === '·' || pdfName) continue;
    // Only split a complete catalogue key. Keep @ inside IRIs and filenames.
    const key = /^(02\d{3}(?:-\d+)?|zvei)@v?(\d+\.\d+(?:\.\d+)?)(~pea)?$/.exec(word);
    if (key) {
      numbers.push(key[1]);
      versions.push(key[2]);
      if (key[3]) companions.push(key[1] + '@' + key[2] + key[3]);
    } else if (!file && /^02\d{3}[-_]\d+-\d+(?:-\d+)?$/.test(word))
      specifications.push(word.replace(/_/g, '-'));
    else if (word === 'zvei' || /^02\d{3}(?:-\d+)?$/.test(word)) numbers.push(word);
    else if (/^\d+\.\d+(?:\.\d+)?$/.test(word)) versions.push(word);
    else terms.push(word);
  }
  return {
    exactPatch: versions.some((version) => version.split('.').length === 3),
    accepts(
      number: string,
      version: string,
      text: string,
      source: string,
      secondary?: string,
      pdf?: string | null
    ) {
      if (pdfName) return searchText(pdf?.split('/').pop()) === pdfName;
      if (!specifications.every((code) => specificationMatch(pdf, code))) return false;
      if (companions.some((companion) => companion !== secondary)) return false;
      const id = number.toLowerCase();
      return (
        numbers.every(
          (n) =>
            n === id ||
            id.startsWith(n + '-') ||
            (n === '02011-1' && id === '02011' && source.includes('81346')) ||
            (n === '02099-1' && id === '02099')
        ) &&
        versions.every((v) => version === v || lineVersion(version) === v) &&
        terms.every((token) => text.includes(token))
      );
    },
  };
}

function guidedTerms(catalogue: Catalogue, code: Code) {
  const item = catalogue[code];
  const terms = [...titles(item)];
  if ('key' in item)
    return item.key.endsWith('~pea') ? [...terms, 'PEA ProcessEquipmentAssembly'] : terms;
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

export function classicPassed({ checks: c }: Release) {
  return c.schema && c.preserved && c.exported && c.reopened && c.reader && c.instance && c.model;
}

export function indexLibrary(library: Library, catalogue: Catalogue) {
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
        guided === '02001@1.0.3' && pin && 'key' in pin
          ? pins.find(
              (candidate) =>
                'key' in candidate &&
                candidate.key === '02001@1.0.3~pea' &&
                candidate.version === release.version &&
                candidate.source === pin.source &&
                candidate.commit === pin.commit &&
                candidate.sha256 === pin.sha256 &&
                candidate.semanticId === 'https://admin-shell.io/vdi/2658/1/0/PEASubmodel'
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
          ? [
              ...guidedTerms(catalogue, secondary),
              'PEA',
              'ProcessEquipmentAssembly',
              catalogue[secondary].semanticId,
            ]
          : [])
      );
      return { entry, release, guided, secondary, formats, text, current: index === 0 };
    });
  });
}
export type LibraryRow = ReturnType<typeof indexLibrary>[number][number];
export type Coverage =
  'any' | 'guided' | 'inspect' | 'blocked' | 'classic' | 'attention' | 'zip' | 'both';
export type Status = TemplateLine['status'] | 'all';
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
      if (!current && !history && !filter.exactPatch && coverage !== 'guided') return false;
      if (
        !filter.accepts(entry.number, release.version, text, entry.name, row.secondary, release.pdf)
      )
        return false;
      switch (coverage) {
        case 'guided':
          return !!guided;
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
  ];
  return csv([
    header,
    ...rows.map(({ entry, release, guided, formats }) => [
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

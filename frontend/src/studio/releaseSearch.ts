// Shared by the Studio catalogue and the public IDTA release table.
// Only this release has two distinct guides in one source file.
export const pea = {
  primary: '02001@1.0.3',
  key: '02001@1.0.3~pea',
  semanticId: 'https://admin-shell.io/vdi/2658/1/0/PEASubmodel',
  terms: 'PEA ProcessEquipmentAssembly',
} as const;

export function companionKey(number: string, version: string) {
  return number === '02001' && version === '1.0.3' ? pea.key : undefined;
}

export const aliases: Record<string, string> = {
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
export function templateText(...terms: (string | undefined)[]) {
  return searchText(terms.join(' ').replace(/\bsensor\s+4\.0\b(?!\.\d)/gi, 'sensor4.0'));
}
export const lineVersion = (version: string) => version.split('.').slice(0, 2).join('.');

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

export function queryFilter(query: string) {
  const numbers: string[] = [];
  const versions: string[] = [];
  const terms: string[] = [];
  const companions: string[] = [];
  const specifications: string[] = [];
  const input = templateText(query)
    .trim()
    .replace(/^idta[-_](?=02\d{3})/, 'idta ')
    .replace(/\bversion\s+(?=\d+\.\d+)/g, '')
    // A copied reference may include spaces around @. Preserve embedded IRIs.
    .replace(
      /(^|\s)(02\d{3}(?:-\d+)?|zvei)\s*@\s*(?=v?\d+\.\d+(?:\.\d+)?(?:~pea)?(?:\s|$))/g,
      '$1$2@'
    );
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

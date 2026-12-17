import type { Guide, Locale, Rule } from './types';

const labels: Record<string, [string, string]> = {
  ManufacturerName: ['Manufacturer name', 'Herstellername'],
  PostalCode: ['Postal code', 'Postleitzahl'],
  CityName: ['City', 'Ort'],
  CountryCode: ['Country', 'Land'],
  StreetName: ['Street', 'Straße'],
  StreetNo: ['Street number', 'Hausnummer'],
  ManufacturerId: ['Manufacturer ID', 'Hersteller-ID'],
  TypeNameOfProduct: ['Product name', 'Produktname'],
  SerialNumber: ['Serial number', 'Seriennummer'],
  UniqueProductIdentifier: ['Product link', 'Produktlink'],
  ModelNameOfProduct: ['Model name', 'Modellname'],
  FamilyNameOfProduct: ['Product family', 'Produktfamilie'],
  ArticleNumber: ['Article number', 'Artikelnummer'],
  CodeOfProduct: ['Product code', 'Produktcode'],
  DateOfManufacture: ['Manufacture date', 'Herstellungsdatum'],
  CountryOfOrigin: ['Country of origin', 'Ursprungsland'],
  OrderCodeOfProduct: ['Order code', 'Bestellnummer'],
  ProductTypeId: ['Product type ID', 'Produkttyp-ID'],
  ProductBatchOrLotId: ['Batch or lot ID', 'Chargen-ID'],
  CompanyLogo: ['Company logo', 'Firmenlogo'],
  MarkingFile: ['Marking file', 'Kennzeichnungsdatei'],
  Markings: ['Markings', 'Kennzeichnungen'],
  TypeOfConformityRegulation: ['Marking description', 'Beschreibung der Kennzeichnung'],
  IdentifierOfCertificate: ['Certificate ID', 'Zertifikatsnummer'],
  CertificateSupplement: ['Certificate supplement', 'Zertifikatszusatz'],
  DateOfIssue: ['Date of issue', 'Ausstellungsdatum'],
  EndOfValidity: ['Valid until', 'Gültig bis'],
  AdditionalMarkingText: ['Additional marking text', 'Zusätzlicher Kennzeichnungstext'],
  AddressInformation: ['Address', 'Anschrift'],
  ManufacturerProductDesignation: ['Product designation', 'Produktbezeichnung'],
  ManufacturerArticleNumber: ['Article number', 'Artikelnummer'],
  ManufacturerOrderCode: ['Order code', 'Bestellcode'],
  GeneralInformation: ['General information', 'Allgemeine Informationen'],
  Documents: ['Documents', 'Dokumente'],
  DocumentIds: ['Document identifiers', 'Dokumentkennungen'],
  DocumentClassifications: ['Document classification', 'Dokumentklassifikation'],
  DocumentVersions: ['Versions', 'Versionen'],
  DocumentDomainId: ['Document domain ID', 'Dokumentdomäne'],
  DocumentIdentifier: ['Document identifier', 'Dokumentkennung'],
  DocumentIsPrimary: ['Primary identifier', 'Primäre Kennung'],
  Title: ['Title', 'Titel'],
  Description: ['Description', 'Beschreibung'],
  Language: ['Language', 'Sprache'],
  Version: ['Version', 'Version'],
  DigitalFiles: ['Digital files', 'Digitale Dateien'],
  ProductImages: ['Product images', 'Produktbilder'],
  ProductClassifications: ['Classifications', 'Klassifikationen'],
  TechnicalPropertyAreas: ['Technical properties', 'Technische Eigenschaften'],
  FurtherInformation: ['Further information', 'Weitere Informationen'],
  MaterialSystemProperties: ['Material master data', 'Materialstammdaten'],
  MaterialType: ['Material type', 'Materialart'],
  BaseUnitOfMeasure: ['Base unit of measure', 'Basismengeneinheit'],
  MaterialStatus: ['Material status', 'Materialstatus'],
  Industry: ['Industry sector', 'Branche'],
  ProductName: ['Product name', 'Produktname'],
  MaterialNumber: ['Material number', 'Materialnummer'],
  Plant: ['Plant', 'Werk'],
  key: ['Variable key', 'Variablenkürzel'],
  currentValue: ['Current value', 'Aktueller Wert'],
  comment: ['Comment', 'Kommentar'],
  ActualPersonnelWorkTime: ['Actual personnel work time', 'Tatsächliche Personal-Arbeitszeit'],
  ActualUnitProcessingTime: ['Actual unit processing time', 'Tatsächliche Bearbeitungszeit'],
  ActualUnitBusyTime: ['Actual unit busy time', 'Tatsächliche Belegungszeit'],
  ActualOrderExecutionTime: ['Actual order execution time', 'Tatsächliche Auftragsdurchlaufzeit'],
  ActualPersonnelAttendanceTime: [
    'Actual personnel attendance time',
    'Tatsächliche Anwesenheitszeit',
  ],
  ActualProductionTime: ['Actual production time', 'Tatsächliche Produktionszeit'],
  ActualQueuingTime: ['Actual queuing time', 'Tatsächliche Wartezeit'],
  ActualUnitDownTime: ['Actual unit downtime', 'Tatsächliche Ausfallzeit'],
  ActualUnitDelayTime: ['Actual unit delay time', 'Tatsächliche Verzögerungszeit'],
  ActualUnitSetupTime: ['Actual unit setup time', 'Tatsächliche Rüstzeit'],
  ActualTransportTime: ['Actual transport time', 'Tatsächliche Transportzeit'],
  GoodPart: ['Good part', 'Gutteil'],
  InspectedPart: ['Inspected part', 'Geprüftes Teil'],
  ScrapQuantity: ['Scrap quantity', 'Ausschussmenge'],
  GoodQuantity: ['Good quantity', 'Gutmenge'],
  ReworkQuantity: ['Rework quantity', 'Nacharbeitsmenge'],
  ProducedQuantity: ['Produced quantity', 'Produzierte Menge'],
  PlannedBusyTime: ['Planned busy time', 'Geplante Belegungszeit'],
  PlannedRuntimePerItem: ['Planned runtime per item', 'Geplante Laufzeit pro Stück'],
  SpecificDescriptions: ['Specific descriptions', 'Spezifische Beschreibungen'],
};
export function knownLabel(id: string, lang: Locale) {
  return labels[id]?.[lang === 'de' ? 1 : 0];
}

export function label(id: string, lang: Locale) {
  return knownLabel(id, lang) ?? id.replace(/([a-z])([A-Z])/g, '$1 $2').replace(/__\d+__$/, '');
}

export function countryName(code: string, lang: Locale) {
  if (!/^[A-Z]{2}$/.test(code)) return code;
  try {
    return new Intl.DisplayNames(lang, { type: 'region' }).of(code) || code;
  } catch {
    return code;
  }
}
const countryCodes =
  'AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW'.split(
    ' '
  );
export const countries = (lang: Locale) =>
  countryCodes
    .map((code) => ({ code, name: countryName(code, lang) }))
    .sort((a, b) => a.name.localeCompare(b.name, lang));

export function languageName(code: string, locale: Locale) {
  try {
    return new Intl.DisplayNames(locale, { type: 'language' }).of(code) || code;
  } catch {
    return code.toUpperCase();
  }
}

export const requirementLabels: Record<Rule, [string, string]> = {
  serial: ['Serial number', 'Seriennummer'],
  link: ['HTTPS product link', 'HTTPS-Produktlink'],
  logo: ['Company logo', 'Firmenlogo'],
  marking: ['Marking with file', 'Kennzeichnung mit Datei'],
  embedded: ['Embed all files', 'Alle Dateien einbetten'],
  definitions: ['Original concept descriptions', 'Originale Begriffsdefinitionen'],
  technical: ['Technical Data', 'Technische Daten'],
  handover: ['Handover Documentation', 'Übergabedokumentation'],
  materials: ['At least one material value', 'Mindestens eine Materialangabe'],
  manufacturing: ['At least one process variable', 'Mindestens eine Prozessvariable'],
  reader: ['Independent BaSyx read-back', 'Unabhängige BaSyx-Prüfung'],
};

export const formats = {
  'aasx-json': 'AASX · JSON',
  'aasx-xml': 'AASX · XML',
  json: 'JSON',
  xml: 'XML',
};
export function titles(entry: Guide) {
  return 'key' in entry ? [entry.title, entry.titleDe] : templateTitles[entry.number];
}

export const templateTitles = {
  '02006': ['Digital Nameplate', 'Digitales Typenschild'],
  '02003': ['Technical Data', 'Technische Daten'],
  '02004': ['Handover Documentation', 'Übergabedokumentation'],
  '02034': ['Creation and Classification of Materials', 'Materialanlage und Klassifizierung'],
  '02066': [
    'Process Variables for Manufacturing KPIs',
    'Prozessvariablen für Produktionskennzahlen',
  ],
};

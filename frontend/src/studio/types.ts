import type { Locale } from '../shared/locale';
import clientRelease from './clientRelease.json';

export type { Locale };

export type QuickCode = keyof typeof clientRelease.quickStarts;
export const guideCodes: readonly QuickCode[] = Object.keys(
  clientRelease.quickStarts
) as QuickCode[];
export type PublishedCode = `${string}@${string}`;
export type Code = QuickCode | PublishedCode;
export type Format = 'aasx-json' | 'aasx-xml' | 'json' | 'xml';
export type Target = '3.1' | '3.0';
export type Rule =
  | 'serial'
  | 'link'
  | 'logo'
  | 'marking'
  | 'embedded'
  | 'definitions'
  | 'technical'
  | 'handover'
  | 'materials'
  | 'manufacturing'
  | 'reader';
export interface PackageTerms {
  name: string;
  version: string;
  template: '02006-4.0' | 'any';
  target: Target;
  format: Format;
  languages: string[];
  require: Rule[];
}

export interface BasicBuyer extends PackageTerms {
  schemaVersion: 1;
}
export type Operator =
  | 'present'
  | 'https'
  | 'equals'
  | 'oneOf'
  | 'between'
  | 'mediaTypes'
  | 'languages';
// A compact read-only projection of an exact installed guide. Field paths
// are opaque identifiers. Only the server interprets bindings in an AAS.
export interface BuyerField {
  field: string;
  idShort: string | null;
  labels: Record<string, string>;
  modelType: string;
  valueType: string | null;
  semanticId: string;
  unit: string | null;
  minimum: number | null;
  maximum: number | null;
  repeated: boolean;
  choices: string[];
  bounds: [number, number] | null;
  operators: Operator[];
  unavailableReason: 'conflictingType' | null;
  alternatives: { group: string; branch: string; repeated: boolean }[];
  mediaTypes: string[];
  nonNegative: boolean;
  canIdentifier: boolean;
  durationPrecision: boolean;
  requiredNames: string[];
  discriminator: string | null;
}

export interface FieldCatalogue {
  guide: Code;
  version: string;
  releaseHash: string;
  sourceSha256: string;
  fields: BuyerField[];
}

export interface FieldRule {
  field: string;
  operator: Operator;
  values: string[];
  severity: 'required' | 'recommended';
  scope: 'every' | 'any';
  note: string;
}
export interface GuideTerms {
  guide: Code;
  version: string;
  releaseHash: string;
  rules: FieldRule[];
}
export interface BuyerRequest extends PackageTerms {
  schemaVersion: 2;
  guides: GuideTerms[];
}
export type Buyer = BasicBuyer | BuyerRequest;
export interface RuleResult {
  field: string;
  passed: boolean;
  checked: number;
  satisfied: number;
  missing: number;
  path: string;
}
export interface GuideResult {
  guide: Code;
  matches: number;
  rules: RuleResult[];
}

export interface LangString {
  language: string;
  text: string;
}
export interface Reference {
  type: string;
  referredSemanticId?: Reference;
  keys: { type: string; value: string }[];
}
export interface Element {
  modelType: string;
  idShort?: string;
  displayName?: LangString[];
  description?: LangString[];
  semanticId?: Reference;
  semanticIdListElement?: Reference;
  supplementalSemanticIds?: Reference[];
  qualifiers?: {
    type: string;
    value?: string;
    kind?: string;
    valueType?: string;
    semanticId?: Reference;
  }[];
  valueType?: string;
  value?: string | Element[] | LangString[] | Reference;
  min?: string;
  max?: string;
  contentType?: string;
  statements?: Element[];
  first?: Reference;
  second?: Reference;
  observed?: Reference;
  direction?: 'input' | 'output';
  state?: 'on' | 'off';
  specificAssetIds?: { name: string; value: string; [key: string]: unknown }[];
  entityType?: 'CoManagedEntity' | 'SelfManagedEntity';
  globalAssetId?: string;
  embeddedDataSpecifications?: {
    dataSpecification: Reference;
    dataSpecificationContent: { modelType: string; [key: string]: unknown };
  }[];
  [key: string]: unknown;
}
export interface Submodel extends Element {
  id: string;
  kind?: string;
  submodelElements?: Element[];
  administration?: { templateId?: string; version?: string; revision?: string };
}
export interface Shell {
  id: string;
  idShort?: string;
  assetInformation: {
    assetKind: string;
    globalAssetId?: string;
    /** The identifier of the product type that this unit belongs to. */
    assetType?: string;
    defaultThumbnail?: { path: string; contentType?: string };
  };
  modelType: 'AssetAdministrationShell';
  submodels?: Reference[];
}
export interface Environment {
  assetAdministrationShells?: Shell[];
  submodels?: Submodel[];
  conceptDescriptions?: (Element & { id: string })[];
}
export interface Template {
  title: string;
  version: string;
  number: QuickCode;
  sha256: string;
  semanticId: string;
  environment: Environment;
}
export interface GuideField {
  element: Element;
  minimum: number;
  maximum?: number;
  children?: GuideField[];
  choices?: string[];
  bounds?: [number, number];
  exclusive?: string;
  suggestions?: string[];
  qualityLevel?: string;
  mediaHint?: string;
  valuePairs?: { value: string; valueId: Reference }[];
  unit?: string;
  example?: string;
  stem?: string;
  digits?: number;
  numbered?: boolean;
  unavailable?: boolean;
  matchConcepts?: string[];
  itemTypes?: string[];
  roles?: { type: string; semanticId: Reference }[];
  requireAny?: string[];
  discriminator?: string;
  protocols?: boolean;
  protocol?: boolean;
  schemes?: boolean;
  combination?: boolean;
  schemeReference?: boolean;
  requiredNames?: string[];
  requiredMedia?: string;
  plantFile?: boolean;
  memberKey?: string;
  canIdentifier?: boolean;
  canForm?: boolean;
  nonNegative?: boolean;
}
export interface Plan {
  root: GuideField;
  conceptDescriptions: NonNullable<Environment['conceptDescriptions']>;
}
export interface PublishedGuide {
  key: PublishedCode;
  number: string;
  version: string;
  title: string;
  titleDe: string;
  start: [string, string];
  notes?: [string, string];
  semanticId: string;
  sha256: string;
  planSha256: string;
  source: string;
  commit: string;
  pdf: string | null;
  reference: Reference;
  templateId: string | null;
  embeddedModel?: boolean;
  omittedDefinitions?: string[];
  sourceId: string;
  plan?: Plan;
}
export type Guide = PublishedGuide | Template;
export type Catalogue = Record<QuickCode, Template> & Record<PublishedCode, PublishedGuide>;
export interface FilePart {
  readonly path: string;
  readonly data: string;
  readonly sha256: string;
  readonly size: number;
  readonly media: string;
  readonly role: 'file' | 'metadata' | 'thumbnail';
}
export interface Issue {
  path: string;
  message: string;
  group: 'identity' | 'files' | 'buyer' | 'model' | 'template' | 'reader' | 'input';
  severity: 'warning' | 'error';
}
export interface MaterialIdDifference {
  element: string;
  template: string;
  pdf: string;
}
export interface SourceCheck {
  sha256: string;
  size: number;
  format: Format;
  target: Target;
  targetBasis?: 'default' | 'xml-namespace' | 'delivery-report';
  engine: string;
  issues: Issue[];
  omittedIssues?: number;
  legacyIec61360?: number;
  materialIdDifferences?: MaterialIdDifference[];
}
export interface Delivery {
  file: string;
  archiveSha256: string;
  buyer: Buyer | null;
}
export interface Opened {
  delivery?: Delivery;
  environment: Environment;
  files: FilePart[];
  source: SourceCheck;
}
export interface SourceRow {
  name: string;
  sha256: string;
  row: number;
  columns: string[];
  cells: string[];
}
export interface Citation {
  readonly key: string;
  readonly value: string;
  readonly text: string;
  readonly file: string;
  readonly page?: number;
  readonly row?: number;
  readonly sha256: string;
  readonly restored?: boolean;
}
export interface Draft {
  id: string;
  rev: number;
  label: string;
  updated: number;
  environment: Environment;
  files: FilePart[];
  buyer: Buyer | null;
  format: Format;
  target: Target;
  example?: boolean;
  restoredFrom?: { name: string; sha256: string };
  origin?: SourceCheck & { name: string; archiveSha256?: string };
  sourceRow?: SourceRow;
  citations: Citation[];
  importIssues?: string[];
  history: { at: number; action: string }[];
  baseline?: { sha256: string; fields: Record<string, string>; at: number; name: string };
}
export type RestoredDraft = Pick<
  Draft,
  | 'environment'
  | 'buyer'
  | 'label'
  | 'format'
  | 'target'
  | 'example'
  | 'sourceRow'
  | 'files'
  | 'citations'
  | 'importIssues'
  | 'history'
> & { backupSha256: string };
export interface Report {
  ready: boolean;
  writerProfile?: 'basyx-java-explicit-order' | 'aasx-json-explicit-instance';
  explicitOrderDefaults?: number;
  explicitInstanceDefaults?: number;
  format: Format;
  target: Target;
  buyer: Buyer | null;
  engine: string;
  buyerSha256?: string;
  requirements?: GuideResult[];
  issues: Issue[];
  omittedIssues?: number;
  legacyIec61360?: number;
  materialIdDifferences?: MaterialIdDifference[];
  ids?: string[];
  parts: Omit<FilePart, 'data'>[];
  definitions?: number;
  templates?: (string | null)[];
  templateSources?: (Pick<
    PublishedGuide,
    'number' | 'title' | 'version' | 'semanticId' | 'sha256'
  > & { submodel?: number })[];
  roundtrip: boolean;
  reader: {
    engine?: string;
    status: 'passed' | 'not-tested' | 'unreadable' | 'different';
    identifiables?: number;
    attachments?: number;
    reason?: string;
    modelMatches?: boolean;
    firstDifference?: string | null;
    identifiersMatch?: boolean;
    attachmentsMatch?: boolean;
  };
  sha256?: string;
  size?: number;
  data?: string;
}
/** What the server makes of a finished file for CX-0126, and what it leaves out. */
export interface PartType {
  sha256: string;
  standard: string;
  semanticId: string;
  payload: Record<string, unknown> | null;
  values: Partial<Record<PartTypeField, string>>;
  languages: string[];
  mapped: { target: PartTypeField; path: string; semanticId: string }[];
  unresolved: { target: PartTypeField; reason: string }[];
  notCarried: { path: string; name: string; language?: string }[];
}
export type PartTypeField = 'globalAssetId' | 'manufacturerPartId' | 'nameAtManufacturer';
interface FileDigest {
  sha256: string;
  size: number;
}
export interface Inspection
  extends FileDigest,
    Required<
      Pick<
        Report,
        | 'ids'
        | 'templates'
        | 'templateSources'
        | 'definitions'
        | 'materialIdDifferences'
        | 'legacyIec61360'
      >
    >,
    Pick<Report, 'format' | 'target' | 'engine' | 'issues' | 'parts' | 'reader' | 'requirements'> {
  studioInspection: 1;
  passed: boolean;
  checkedAt: string;
  scope: string;
  buyer: Buyer;
  buyerSha256: string;
  input: FileDigest & { kind: 'product' | 'zip' };
  original: FileDigest;
  targetBasis: 'buyer-request' | 'delivery-report' | 'xml-namespace';
  requestMatch: 'bare' | 'matched' | 'missing' | 'different';
  enclosed: Buyer | null;
  omittedIssues: number;
}
export type QuantityFailure =
  | { reason: 'asset-mismatch' | 'inspection-or-reader-failed' }
  | {
      index: number;
      reason: 'missing' | 'ambiguous' | 'property-type' | 'value-mismatch' | 'unit-mismatch';
    };

export interface QuantityCheck {
  quantityCheck: 1;
  passed: boolean;
  requestSha256: string;
  inputSha256: string;
  agreementSha256: string;
  productSha256: string;
  checkedAt: string;
  expected: number;
  failures: QuantityFailure[];
}

export interface QuantityInspection {
  studioQuantityInspection: 1;
  passed: boolean;
  inspection: Inspection;
  quantity: QuantityCheck;
}

export type VerifyCatalogue = (products: Draft[]) => Promise<void>;
export interface BatchReport {
  products: {
    index: number;
    label: string;
    sourceRow?: number | null;
    report: Report;
    file?: string;
  }[];
  count: number;
  sha256: string;
  data: string;
}
export interface Sheet {
  sha256: string;
  columns: string[];
  rows: string[][];
}
export interface TextSource {
  sha256: string;
  pages: { page: number; text: string }[];
}
export type Mapping = Record<string, number>;
export type Mutate = (change: (draft: Draft) => void, action: string) => boolean;
export type Screen = 'maker' | 'product' | 'files' | 'identity' | 'fields' | 'structure';
export type Preferences = {
  buyers: Buyer[];
  mappings: { name: string; columns: string[]; mapping: Mapping }[];
  locale: Locale;
};

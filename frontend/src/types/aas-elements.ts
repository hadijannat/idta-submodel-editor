/**
 * Type definitions for AAS element form data.
 *
 * These types define the shape of data submitted from forms.
 */

/**
 * Form data for a single element.
 */
export interface ElementFormData {
  // Common value field
  value?: unknown;
  semanticId?: string | null;
  valueId?: string | null;

  // Sparse declarations. An empty string explicitly clears an optional value.
  capability?: Partial<Record<'displayName' | 'description', Record<string, string>>>;
  event?: Partial<Record<'direction' | 'state' | 'messageTopic' | 'minInterval' | 'maxInterval', string>>;

  // For SubmodelElementCollection
  elements?: Record<string, ElementFormData>;

  // For SubmodelElementList
  items?: ElementFormData[];
  /** Original row in the pinned source, independent of display order. */
  sourceItem?: number | 'new';
  semanticIdListElement?: string | null;

  // For Range
  min?: unknown;
  max?: unknown;

  // For Entity
  globalAssetId?: string;
  statements?: Record<string, ElementFormData>;

  // For File
  contentType?: string;
  valueEncoding?: string;

  // For Relationship
  first?: string;
  second?: string;
  annotations?: ElementFormData[];

  // Further occurrences of a repeatable element; the element itself is the first
  occurrences?: ElementFormData[];

  // Allow additional properties
  [key: string]: unknown;
}

/**
 * Complete form submission data.
 */
export interface SubmodelFormData {
  /** Optional precondition added on submission, outside the editable fields. */
  templateSha256?: string;
  elements: Record<string, ElementFormData>;
  metadata?: Record<string, unknown>;
}

export type AasxExportFormat = 'aasx' | 'aasx-json-3.1' | 'aasx-xml';
export type JsonExportFormat = 'json' | 'json-3.1';

/**
 * Export request payload.
 */
export interface ExportRequest {
  template_name: string;
  form_data: SubmodelFormData;
  format: AasxExportFormat | JsonExportFormat | 'pdf';
  filename?: string;
}

/**
 * Response from AASX upload.
 */
export interface UploadResponse {
  success: boolean;
  schema?: Record<string, unknown>;
  error?: string;
  filename?: string;
}

/**
 * Language codes used in the application.
 */
export const SUPPORTED_LANGUAGES = [
  { code: 'en', name: 'English' },
  { code: 'de', name: 'Deutsch' },
  { code: 'fr', name: 'Français' },
  { code: 'es', name: 'Español' },
  { code: 'it', name: 'Italiano' },
  { code: 'zh', name: '中文' },
  { code: 'ja', name: '日本語' },
  { code: 'ko', name: '한국어' },
  { code: 'pt', name: 'Português' },
] as const;

export type LanguageCode = (typeof SUPPORTED_LANGUAGES)[number]['code'];

/**
 * Multi-language value type.
 */
export type MultiLanguageValue = Partial<Record<LanguageCode, string>>;

/**
 * Helper to check if a cardinality indicates required.
 */
export function isRequired(cardinality: string): boolean {
  const { min } = parseCardinality(cardinality);
  return min >= 1;
}

/**
 * Helper to check if a cardinality allows multiple items.
 */
export function allowsMultiple(cardinality: string): boolean {
  const normalized = normalizeCardinality(cardinality);
  return normalized.includes('*') || normalized.includes('..');
}

/**
 * Get minimum required items from cardinality.
 */
export function getMinItems(cardinality: string): number {
  return parseCardinality(cardinality).min;
}

/**
 * Get maximum allowed items from cardinality.
 */
export function getMaxItems(cardinality: string): number | undefined {
  return parseCardinality(cardinality).max;
}

/**
 * Bounds on the number of items of a SubmodelElementList.
 *
 * The cardinality qualifier of a list states how often the list itself
 * occurs (`[1]`, `[0..1]`), not how many items it holds; a list that occurs
 * once can hold any number of items unless its item declares a bound. Lists
 * that carry a multi-valued cardinality themselves keep it as item bound.
 */
export function getListItemBounds(schema: {
  cardinality: string;
  itemTemplate?: { cardinality: string } | null;
}, populated = false): { min: number; max?: number } {
  const list = parseCardinality(schema.cardinality);
  if (list.max === undefined || list.max > 1) {
    return list;
  }
  const item = schema.itemTemplate
    ? parseCardinality(schema.itemTemplate.cardinality)
    : undefined;
  const max = item?.max !== undefined && item.max > 1 ? item.max : undefined;
  // An optional list may be empty. Once populated, a minimum on
  // its row definition applies to the whole set of rows.
  const min = (list.min || populated) && item && item.min > 1
    ? Math.max(list.min, item.min)
    : list.min;
  return { min, max };
}

export function parseCardinality(
  cardinality: string
): { min: number; max?: number } {
  const normalized = normalizeCardinality(cardinality);
  const match = normalized.match(/^\[(\d+)(?:\.\.(\d+|\*))?\]$/);
  if (!match) return { min: 1, max: 1 };
  const min = Number.parseInt(match[1], 10);
  const maxGroup = match[2];
  if (!maxGroup) return { min, max: min };
  if (maxGroup === '*') return { min };
  return { min, max: Number.parseInt(maxGroup, 10) };
}

/**
 * Normalize common cardinality encodings to bracket format.
 */
export function normalizeCardinality(cardinality: string): string {
  const trimmed = (cardinality || '').trim();
  const mapping: Record<string, string> = {
    ZeroToOne: '[0..1]',
    ZeroToMany: '[0..*]',
    OneToMany: '[1..*]',
    TwoToMany: '[2..*]',
    Three: '[3]',
    One: '[1]',
    Zero: '[0]',
  };

  if (mapping[trimmed]) return mapping[trimmed];
  if (trimmed.startsWith('[') && trimmed.endsWith(']')) return trimmed;
  if (trimmed.includes('..')) return `[${trimmed}]`;
  if (/^\\d+$/.test(trimmed)) return `[${trimmed}]`;
  return trimmed;
}

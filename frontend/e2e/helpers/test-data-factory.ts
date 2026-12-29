/**
 * Test data factory for generating form data for E2E tests.
 *
 * Provides functions to generate valid and invalid test data
 * for various template types.
 */

import { readFileSync } from 'node:fs';
import { resolveFixturePath } from './fixtures-loader';

// ============================================================================
// Types
// ============================================================================

export interface NameplateFormData {
  UniqueProductIdentifier?: string;
  ManufacturerName?: Record<string, string>;
  AddressInformation: {
    PostalCode: string;
    CityName: Record<string, string>;
    CountryCode: string;
  };
  TypeNameOfProduct?: Record<string, string>;
  FamilyNameOfProduct?: Record<string, string>;
  OrderCodeOfProduct?: string;
  SerialNumber?: string;
  DateOfManufacture?: string;
  Markings?: ReturnType<typeof createNameplateMarking>[];
  [key: string]: unknown;
}

export interface PCFFormData {
  PCFIdentifier?: string;
  PCFDeclaredUnit?: string;
  PCFQuantityOfDeclaredUnit?: string;
  PCFCO2eq?: string;
  PCFBiogenicCarbonContent?: string;
  PCFProductDescription?: Record<string, string>;
  PCFLifecyclePhases?: string;
  PCFGeographicScope?: string;
  PCFReferenceYear?: string;
  [key: string]: unknown;
}

export interface CarbonFootprintFormData {
  PCFCalculationMethod?: string;
  PCFCO2eqDistribution?: {
    PCFGoodsAddressHandover?: {
      PCFStreet?: string;
      PCFCity?: string;
      PCFCountry?: string;
    };
  };
  [key: string]: unknown;
}

// ============================================================================
// Digital Nameplate Data
// ============================================================================

export const NAMEPLATE_V4 = { status: 'published', version: '4.0' } as const;

export function createNameplateMarking(type: string) {
  // Keep the fixture portable when the API runs on a different host.
  const svg = readFileSync(resolveFixturePath('nameplate-v4/test-marking.svg'), 'base64');
  return {
    TypeOfConformityRegulation: type,
    MarkingFile: {
      value: `data:image/svg+xml;base64,${svg}`,
      contentType: 'image/svg+xml',
    },
  };
}

/** The required fields of IDTA 02006-4-0. The product identifier is optional. */
export function createMinimalNameplateFormData(): NameplateFormData {
  return {
    ManufacturerName: { en: 'Minimal Manufacturer' },
    // Omission retains the unfinished marking from the v4 template.
    Markings: [],
    AddressInformation: {
      PostalCode: '1010',
      CityName: { en: 'Vienna' },
      CountryCode: 'AT',
    },
  };
}

export function createNameplateFormData(
  overrides?: Partial<NameplateFormData>
): NameplateFormData {
  return {
    ...createMinimalNameplateFormData(),
    UniqueProductIdentifier: 'https://example.com/products/test-product-001',
    ManufacturerName: { en: 'Test Manufacturer Inc.', de: 'Test Hersteller GmbH' },
    TypeNameOfProduct: { en: 'Test Product Model X1', de: 'Testprodukt Modell X1' },
    FamilyNameOfProduct: { en: 'Industrial Sensors' },
    OrderCodeOfProduct: 'OC-2024-TEST-001',
    SerialNumber: 'SN-2024-001-TEST',
    DateOfManufacture: '2024-01-15',
    Markings: [createNameplateMarking('Test marking')],
    ...overrides,
  };
}

/** Omit exactly one required v4 field, leaving the address valid. */
export function createNameplateWithoutManufacturer(): NameplateFormData {
  const data = createMinimalNameplateFormData();
  delete data.ManufacturerName;
  return data;
}

// ============================================================================
// PCF / Carbon Footprint Data
// ============================================================================

export const CARBON_FOOTPRINT = { status: 'published', version: '1.0.3' } as const;

/** Carbon Footprint has required lists and value lists, unlike Nameplate 4.0. */
export function createProductCarbonFootprint(unit = 'kg') {
  return {
    PcfCalculationMethods: ['BS PAS 2050'],
    PcfCO2eq: '12.5',
    ReferenceImpactUnitForCalculation: unit,
    QuantityOfMeasureForCalculation: '1',
    LifeCyclePhases: ['A1-A3'],
    PublicationDate: '2025-01-01T12:00:00Z',
  };
}

/** Isolate the required list by explicitly opting out of the optional source row. */
export function createFootprintListForm(items: ReturnType<typeof createProductCarbonFootprint>[]) {
  return {
    ProductCarbonFootprints: items,
    ProductOrSectorSpecificCarbonFootprints: [],
  };
}

/**
 * Generate valid PCF form data.
 */
export function createPCFFormData(overrides?: Partial<PCFFormData>): PCFFormData {
  const baseData: PCFFormData = {
    PCFIdentifier: 'PCF-2024-TEST-001',
    PCFDeclaredUnit: 'piece',
    PCFQuantityOfDeclaredUnit: '1',
    PCFCO2eq: '12.5',
    PCFBiogenicCarbonContent: '0.5',
    PCFProductDescription: {
      en: 'Test product carbon footprint declaration',
      de: 'CO2-Fußabdruck-Erklärung für Testprodukt',
    },
    PCFLifecyclePhases: 'A1-A3',
    PCFGeographicScope: 'DE',
    PCFReferenceYear: '2024',
  };

  return { ...baseData, ...overrides };
}

/**
 * Generate valid Carbon Footprint form data (IDTA 02023).
 */
export function createCarbonFootprintFormData(
  overrides?: Partial<CarbonFootprintFormData>
): CarbonFootprintFormData {
  const baseData: CarbonFootprintFormData = {
    PCFCalculationMethod: 'GHG Protocol',
    PCFCO2eqDistribution: {
      PCFGoodsAddressHandover: {
        PCFStreet: 'Industrial Way 42',
        PCFCity: 'Stuttgart',
        PCFCountry: 'DE',
      },
    },
    ...createPCFFormData(),
  };

  return { ...baseData, ...overrides };
}

/**
 * Generate invalid PCF data for validation testing.
 */
export function createInvalidPCFFormData(
  invalidationType: 'missing-required' | 'negative-co2' | 'invalid-lifecycle'
): PCFFormData {
  switch (invalidationType) {
    case 'missing-required':
      return {
        // Missing PCFIdentifier and PCFCO2eq
        PCFDeclaredUnit: 'piece',
      };
    case 'negative-co2':
      return {
        ...createPCFFormData(),
        PCFCO2eq: '-5.0', // Negative CO2 should be invalid
      };
    case 'invalid-lifecycle':
      return {
        ...createPCFFormData(),
        PCFLifecyclePhases: 'INVALID-PHASE',
      };
  }
}

// ============================================================================
// Generic Element Data
// ============================================================================

/**
 * Generate a string property value.
 */
export function createStringValue(prefix: string = 'Test'): string {
  return `${prefix}-${Date.now()}-${Math.random().toString(36).substring(7)}`;
}

/**
 * Generate a multi-language property value.
 */
export function createMultiLangValue(
  value: string,
  languages: string[] = ['en', 'de']
): Record<string, string> {
  const result: Record<string, string> = {};
  for (const lang of languages) {
    result[lang] = `${value} (${lang.toUpperCase()})`;
  }
  return result;
}

/**
 * Generate a file property value.
 */
export function createFileValue(
  filename: string = 'document.pdf',
  contentType: string = 'application/pdf'
): { path: string; contentType: string } {
  return {
    path: `https://example.com/files/${filename}`,
    contentType,
  };
}

/**
 * Generate a range property value.
 */
export function createRangeValue(
  min: number = 0,
  max: number = 100
): { min: string; max: string } {
  return {
    min: min.toString(),
    max: max.toString(),
  };
}

/**
 * Generate a reference element value.
 */
export function createReferenceValue(
  uri: string = 'https://example.com/reference'
): { keys: { type: string; value: string }[] } {
  return {
    keys: [{ type: 'GlobalReference', value: uri }],
  };
}

/**
 * Generate a date value in ISO format.
 */
export function createDateValue(daysFromNow: number = 0): string {
  const date = new Date();
  date.setDate(date.getDate() + daysFromNow);
  return date.toISOString().split('T')[0];
}

/**
 * Generate a datetime value in ISO format.
 */
export function createDateTimeValue(hoursFromNow: number = 0): string {
  const date = new Date();
  date.setHours(date.getHours() + hoursFromNow);
  return date.toISOString();
}

// ============================================================================
// Smart Mapper Test Data
// ============================================================================

/**
 * Generate CSV content for Smart Mapper testing.
 */
export function createMapperCSV(options?: {
  columns?: string[];
  rowCount?: number;
  includeHeader?: boolean;
}): string {
  const columns = options?.columns ?? [
    'ProductName',
    'SerialNumber',
    'Manufacturer',
    'ManufactureDate',
  ];
  const rowCount = options?.rowCount ?? 5;
  const includeHeader = options?.includeHeader ?? true;

  const lines: string[] = [];

  if (includeHeader) {
    lines.push(columns.join(','));
  }

  for (let i = 0; i < rowCount; i++) {
    const row = columns.map((col) => {
      if (col.toLowerCase().includes('date')) {
        return createDateValue(-i);
      }
      if (col.toLowerCase().includes('serial')) {
        return `SN-${1000 + i}`;
      }
      return `${col}-Value-${i + 1}`;
    });
    lines.push(row.join(','));
  }

  return lines.join('\n');
}

// ============================================================================
// Dataspace / Policy Test Data
// ============================================================================

/**
 * Generate policy configuration for testing.
 */
export function createPolicyConfig(
  accessLevel: 'public' | 'membership' | 'restricted',
  options?: {
    allowedBPNs?: string[];
    contractDuration?: string;
  }
): object {
  const base = {
    access_level: accessLevel,
  };

  if (accessLevel === 'restricted' && options?.allowedBPNs) {
    return {
      ...base,
      allowed_bpns: options.allowedBPNs,
    };
  }

  if (options?.contractDuration) {
    return {
      ...base,
      contract_duration: options.contractDuration,
    };
  }

  return base;
}

/**
 * Generate a BPN (Business Partner Number) for testing.
 */
export function createTestBPN(index: number = 1): string {
  return `BPNL00000000${String(index).padStart(4, '0')}`;
}

// ============================================================================
// Collection / List Test Data
// ============================================================================

/**
 * Generate a collection element with nested data.
 */
export function createCollectionData(
  elements: Record<string, unknown>
): Record<string, unknown> {
  return elements;
}

/**
 * Generate a list element with multiple items.
 */
export function createListData<T>(
  itemCount: number,
  itemFactory: (index: number) => T
): T[] {
  return Array.from({ length: itemCount }, (_, i) => itemFactory(i));
}

// ============================================================================
// Form State Snapshots
// ============================================================================

/**
 * Create a complete form state snapshot for comparison.
 */
export function createFormStateSnapshot(
  templateName: string,
  formData: Record<string, unknown>,
  metadata?: {
    validationState?: 'valid' | 'invalid' | 'pending';
    dirtyFields?: string[];
  }
): {
  templateName: string;
  formData: Record<string, unknown>;
  timestamp: string;
  metadata?: object;
} {
  return {
    templateName,
    formData,
    timestamp: new Date().toISOString(),
    metadata,
  };
}

import { test, expect } from '@playwright/test';
import type { PCFActivity } from '../../../src/types/pcf';
import { APIClient } from '../../helpers/api-client';
import { CARBON_FOOTPRINT, createProductCarbonFootprint } from '../../helpers/test-data-factory';

const API_BASE_URL = process.env.VITE_API_URL || 'http://localhost:8000';

// Synthetic inputs give the test an independent expected total. The first
// activity deliberately supplies an incorrect result that must be recalculated.
const activities: PCFActivity[] = [
  {
    id: 'furnace',
    name: 'Furnace fuel',
    category: 'scope1',
    quantity: 3,
    unit: 'L',
    factor_value: 2.5,
    factor_unit: 'kg CO2e/L',
    co2e_kg: 300,
  },
  {
    id: 'power',
    name: 'Power',
    category: 'scope2',
    quantity: 20,
    unit: 'kWh',
    factor_value: 0.25,
    factor_unit: 'kg CO2e/kWh',
  },
  {
    id: 'steel',
    name: 'Steel',
    category: 'scope3',
    quantity: 0.02,
    unit: 't',
    factor_value: 2,
    factor_unit: 'kg CO2e/kg',
  },
];

async function carbonSchema(api: APIClient) {
  const schema = await api.getTemplateSchema('Carbon Footprint', CARBON_FOOTPRINT);
  expect(schema).toMatchObject({
    idShort: 'CarbonFootprint',
    template: { name: 'Carbon Footprint', ...CARBON_FOOTPRINT },
  });
  return schema;
}

test.describe('CO2e Calculation', () => {
  let api: APIClient;

  test.beforeEach(({ request }) => {
    api = new APIClient(request, API_BASE_URL);
  });

  test.describe('Emission Factor Search', () => {
    test('can search emission factors', async () => {
      const results = await api.searchEmissionFactors('electricity');
      expect(results).toContainEqual(
        expect.objectContaining({
          id: 'ef-electricity-eu-avg',
          name: expect.stringMatching(/Electricity/i),
        })
      );
      expect(await api.searchEmissionFactors('no-such-emission-factor-9387')).toEqual([]);
    });

    test('emission factors include unit and value', async () => {
      const factors = await api.searchEmissionFactors('electricity');
      expect(factors).toContainEqual(
        expect.objectContaining({
          id: 'ef-electricity-eu-avg',
          factor_unit: 'kg CO2e/kWh',
          factor_value: 0.295,
        })
      );
      for (const factor of factors) {
        expect(factor.factor_unit).toMatch(/\S/);
        expect(Number.isFinite(factor.factor_value)).toBe(true);
      }
    });

    test('emission factors include source', async () => {
      const factors = await api.searchEmissionFactors('electricity');
      expect(factors).toContainEqual(
        expect.objectContaining({ id: 'ef-electricity-eu-avg', source: 'EEA 2022' })
      );
      for (const factor of factors) expect(factor.source).toMatch(/\S/);
    });
  });

  test.describe('PCF Calculation', () => {
    test('calculates total CO2e from form data', async () => {
      const result = await api.calculatePCF({ activities });
      // 3 L × 2.5 + 20 kWh × 0.25 + 20 kg × 2.
      expect(result.total_co2e_kg).toBeCloseTo(52.5);
      expect(result.warnings).toEqual([]);
    });

    test('calculation includes breakdown by scope', async () => {
      const result = await api.calculatePCF({ activities });
      expect(result.activities).toHaveLength(3);
      expect(result.activities).toEqual(
        expect.arrayContaining([
          expect.objectContaining({ id: 'furnace', category: 'scope1', co2e_kg: 7.5 }),
          expect.objectContaining({ id: 'power', category: 'scope2', co2e_kg: 5 }),
          expect.objectContaining({ id: 'steel', category: 'scope3', co2e_kg: 40 }),
        ])
      );
    });
  });

  test.describe('PCF Validation', () => {
    test('validates PCF form data against IDTA 02023', async () => {
      const schema = await carbonSchema(api);
      const item = createProductCarbonFootprint();
      const valid = await api.validatePCF({ ProductCarbonFootprints: [item] }, schema);
      expect(valid.valid).toBe(true);
      expect(valid.errors).toEqual([]);

      const invalid = await api.validatePCF(
        { ProductCarbonFootprints: [{ ...item, PcfCO2eq: '' }] },
        schema
      );
      expect(invalid.valid).toBe(false);
      expect(invalid.errors).toContainEqual(
        expect.objectContaining({ field: 'PcfCO2eq', rule_id: 'pcf_required_pcfco2eq' })
      );
    });

    test('returns completeness score', async () => {
      const schema = await carbonSchema(api);
      const empty = await api.validatePCF({}, schema);
      const partial = await api.validatePCF(
        { ProductCarbonFootprints: [{ PcfCO2eq: '10.5' }] },
        schema
      );
      expect(empty.completeness_score).toBe(0);
      // One of the five required and two recommended fields is populated.
      expect(partial.completeness_score).toBeCloseTo(1 / 7, 2);
    });
  });
});

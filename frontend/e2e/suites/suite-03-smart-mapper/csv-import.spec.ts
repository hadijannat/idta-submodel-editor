import { test, expect, type Page } from '@playwright/test';
import type { DatasetProfile, MapperSuggestedMapping } from '../../../src/types/mapper';
import { APIClient } from '../../helpers/api-client';
import { loadCsvBuffer } from '../../helpers/fixtures-loader';
import { openNameplateV4 } from '../../helpers/template-editor';
import { NAMEPLATE_V4 } from '../../helpers/test-data-factory';

const API_BASE_URL = process.env.VITE_API_URL || 'http://localhost:8000';
const nameplate = { name: 'Digital Nameplate', ...NAMEPLATE_V4 };
const csv = 'nameplate-complete.csv';
const malformed = 'nameplate-malformed.csv';

function profile(api: APIClient, file = csv) {
  return api.uploadMapperFile(loadCsvBuffer(file), file);
}

function source(dataset: DatasetProfile) {
  return {
    template_name: nameplate.name,
    ...NAMEPLATE_V4,
    profile_id: dataset.profile_id,
  };
}

async function suggest(api: APIClient, dataset: DatasetProfile) {
  // Exercise header and field matching without contacting external dictionaries.
  return api.getMapperSuggestions({ ...source(dataset), use_semantics: false });
}

function mapColumn(mapping: MapperSuggestedMapping) {
  return {
    source: { column_name: mapping.source_column, column_index: mapping.source_index },
    target: {
      id_short_path: mapping.target_path,
      element_type: mapping.target_type,
      value_type: mapping.target_value_type,
      language: mapping.target_type === 'MultiLanguageProperty' ? 'en' : null,
    },
  };
}

async function uploadInEditor(page: Page, buffer: Buffer) {
  await openNameplateV4(page);
  await page
    .getByRole('button', { name: /smart.*mapper/i })
    .first()
    .click();
  const panel = page.locator('.smart-mapper');
  await expect(panel).toBeVisible();
  const input = panel.locator('input#smart-mapper-file');
  await expect(input).toBeVisible();
  await input.setInputFiles({ name: csv, mimeType: 'text/csv', buffer });
  const button = panel.getByRole('button', { name: /profile file/i }).first();
  await expect(button).toBeEnabled({ timeout: 5000 });
  await button.click();
  return panel;
}

async function profileInEditor(page: Page) {
  const panel = await uploadInEditor(page, loadCsvBuffer(csv));
  await expect(panel.locator('.smart-mapper-layout')).toBeVisible({ timeout: 15000 });
  return panel;
}

test.describe('CSV Import', () => {
  let api: APIClient;

  test.beforeEach(({ request }) => {
    api = new APIClient(request, API_BASE_URL);
  });

  test.describe('API-Based CSV Import', () => {
    test('can upload CSV file and get column profile', async () => {
      const result = await profile(api);
      expect(result.profile_id).toMatch(/\S/);
      expect(result.file).toMatchObject({ name: csv, size: loadCsvBuffer(csv).length });
      expect(result.columns).toHaveLength(14);
      expect(result.sample_rows).toHaveLength(5);
      expect(result.sample_rows[0][3]).toBe('SN-2024-001');
    });

    test('column profile includes data types', async () => {
      const { columns } = await profile(api);
      expect(columns).toEqual(
        expect.arrayContaining([
          expect.objectContaining({ name_original: 'SerialNumber', inferred_type: 'string' }),
          expect.objectContaining({ name_original: 'YearOfConstruction', inferred_type: 'number' }),
          expect.objectContaining({ name_original: 'DateOfManufacture', inferred_type: 'date' }),
        ])
      );
      for (const column of columns) {
        expect(column.name_original).toMatch(/\S/);
        expect(column.inferred_type).toMatch(/\S/);
        expect(column.examples.length).toBeGreaterThan(0);
      }
    });

    test('auto-suggest generates mappings', async () => {
      const { suggestions, target_fields } = await suggest(api, await profile(api));
      expect(suggestions).toContainEqual(
        expect.objectContaining({
          source_column: 'SerialNumber',
          target_path: 'SerialNumber',
          target_type: 'Property',
        })
      );
      expect(target_fields).toContainEqual(
        expect.objectContaining({ id_short_path: 'UniqueProductIdentifier' })
      );
    });

    test('mappings include source and target paths', async () => {
      const dataset = await profile(api);
      const { suggestions, target_fields } = await suggest(api, dataset);
      expect(suggestions).toContainEqual(
        expect.objectContaining({
          source_column: 'ManufacturerName',
          target_path: 'ManufacturerName',
          target_type: 'MultiLanguageProperty',
        })
      );
      for (const mapping of suggestions) {
        expect(dataset.columns[mapping.source_index].name_original).toBe(mapping.source_column);
        expect(target_fields).toContainEqual(
          expect.objectContaining({
            id_short_path: mapping.target_path,
            element_type: mapping.target_type,
          })
        );
        expect(mapping.confidence).toBeGreaterThanOrEqual(0);
        expect(mapping.confidence).toBeLessThanOrEqual(1);
      }
    });

    test('apply mappings returns form data', async () => {
      const dataset = await profile(api);
      const { suggestions } = await suggest(api, dataset);
      const result = await api.applyMapperMappings({
        ...source(dataset),
        output_format: 'form',
        row_index: 0,
        recipe: {
          name: 'Nameplate CSV example',
          schema_version: '1.0.0',
          template: nameplate,
          source_profile: { format: 'csv', header_row: dataset.header_row },
          mode: { type: 'single', group_by: [] },
          mappings: suggestions.map(mapColumn),
        },
      });
      expect(result.diagnostics.filter((entry) => entry.severity === 'error')).toEqual([]);
      expect(result.form_data).toMatchObject({
        elements: {
          ManufacturerName: { value: { en: 'Acme Industrial Inc.' } },
          SerialNumber: { value: 'SN-2024-001' },
          DateOfManufacture: { value: '2024-01-15' },
        },
      });
    });
  });

  test.describe('UI-Based CSV Import', () => {
    test('can upload CSV via UI', async ({ page }) => {
      const panel = await profileInEditor(page);
      await expect(panel.locator('.smart-mapper-column').first()).toBeVisible({ timeout: 15000 });
      await expect(panel.locator('.smart-mapper-meta').first()).toContainText(csv);
    });

    test('shows column preview after upload', async ({ page }) => {
      const panel = await profileInEditor(page);
      const columns = panel.locator('.smart-mapper-column-title strong');
      await expect(columns.first()).toBeVisible({ timeout: 15000 });
      await expect(columns).toHaveCount(14);
      await expect(columns.nth(3)).toHaveText('SerialNumber');
      const meta = panel.locator('.smart-mapper-meta').first();
      await expect(meta).toBeVisible();
      await expect(meta).toContainText(/14 columns/i);
    });
  });

  test.describe('Malformed CSV Handling', () => {
    test('handles malformed CSV gracefully', async () => {
      const dataset = await profile(api, malformed);
      expect(dataset.profile_id).toMatch(/\S/);
      expect(dataset.sample_rows).toHaveLength(5);
      expect(dataset.sample_rows[0][3]).toBe('invalid-date');
      expect(dataset.columns[3]).toMatchObject({
        name_original: 'DateOfManufacture',
        inferred_type: 'mixed',
      });
      expect(dataset.sample_rows[4][1]).toBe('Quoted "Company" Name');
    });

    test('says what to check when the file is not UTF-8', async ({ page }) => {
      const panel = await uploadInEditor(page, Buffer.from('Name,Größe\nMotor,1\n', 'latin1'));
      await expect(panel.locator('.smart-mapper-error')).toContainText('saved as UTF-8');
    });

    test('missing values are handled', async () => {
      const dataset = await profile(api, malformed);
      expect(dataset.sample_rows[1]).toEqual([
        null,
        'Missing URI Corp',
        'SN-BAD-002',
        '2024-01-15',
      ]);
      expect(dataset.sample_rows[3]).toEqual([
        'https://example.com/partial',
        null,
        'SN-BAD-003',
        null,
      ]);
      expect(dataset.columns.map(({ null_rate }) => null_rate)).toEqual([0.2, 0.2, 0, 0.2]);
    });
  });
});

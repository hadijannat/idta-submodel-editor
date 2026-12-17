import { test, expect } from '@playwright/test';
import { APIClient } from '../../helpers/api-client';

const API_BASE_URL = process.env.VITE_API_URL || 'http://localhost:8000';
const provider = 'eclass_offline';

// Exercise the real offline API and the entries in eclass_sample.json.
// These cases do not require a licensed ECLASS web service or test its contents.
test.describe('ECLASS offline sample search', () => {
  let api: APIClient;
  test.beforeEach(({ request }) => {
    api = new APIClient(request, API_BASE_URL);
  });

  test('can search ECLASS dictionary', async () => {
    const response = await api.searchSemantic('torque', { provider });
    expect(response.query).toBe('torque');
    expect(response.total).toBeGreaterThan(0);
    expect(response.results).toContainEqual(
      expect.objectContaining({ canonicalId: '0173-1#02-AAO677#002', preferredName: 'Torque' })
    );
  });

  test('search results include IRDI', async () => {
    const response = await api.searchSemantic('manufacturer', { provider, limit: 5 });
    expect(response.results).toContainEqual(
      expect.objectContaining({
        kind: 'property',
        canonicalId: '0173-1#02-AAB113#004',
        preferredName: 'Manufacturer name',
      })
    );
  });

  test('search results include preferred name', async () => {
    const response = await api.searchSemantic('nominal voltage', { provider, limit: 5 });
    expect(response.results).toContainEqual(
      expect.objectContaining({
        canonicalId: '0173-1#02-BAA122#005',
        preferredName: 'Rated voltage',
        unitHint: 'V',
      })
    );
  });

  test('search results indicate source', async () => {
    const response = await api.searchSemantic('voltage', { provider, limit: 5 });
    expect(response.results.length).toBeGreaterThan(0);
    for (const result of response.results) expect(result.provider).toBe(provider);
  });

  test('empty search returns empty results', async () => {
    const query = 'xyznonexistentterm123';
    const response = await api.searchSemantic(query, { provider, limit: 5 });
    expect(response).toEqual({ query, total: 0, results: [] });
  });

  test('limit parameter is respected', async () => {
    // Both the torque and manufacturer definitions contain "of".
    const response = await api.searchSemantic('of', { provider, limit: 1 });
    expect(response.total).toBeGreaterThan(1);
    expect(response.results).toHaveLength(1);
  });
});

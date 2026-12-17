// SPDX-License-Identifier: MPL-2.0
import type { APIRequestContext } from '@playwright/test';
import { describe, expect, it, vi } from 'vitest';
import { MockableAPIClient } from '../../../e2e/helpers/mock-api-client';
import { getMockSemanticSearchResponse } from '../../../e2e/helpers/mock-services';

describe('Optional semantic search fixtures', () => {
  it('uses the offline manufacturer identifier and reports the total before limiting results', () => {
    const { results } = getMockSemanticSearchResponse('Manufacturer');
    expect(results).toMatchObject([
      {
        canonicalId: '0173-1#02-AAB113#004',
        preferredName: 'Manufacturer name',
        provider: 'eclass_offline',
        kind: 'property',
      },
    ]);
    const limited = getMockSemanticSearchResponse('temperature', { limit: 1 });
    expect(limited.total).toBe(2);
    expect(limited.results).toHaveLength(1);
    expect(limited.results[0].preferredName).toBe('Temperature sensor');
  });

  it('keeps forced mock responses offline and respects the selected provider', async () => {
    const get = vi.fn();
    const api = new MockableAPIClient(
      { get } as unknown as APIRequestContext,
      'https://example.invalid',
      {
        forceMock: { semantic: true },
      }
    );
    const data = await api.searchSemantic('manufacturer', { provider: 'iec_cdd_offline' });
    expect(data).toEqual({ query: 'manufacturer', total: 0, results: [] });
    expect(get).not.toHaveBeenCalled();
  });

  it('propagates a real service failure instead of substituting fixture results', async () => {
    const get = vi.fn().mockRejectedValue(new Error('lookup unavailable'));
    const api = new MockableAPIClient(
      { get } as unknown as APIRequestContext,
      'https://example.invalid'
    );
    await expect(
      api.searchSemantic('manufacturer', { provider: 'eclass_offline' })
    ).rejects.toThrow('lookup unavailable');
    expect(get).toHaveBeenCalledWith(
      'https://example.invalid/api/semantic/search?q=manufacturer&provider=eclass_offline',
      { failOnStatusCode: true }
    );
  });
});

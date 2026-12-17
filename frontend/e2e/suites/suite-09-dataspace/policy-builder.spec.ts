/**
 * Policy Builder Tests
 *
 * Tests for ODRL policy creation and management.
 * Uses a forced Dataspace mock and checks local ODRL fixtures.
 */

import { test, expect } from '@playwright/test';
import { createMockableAPIClient, MockableAPIClient } from '../../helpers/mock-api-client';
import { loadPolicyFixture } from '../../helpers/fixtures-loader';
import { createPolicyConfig, createTestBPN } from '../../helpers/test-data-factory';

const API_BASE_URL = process.env.VITE_API_URL || 'http://localhost:8000';

test.describe('Policy Builder', () => {
  let api: MockableAPIClient;

  test.beforeEach(async ({ request }) => {
    api = await createMockableAPIClient(request, API_BASE_URL, {
      forceMock: { dataspace: true },
    });
  });

  test.describe('Policy Templates', () => {
    test('can list policy templates', async () => {
      const templates = await api.getPolicyTemplates();

      expect(Array.isArray(templates)).toBe(true);
      expect(templates.length).toBeGreaterThan(0);
    });

    test('templates include unrestricted access', async () => {
      const templates = await api.getPolicyTemplates();

      const unrestricted = templates.find(
        (t) => t.name.toLowerCase().includes('unrestricted') ||
               t.name.toLowerCase().includes('public')
      );

      expect(unrestricted).toBeDefined();
    });

    test('templates have required properties', async () => {
      const templates = await api.getPolicyTemplates();

      for (const template of templates) {
        expect(template.id).toBeDefined();
        expect(template.name).toBeDefined();
        expect(template.description).toBeDefined();
      }
    });
  });

  test.describe('Policy Preview', () => {
    test('can preview unrestricted policy', async () => {
      const config = createPolicyConfig('public');

      const odrl = await api.previewPolicy(config);

      expect(odrl).toBeDefined();
      expect(odrl).toHaveProperty('@context');
      expect(odrl).toHaveProperty('permission');
    });

    test('can preview BPN-restricted policy', async () => {
      const config = createPolicyConfig('restricted', {
        allowedBPNs: [createTestBPN(1), createTestBPN(2)],
      });

      const odrl = await api.previewPolicy(config);

      expect(odrl).toBeDefined();
      const odrlString = JSON.stringify(odrl);
      expect(odrlString).toContain('BPNL');
    });

    test('membership policy includes Catena-X constraint', async () => {
      const config = createPolicyConfig('membership');

      const odrl = await api.previewPolicy(config);

      const odrlString = JSON.stringify(odrl);
      expect(
        odrlString.includes('Membership') || odrlString.includes('catenax')
      ).toBe(true);
    });
  });

  test.describe('Policy Fixtures', () => {
    test('unrestricted fixture matches expected structure', () => {
      const fixture = loadPolicyFixture('unrestricted-access');
      expect(fixture.config.access_level).toBe('public');
      expect(fixture.expectedOdrl).toMatchObject({
        '@type': 'Set',
        permission: [{ action: 'use', constraint: [] }],
      });
    });

    test('BPN-restricted fixture includes allowed BPNs', () => {
      const fixture = loadPolicyFixture('bpn-restricted');
      const allowed = [createTestBPN(1), createTestBPN(2)];
      expect(fixture.config).toEqual({ access_level: 'restricted', allowed_bpns: allowed });
      expect(fixture.expectedOdrl).toMatchObject({
        permission: [
          {
            action: 'use',
            constraint: [
              {
                leftOperand: 'cx-policy:BusinessPartnerNumber',
                operator: 'isAnyOf',
                rightOperand: allowed,
              },
            ],
          },
        ],
      });
    });
  });
});

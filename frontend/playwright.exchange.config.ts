import { mkdtempSync, realpathSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { defineConfig, devices } from '@playwright/test';

/**
 * The exchange workflow against a stand of its own, without Docker. Build Studio first.
 *
 *   PYTHON=<python with the backend's packages> npx playwright test -c playwright.exchange.config.ts
 *
 * `interop/dataspace/qualify_studio.py` sets STUDIO_STAND to run the same test against
 * real connectors.
 */
const given = process.env.STUDIO_STAND;
const url = given ?? 'http://127.0.0.1:18080';
const folder = () => join(realpathSync(mkdtempSync(join(tmpdir(), 'studio-stand-'))), 'exchange');

export default defineConfig({
  testDir: './e2e/suites/suite-12-exchange',
  timeout: given ? 30 * 60_000 : 3 * 60_000,
  expect: { timeout: 20_000 },
  workers: 1,
  reporter: 'list',
  outputDir: process.env.STUDIO_RESULTS ?? 'test-results',
  use: { ...devices['Desktop Chrome'], baseURL: url, actionTimeout: 15_000, trace: 'off' },
  webServer: given
    ? undefined
    : {
        command: `"${process.env.PYTHON ?? 'python3'}" ../interop/dataspace/studio_stand.py --root "${folder()}"`,
        url: url + '/health',
        timeout: 60_000,
      },
});

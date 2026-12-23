import { mkdtempSync, realpathSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { defineConfig, devices } from '@playwright/test';

/**
 * Licensed dictionaries in both editors, with synthetic releases. Build the frontend first.
 *
 *   PYTHON=<python with the backend's packages> npx playwright test -c playwright.dictionaries.config.ts
 */
const url = 'http://127.0.0.1:18082';
const folder = () => join(realpathSync(mkdtempSync(join(tmpdir(), 'dictionary-stand-'))), 'stand');

export default defineConfig({
  testDir: './e2e/suites/suite-13-dictionaries',
  timeout: 90_000,
  expect: { timeout: 15_000 },
  workers: 1,
  reporter: 'list',
  outputDir: process.env.STUDIO_RESULTS ?? 'test-results',
  use: { ...devices['Desktop Chrome'], baseURL: url, actionTimeout: 15_000, trace: 'off' },
  webServer: {
    command: `"${process.env.PYTHON ?? 'python3'}" ../interop/semantic/dictionary_stand.py --root "${folder()}"`,
    url: url + '/health',
    timeout: 60_000,
  },
});

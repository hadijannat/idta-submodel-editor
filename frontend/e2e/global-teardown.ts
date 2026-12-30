/**
 * Global teardown for E2E tests.
 *
 * Report the summary from this test run.
 */

import type { FullConfig } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';

// eslint-disable-next-line @typescript-eslint/no-unused-vars
export default async function globalTeardown(_config: FullConfig): Promise<void> {
  console.log('\n🧹 E2E Test Teardown');
  console.log('━'.repeat(50));

  // Playwright owns browser downloads. The conformance runner cleans its
  // own temporary directory. Never remove another process's files by name.
  // Log test summary if available
  const testResultsPath = path.join(process.cwd(), 'test-results', 'e2e-summary.json');

  if (fs.existsSync(testResultsPath)) {
    try {
      const summary = JSON.parse(fs.readFileSync(testResultsPath, 'utf-8'));

      console.log('\n📊 Test Summary');
      console.log('━'.repeat(50));
      console.log(`   Total: ${summary.total ?? 'N/A'}`);
      console.log(`   Passed: ${summary.passed ?? 'N/A'}`);
      console.log(`   Failed: ${summary.failed ?? 'N/A'}`);
      console.log(`   Skipped: ${summary.skipped ?? 'N/A'}`);
      console.log(`   Duration: ${summary.duration ?? 'N/A'}`);
    } catch {
      // Ignore errors reading summary
    }
  }

  console.log('\n✅ Teardown complete\n');
}

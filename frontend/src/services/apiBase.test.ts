// SPDX-License-Identifier: MPL-2.0
import { afterEach, expect, it, vi } from 'vitest';

afterEach(() => {
  vi.unstubAllEnvs();
  vi.resetModules();
});

it.each([
  [true, '', ''],
  [false, '', 'http://localhost:8000'],
  [true, 'https://editor.example/api-root/', 'https://editor.example/api-root'],
  [false, 'https://editor.example', 'https://editor.example'],
] as const)(
  'gives the service address with production=%s and override %s',
  async (prod, override, base) => {
    vi.stubEnv('PROD', prod);
    vi.stubEnv('VITE_API_URL', override);
    const { API_BASE_URL } = await import('./apiBase');
    expect(API_BASE_URL).toBe(base);
    // The client still offers the address to the modules that import it from there.
    expect((await import('./api')).API_BASE_URL).toBe(base);
    expect(Object.keys(await import('./apiBase'))).toEqual(['API_BASE_URL']);
  }
);

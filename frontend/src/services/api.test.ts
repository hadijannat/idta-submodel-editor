import { afterEach, expect, it, vi } from 'vitest';

afterEach(() => {
  vi.unstubAllEnvs();
  vi.resetModules();
});

it.each([
  [true, '', ''],
  [false, '', 'http://localhost:8000'],
  [true, 'https://editor.example/api-root/', 'https://editor.example/api-root'],
] as const)(
  'resolves template links with production=%s and override %s',
  async (prod, override, base) => {
    vi.stubEnv('PROD', prod);
    vi.stubEnv('VITE_API_URL', override);
    const { templateDocumentUrl } = await import('./api');
    expect(templateDocumentUrl('Test template', 'json', 'published', '1.0.1')).toBe(
      base + '/api/templates/Test%20template/documents/json?status=published&version=1.0.1'
    );
  }
);

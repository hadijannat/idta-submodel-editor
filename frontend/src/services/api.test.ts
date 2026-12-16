import { afterEach, expect, it, vi } from 'vitest';

afterEach(() => {
  vi.unstubAllGlobals();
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

const release = { version: '2.0.4', path: 'published/Handover Documentation/2/0/4', sha: null };

it.each([
  { name: 'an object', data: { versions: [release] } },
  { name: 'a null entry', data: [null] },
  { name: 'a missing identifier', data: [{ ...release, version: null }] },
  { name: 'a blank identifier', data: [{ ...release, version: ' ' }] },
  { name: 'duplicate identifiers', data: [release, release] },
  { name: 'a non-boolean latest flag', data: [{ ...release, latest: 'false' }] },
  { name: 'a non-boolean sample flag', data: [{ ...release, sample_only: {} }] },
])('rejects a version list containing $name', async ({ data }) => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json(data)));
  const { getTemplateVersions } = await import('./api');
  await expect(getTemplateVersions('Handover Documentation')).rejects.toThrow(
    'Invalid template version list'
  );
});

it('keeps legacy version fragments and accepts an empty list', async () => {
  const versions = [{ ...release, version: '2/0/3', latest: null, sample_only: false }, release];
  vi.stubGlobal(
    'fetch',
    vi.fn().mockResolvedValueOnce(Response.json(versions)).mockResolvedValueOnce(Response.json([]))
  );
  const { getTemplateVersions } = await import('./api');
  await expect(getTemplateVersions('Handover Documentation')).resolves.toEqual(versions);
  await expect(getTemplateVersions('Handover Documentation')).resolves.toEqual([]);
});

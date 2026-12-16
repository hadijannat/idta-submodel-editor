// @vitest-environment node
import { describe, expect, it, vi } from 'vitest';
import { matchSources } from './api';
import {
  classicUrl,
  compareHub,
  csv,
  findRows,
  indexLibrary,
  isLibrary,
  quickSearch,
  releaseCsv,
  sourceUrl,
  type Library,
  type Release,
  type TemplateLine,
} from './libraryIndex';
import type { Catalogue, Template } from './types';

const sha256 = 'f'.repeat(64);
const semanticId = 'urn:hand-over';
const pin: Template = {
  title: 'Handover Documentation',
  number: '02004',
  semanticId,
  version: '2.0.3',
  sha256,
  environment: { submodels: [{ modelType: 'Submodel', id: 'urn:test' }] },
};
const guides = { '02004': pin } as Catalogue;
const release = (version: string): Release => ({
  version,
  path: 'published/Handover Documentation/' + version.split('.').join('/'),
  primary: 'form.aasx',
  pdf: null,
  files: [
    { name: 'form.aasx', sha256: '02034' + 'a'.repeat(59), bytes: 8, opens: false, sample: false },
    { name: 'form.json', sha256, bytes: 10, opens: true, sample: false },
  ],
  checks: {
    schema: true,
    idShort: 'HandoverDocumentation',
    semanticId,
    fields: ['DocumentVersion'],
    preserved: true,
    exported: true,
    reopened: true,
    reader: true,
    instance: true,
    model: true,
    transfer: 'blocked',
    blockers: ['identity'],
  },
});
const entry: TemplateLine = {
  number: '02004',
  name: pin.title,
  title: pin.title,
  status: 'published',
  releases: [release('2.0.4'), release('2.0.3')],
};
const library: Library = { commit: 'a'.repeat(40), entries: [entry] };
const index = indexLibrary(library, guides);

describe('The release shown to a supplier', () => {
  it('can reject an incomplete release index without rendering it', () => {
    expect(isLibrary(library)).toBe(true);
    expect(isLibrary({ ...library, entries: [{ ...entry, releases: [] }] })).toBe(false);
    const invalid = structuredClone(library);
    invalid.entries[0].releases[0].files[0].bytes = -1;
    expect(isLibrary(invalid)).toBe(false);
  });
  it.each([
    { checks: { fields: [{}] } },
    { checks: { blockers: [null] } },
    { checks: { exported: 'false' } },
    { checks: { semanticId: [] } },
    { pdf: {} },
    { primary: 'missing.json' },
    { files: [{ opens: 'false' }] },
  ])('does not present malformed evidence as a pass (%o)', (patch) => {
    const next = structuredClone(library);
    const release = next.entries[0].releases[0];
    if (patch.checks) Object.assign(release.checks, patch.checks);
    else if (patch.files) Object.assign(release.files[0], patch.files[0]);
    else Object.assign(release, patch);
    expect(isLibrary(next)).toBe(false);
  });

  it('distinguishes the newest patch, the specific guided pin, and a request for history', () => {
    expect(findRows(index, '', 'published', 'any', false).map((r) => r.release.version)).toEqual([
      '2.0.4',
    ]);
    expect(findRows(index, '', 'all', 'guided', false)).toEqual([index[0][1]]);
    expect(findRows(index, 'IDTA02004 v2.0.3', 'all', 'any', false)).toEqual([index[0][1]]);
    expect(findRows(index, '2.0.30', 'all', 'any', true)).toHaveLength(0);
    expect(findRows(index, '', 'all', 'any', true)).toHaveLength(2);
    expect(findRows(index, '02034', 'all', 'any', true)).toHaveLength(0);
    expect(quickSearch(guides, 'Ubergabedokumentation 02004 v2.0.3')('02004')).toBe(true);
    expect(quickSearch(guides, '2.0.4')('02004')).toBe(false);
  });
  it('recognises parts, semantic identifiers, field names and file digests', () => {
    const parts = indexLibrary(
      { ...library, entries: ['02035-1', '02035-2'].map((number) => ({ ...entry, number })) },
      guides
    );
    expect(findRows(parts, '02035', 'all', 'any', false)).toHaveLength(2);
    expect(findRows(parts, 'IDTA 02035-2', 'all', 'any', false)).toEqual([parts[1][0]]);
    expect(
      findRows(index, 'urn:hand-over documentversion ' + sha256, 'published', 'any', false)
    ).toHaveLength(1);
  });
  it.each(['sample', 'unreadable', 'digest', 'semantic', 'deprecated'])(
    'fails closed for %s data',
    (reason) => {
      const next = structuredClone(library);
      const earlier = next.entries[0].releases[1];
      const json = earlier.files[1];
      if (reason === 'sample') json.sample = true;
      if (reason === 'unreadable') json.opens = false;
      if (reason === 'digest') json.sha256 = 'b'.repeat(64);
      if (reason === 'semantic') earlier.checks.semanticId = 'urn:other';
      if (reason === 'deprecated') next.entries[0].status = 'deprecated';
      const rows = indexLibrary(next, guides);
      expect(findRows(rows, '', 'all', 'guided', true)).toHaveLength(0);
      if (reason === 'sample' || reason === 'unreadable') expect(rows[0][1].formats).toEqual([]);
    }
  );
  it('keeps classic export, original inspection and buyer delivery independent', () => {
    const [row] = findRows(index, '', 'published', 'classic', false);
    expect(row.formats).toEqual(['JSON']);
    expect(findRows(index, '', 'all', 'both', true)).toHaveLength(0);
    expect(findRows(index, '', 'all', 'zip', true)).toHaveLength(0);
    const text = releaseCsv([row], library.commit);
    expect(text).toContain(
      '"IDTA 02004","Handover Documentation","published","v2.0.4","No","JSON","Pass","blocked","identity"'
    );
    expect(text).toContain(sourceUrl(library.commit, row.release.path, 'tree'));
    expect(classicUrl(entry, entry.releases[1])).toBe(
      '/?template=Handover+Documentation&version=2.0.3&status=published'
    );
    expect(sourceUrl(library.commit, 'files/a #?.json')).toMatch(/files\/a%20%23%3F\.json$/);
    expect(csv([['\t=1+1', '+1', '-1', ' @foo', 'a,"b"']])).toBe(
      '\ufeff"\'\t=1+1","\'+1","\'-1","\' @foo","a,""b"""\r\n'
    );
  });
  it('requires an unambiguous series and major/minor pair for website links', () => {
    const item = { number: entry.number, title: entry.title, version: '2.0', status: 'Published' };
    const rows = compareHub(
      [item, { ...item, status: 'Deprecated' }, { ...item, version: '2.1' }],
      index
    );
    expect(rows.map((r) => r.relation)).toEqual(['matched', 'status', 'unmatched']);
    expect(compareHub([item], [...index, ...index])[0].row).toBeUndefined();
  });
  it('checks original bytes independently of file name and skips unrelated file sizes', async () => {
    const data = new Blob(['form']);
    const info = {
      sha256: '07397d633f25a7101990a75864ae03d5a3b9ac07c4ed6accbc52cbfd7d7c13b4',
      bytes: 4,
    };
    const read = vi.spyOn(data, 'arrayBuffer');
    expect(await matchSources(data, [{ ...info, bytes: 5 }])).toEqual([]);
    expect(read).not.toHaveBeenCalled();
    const originals = ['original.json', 'alias.json'].map((name) => ({ ...info, name }));
    const other = { ...info, name: 'other.json', sha256: '0'.repeat(64) };
    expect(await matchSources(data, [...originals, other])).toEqual(originals);
    expect(read).toHaveBeenCalledTimes(1);
    expect(await matchSources(new Blob(['Form']), [info])).toEqual([]);
  });
});

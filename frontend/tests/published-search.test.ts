// @vitest-environment node
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import {
  compareHub,
  findHubRows,
  findRows,
  indexLibrary,
  quickSearch,
  type Library,
} from '../src/studio/libraryIndex';
import hub from '../src/studio/idta-hub.json';
import type { Code } from '../src/studio/types';
import { index as guides, registry } from './publishedFixtures';

const library: Library = JSON.parse(
  readFileSync('../backend/app/services/studio/resources/idta-catalogue.json', 'utf8')
);
const index = indexLibrary(library, registry);
const search = (query: string, history = false) =>
  findRows(index, query, history ? 'all' : 'published', 'any', history);
const choices = (query: string) =>
  (Object.keys(guides) as Code[]).filter(quickSearch(registry, query));

describe('Supplier Studio release search', () => {
  it('finds every repository release by its number and version, including previous patches', () => {
    const all = index.flat();
    expect(all).toHaveLength(235);
    for (const { entry, release } of all) {
      const key = entry.number + '@' + release.version;
      const matches = search(key, true);
      expect(
        matches.map((r) => r.release.path),
        key
      ).toContain(release.path);
      for (const row of matches) {
        expect(row.entry.number, key).toBe(entry.number);
        expect(
          row.release.version === release.version ||
            row.release.version.startsWith(release.version + '.'),
          key
        ).toBe(true);
      }
    }
  });

  it('accepts all shipped guide keys and keeps the companion distinct from the MTP', () => {
    expect(Object.keys(guides)).toHaveLength(72);
    for (const [key, guide] of Object.entries(guides)) {
      expect(quickSearch(registry, key)(guide.key), key).toBe(true);
      expect(
        search(key).map((r) => r.release.path),
        key
      ).toEqual([guide.source.slice(0, guide.source.lastIndexOf('/'))]);
    }
    expect(choices('02001@1.0.3').sort()).toEqual(['02001@1.0.3', '02001@1.0.3~pea']);
    expect(choices('02001@1.0.3~pea')).toEqual(['02001@1.0.3~pea']);
    expect(search('02001@1.0.2~pea', true)).toEqual([]);
    expect(choices('02017@1.2.2~pea')).toEqual([]);
    expect(choices('02001@1.0~pea 02001@1.0.3~pea')).toEqual([]);
    expect(search('02017@1.2.2~pea')).toEqual([]);
  });

  it('distinguishes a release line from a patch and a substring of another version', () => {
    for (const query of [
      '02017@1.2',
      'IDTA02017 v1.2',
      '02017@v1.2.2',
      'IDTA 02017 · v1.2.2',
      'IDTA 02017 · Version 1.2.2',
    ]) {
      expect(choices(query), query).toEqual(['02017@1.2.2']);
      expect(
        search(query).map((r) => r.release.version),
        query
      ).toEqual(['1.2.2']);
    }
    expect(search('02017 v1.2', true).map((r) => r.release.version)).toEqual([
      '1.2.2',
      '1.2.1',
      '1.2',
    ]);
    expect(search('02004@2.0.3').map((r) => r.current)).toEqual([false]);
    expect(search('02004@2.0').map((r) => r.release.version)).toEqual(['2.0.4']);
    for (const query of [
      '02017 2.2',
      '02011 0.3',
      '02017@1.2.20',
      '02017 1.2 1.1',
      '02017 1.2.2 1.0.1',
      '02021@1.1',
      '02017@1.2.2 02011',
    ]) {
      expect(choices(query), query).toEqual([]);
      expect(search(query, true), query).toEqual([]);
    }
  });

  it('matches the Content Hub extension but excludes the earlier hierarchy with the same number', () => {
    expect(choices('02011-1')).toEqual(['02011@1.0.3']);
    expect(choices('IDTA02011-1@1.0.3')).toEqual(['02011@1.0.3']);
    expect(search('02011-1', true).map((r) => r.entry.name)).toEqual(
      Array(4).fill(
        'Hierarchical Structures enabling Bills of Material~Extension based on IEC 81346'
      )
    );
    expect(search('02011-1@1.1')).toEqual([]);
    expect(choices('02099')).toEqual(['02099-1@1.0.2']);
    for (const q of ['ZVEI@1.0', 'ZVEI v1.0', 'ZVEI · Version 1.0']) {
      expect(
        search(q, true).map((r) => r.entry.number),
        q
      ).toEqual(['ZVEI']);
      expect(search(q), q).toEqual([]);
    }
    expect(search('02035').length).toBeGreaterThan(1);
    expect(search('02035-6')).toHaveLength(1);
  });

  it('keeps Hub versions independent of the corresponding repository patches', () => {
    const web = compareHub(hub.rows, index);
    const find = (input: string) => findHubRows(web, input).map((r) => r.item);
    expect(web).toHaveLength(118);
    for (const { item } of web) {
      expect(find(item.title), item.title).toContain(item);
      const key = item.number + '@' + item.version;
      expect(find(key), key).toContain(item);
    }
    expect(find('02017@1.2').map((r) => r.version)).toEqual(['1.2']);
    expect(find('02017@1.2.2')).toEqual([]);
    expect(find('02011-1').map((r) => r.number)).toEqual(['02011-1']);
    expect(find('02099-1').map((r) => r.number)).toEqual(['02099']);
    expect(find('Sensor 4.0')).toHaveLength(2);
    expect(choices('Sensor 4.0')).toEqual(['02029-1@1.0.2']);
    expect(choices('Sensor v4.0')).toEqual([]);
    expect(choices('Sensor 4.0.1')).toEqual([]);
    expect(find('Sensor v4.0')).toEqual([]);
    expect(find('02021@1.1')).toHaveLength(1);
    expect(search('02021@1.1')).toEqual([]);
  });

  it('leaves punctuation in semantic IDs and filenames intact', () => {
    const row = search('02017')[0];
    const sample = [[{ ...row, text: 'urn:example:asset@1.2.2 notes@release.pdf' }]];
    expect(findRows(sample, 'asset@1.2.2', 'all', 'any', false)).toEqual([sample[0][0]]);
    expect(findRows(sample, 'notes@release.pdf', 'all', 'any', false)).toHaveLength(1);
    expect(findRows(sample, 'asset@1.2.20', 'all', 'any', false)).toHaveLength(0);
  });
});

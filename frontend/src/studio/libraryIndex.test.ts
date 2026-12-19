// @vitest-environment node
import { describe, expect, it, vi } from 'vitest';
import { matchSources } from './api';
import { pea } from './releaseSearch';
import { guideCodes } from './types';
import { quickStarts } from '../../tests/studioFixtures';
import { sharedCatalogue, sharedLibrary } from '../../tests/catalogueFixtures';
import {
  classicUrl,
  compareHub,
  csv,
  fieldSupport,
  findRows,
  indexLibrary,
  isLibrary,
  limited,
  quickSearch,
  releaseCsv,
  sourceUrl,
  type FieldSupport,
  type Library,
  type Release,
  type SupportLookup,
  type TemplateLine,
} from './libraryIndex';
import type { Catalogue, PublishedGuide, Template } from './types';
import { operators as operatorLabels } from './buyerRequest';
import clientRelease from './clientRelease.json';
import bundledSupport from './buyerFieldSupport.json';
// The release index and guide summaries the backend serves to this page.
import releasesText from '../../../backend/app/services/studio/resources/idta-catalogue.json?raw';
import guidesText from '../../../backend/app/services/studio/resources/guides/index.json?raw';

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
const guides: Catalogue = { ...quickStarts, '02004': pin };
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

const digest = 'd'.repeat(64);
const full: FieldSupport = {
  fields: 3,
  usable: 3,
  operators: [
    ['present', 3],
    ['equals', 2],
  ],
  excluded: [],
};
const pins = { version: 'v9', buyerFields: { '02004': digest, '02021@1.0.3': digest } };
const reported = () => ({
  version: 'v9',
  guides: {
    '02004': {
      release: '2.0.3',
      fieldsSha256: digest,
      fields: 3,
      usable: 2,
      operators: { present: 2, https: 1, equals: 2 },
      excluded: [{ field: 'Document.Part', reason: 'conflictingType' }],
    },
  } as Record<string, Record<string, unknown>>,
});

describe('What a buyer request can use in a guided release', () => {
  it('reads an entry that belongs to this client and orders its checks', () => {
    expect(fieldSupport('02004', '2.0.3', reported(), pins)).toEqual({
      fields: 3,
      usable: 2,
      operators: [
        ['present', 2],
        ['equals', 2],
        ['https', 1],
      ],
      excluded: [{ field: 'Document.Part', reason: 'conflictingType' }],
    });
    const empty = reported();
    Object.assign(empty.guides['02004'], { fields: 0, usable: 0, operators: {}, excluded: [] });
    expect(fieldSupport('02004', '2.0.3', empty, pins)?.fields).toBe(0);
  });
  it.each<[string, (report: ReturnType<typeof reported>) => unknown, string?]>([
    ['another client release', (r) => ({ ...r, version: 'v8' })],
    ['a guide the report does not list', (r) => ({ ...r, guides: {} })],
    // The report lists the guide, so only the pins of this client can refuse it.
    [
      'a guide this client does not pin',
      (r) => ((r.guides['02006'] = { ...r.guides['02004'] }), r),
      '02006',
    ],
    ['another field catalogue', (r) => ((r.guides['02004'].fieldsSha256 = 'e'.repeat(64)), r)],
    ['a missing digest', (r) => (delete r.guides['02004'].fieldsSha256, r)],
    ['another guide release', (r) => ((r.guides['02004'].release = '2.0.4'), r)],
    ['totals that do not add up', (r) => ((r.guides['02004'].fields = 4), r)],
    ['a negative total', (r) => ((r.guides['02004'].fields = -1), r)],
    ['a fractional total', (r) => ((r.guides['02004'].usable = 1.5), r)],
    [
      'fractional totals that add up',
      (r) => (
        Object.assign(r.guides['02004'], { fields: 2.5, usable: 1.5, operators: { present: 1.5 } }),
        r
      ),
    ],
    [
      'a fractional count for an optional check',
      (r) => ((r.guides['02004'].operators = { present: 2, equals: 1.5 }), r),
    ],
    ['a total written as text', (r) => ((r.guides['02004'].fields = '3'), r)],
    ['an unknown check', (r) => ((r.guides['02004'].operators = { present: 2, matches: 1 }), r)],
    [
      'a check counted more often than usable positions',
      (r) => ((r.guides['02004'].operators = { present: 2, equals: 3 }), r),
    ],
    [
      'fewer presence checks than usable positions',
      (r) => ((r.guides['02004'].operators = { present: 1 }), r),
    ],
    [
      'a missing presence check even when another check covers every position',
      (r) => ((r.guides['02004'].operators = { equals: 2 }), r),
    ],
    [
      'a check counted zero times',
      (r) => ((r.guides['02004'].operators = { present: 2, https: 0 }), r),
    ],
    ['usable positions without any check', (r) => ((r.guides['02004'].operators = {}), r)],
    ['checks listed as an array', (r) => ((r.guides['02004'].operators = ['present']), r)],
    [
      'checks without a usable position',
      (r) => (
        Object.assign(r.guides['02004'], {
          fields: 1,
          usable: 0,
          operators: { present: 1 },
        }),
        r
      ),
    ],
    [
      'an exclusion without a reason',
      (r) => ((r.guides['02004'].excluded = [{ field: 'Document.Part' }]), r),
    ],
    [
      'an exclusion with an empty reason',
      (r) => ((r.guides['02004'].excluded = [{ field: 'Document.Part', reason: '' }]), r),
    ],
    [
      'an exclusion without a path',
      (r) => ((r.guides['02004'].excluded = [{ field: '', reason: 'conflictingType' }]), r),
    ],
    [
      'an exclusion whose path is a number',
      (r) => ((r.guides['02004'].excluded = [{ field: 7, reason: 'conflictingType' }]), r),
    ],
    [
      'the same path excluded twice',
      (r) => (
        Object.assign(r.guides['02004'], {
          fields: 4,
          excluded: [
            { field: 'Document.Part', reason: 'conflictingType' },
            { field: 'Document.Part', reason: 'conflictingType' },
          ],
        }),
        r
      ),
    ],
    ['exclusions that are not a list', (r) => ((r.guides['02004'].excluded = {}), r)],
    ['an entry that is not an object', (r) => ({ ...r, guides: { '02004': 'all' } })],
    ['guides that are a list', (r) => ({ ...r, guides: [] })],
    ['no report', () => null],
    ['a report that is text', () => 'v9'],
    ['a name every object inherits', (r) => r, 'constructor'],
    ['the prototype name', (r) => r, '__proto__'],
  ])('shows nothing for %s', (_, change, code = '02004') => {
    expect(fieldSupport(code, '2.0.3', change(reported()), pins)).toBeNull();
  });
  it('does not read a pin this client merely inherits', () => {
    const inherited = { version: 'v9', buyerFields: Object.create({ '02004': digest }) };
    expect(fieldSupport('02004', '2.0.3', reported(), inherited)).toBeNull();
  });
  it('accepts an edit that keeps the digest and the totals: a known limit, consistency is not integrity', () => {
    // The browser can only check that the report agrees with itself and with the pins
    // of this client. A different reason, or a count moved within its bounds, passes.
    // `build_studio_guides --check` and the backend tests that compare the report byte
    // for byte with the compiled fields are what catch such an edit.
    const code = '02021@1.0.3';
    const compiled = fieldSupport(code, '1.0.3')!;
    const edited = structuredClone(bundledSupport);
    edited.guides[code].operators.equals -= 1;
    edited.guides[code].excluded[0].reason = 'typeMismatch';
    expect(fieldSupport(code, '1.0.3', edited)).toEqual({
      ...compiled,
      operators: compiled.operators.map(([name, n]) => [name, name === 'equals' ? n - 1 : n]),
      excluded: [{ field: 'TransformationMechanism.RackDrive.MovingPart', reason: 'typeMismatch' }],
    });
  });
  it('knows exactly the checks of this client release, in the order the report lists them', () => {
    // Add a new check where the page orders checks, or every guide that uses it loses its figures.
    const names = Object.keys(clientRelease.buyer.operators);
    const every = reported();
    Object.assign(every.guides['02004'], {
      fields: 1,
      usable: 1,
      operators: Object.fromEntries(names.map((name) => [name, 1])),
      excluded: [],
    });
    const shown = fieldSupport('02004', '2.0.3', every, pins)?.operators.map(([name]) => name);
    // The same checks as the labels of the page, in their order, and no other.
    expect(shown).toEqual(Object.keys(operatorLabels));
    (every.guides['02004'].operators as Record<string, number>).matches = 1;
    expect(fieldSupport('02004', '2.0.3', every, pins)).toBeNull();
    // The compiler writes the checks of each guide in the order of its contract.
    const guides: Record<string, { release: string; operators: object }> = bundledSupport.guides;
    for (const [code, { release, operators }] of Object.entries(guides))
      expect(
        fieldSupport(code, release)?.operators.map(([name]) => name),
        code
      ).toEqual(Object.keys(operators));
  });

  it('describes every guide of the bundled client release, with one unavailable position', () => {
    const codes = Object.keys(clientRelease.buyerFields);
    expect(Object.keys(bundledSupport.guides)).toEqual(codes);
    const guides: Record<string, { release: string }> = bundledSupport.guides;
    const all = codes.map((code) => [code, fieldSupport(code, guides[code].release)] as const);
    expect(all.filter(([, support]) => !support)).toEqual([]);
    const totals = all.reduce(
      (sum, [, support]) => ({
        fields: sum.fields + support!.fields,
        usable: sum.usable + support!.usable,
      }),
      { fields: 0, usable: 0 }
    );
    expect([codes.length, totals.fields, totals.usable]).toEqual([77, 8095, 8094]);
    expect(
      all.flatMap(([code, support]) => support!.excluded.map((x) => [code, x.field, x.reason]))
    ).toEqual([['02021@1.0.3', 'TransformationMechanism.RackDrive.MovingPart', 'conflictingType']]);
    // A usable position can always be asked to have a value.
    for (const [, support] of all)
      expect(support!.operators[0]).toEqual(['present', support!.usable]);
  });
  it.each([
    ['02001@1.0.3', '1.0.3', 4, 4],
    ['02001@1.0.3~pea', '1.0.3', 9, 9],
    ['02004', '2.0.3', 38, 38],
    ['02004@2.0.4', '2.0.4', 38, 38],
    ['02034', '1.0.1', 9, 9],
    ['02066', '1.0.1', 76, 76],
    ['02021@1.0.3', '1.0.3', 216, 215],
  ])('reports %s at release %s', (code, version, fields, usable) => {
    expect(fieldSupport(code, version)).toMatchObject({ fields, usable });
    // The same guide under another release is a different catalogue.
    expect(fieldSupport(code, version + '.1')).toBeNull();
  });
  it('gives a release no figures when only another patch of it is guided', () => {
    expect(fieldSupport('02004', '2.0.4')).toBeNull();
    expect(fieldSupport('02004@2.0.4', '2.0.3')).toBeNull();
    expect(fieldSupport('02004@9.9.9', '9.9.9')).toBeNull();
  });

  const lookup =
    (answers: Record<string, FieldSupport | null>): SupportLookup =>
    (code, version) =>
      answers[code + ' ' + version] ?? null;
  const partial: FieldSupport = {
    ...full,
    usable: 2,
    operators: [
      ['present', 2],
      ['equals', 2],
    ],
    excluded: [{ field: '=Part.A', reason: 'conflictingType' }],
  };

  it('attaches figures to the guided release only and passes the exact release on', () => {
    const asked: string[] = [];
    const rows = indexLibrary(library, guides, (code, version) => {
      asked.push(code + ' ' + version);
      return full;
    });
    expect(asked).toEqual(['02004 2.0.3']);
    expect(rows[0].map((row) => row.requestFields)).toEqual([
      [],
      [{ code: '02004', support: full }],
    ]);
    expect(limited(rows[0][0])).toBe(false);
    expect(limited(rows[0][1])).toBe(false);
  });
  it('filters for limits, including figures that cannot be shown, without asking for history', () => {
    const complete = indexLibrary(library, guides, lookup({ '02004 2.0.3': full }));
    expect(findRows(complete, '', 'all', 'limits', true)).toEqual([]);
    // A guided 02034 line without limits and a deprecated line of the same release as the
    // limited guide. The query and the status filter each keep one of them, and the
    // limits filter must then leave it out.
    const material: TemplateLine = {
      ...entry,
      number: '02034',
      name: 'Material',
      title: 'Material',
      releases: [release('1.0.1')],
    };
    const withdrawn: TemplateLine = {
      ...entry,
      status: 'deprecated',
      releases: [release('2.0.3')],
    };
    const some = indexLibrary(
      { ...library, entries: [entry, material, withdrawn] },
      { ...guides, '02034': { ...pin, number: '02034', version: '1.0.1' } },
      lookup({ '02004 2.0.3': partial, '02034 1.0.1': full })
    );
    expect(findRows(some, '02034', 'all', 'guided', true)).toEqual([some[1][0]]);
    expect(findRows(some, '', 'deprecated', 'any', true)).toEqual([some[2][0]]);
    expect(findRows(some, '02034', 'all', 'limits', true)).toEqual([]);
    expect(findRows(some, '', 'deprecated', 'limits', true)).toEqual([]);
    expect(findRows(some, '', 'all', 'limits', false)).toEqual([some[0][1]]);
    const unknown = indexLibrary(library, guides, lookup({}));
    expect(findRows(unknown, '', 'all', 'limits', false)).toEqual([unknown[0][1]]);
    // Without a lookup the index reads the report bundled with this client.
    expect(findRows(index, '', 'all', 'limits', true)).toEqual([]);
    expect(index[0][1].requestFields).toEqual([
      { code: '02004', support: fieldSupport('02004', '2.0.3') },
    ]);
    expect(index[0][1].requestFields[0].support?.fields).toBe(38);
  });
  it('keeps the figures of two templates that share one published file apart', () => {
    const other: FieldSupport = {
      fields: 5,
      usable: 5,
      operators: [
        ['present', 5],
        ['equals', 2],
      ],
      excluded: [],
    };
    const row = sharedRow(lookup({ '02001@1.0.3 1.0.3': partial, [pea.key + ' 1.0.3']: other }));
    expect(row.requestFields).toEqual([
      { code: '02001@1.0.3', support: partial },
      { code: pea.key, support: other },
    ]);
    expect(limited(row)).toBe(true);
    const [header, line] = releaseCsv([row], library.commit).trim().split('\r\n');
    expect(header.split(',').slice(13)).toEqual([
      '"Buyer request guide"',
      '"Buyer fields"',
      '"Usable buyer fields"',
      '"Buyer checks"',
      '"Unavailable buyer fields"',
    ]);
    expect(line).toContain(
      '"02001@1.0.3 | 02001@1.0.3~pea","3 | 5","2 | 5",' +
        '"present 2, equals 2 | present 5, equals 2","\'=Part.A (conflictingType) | None"'
    );
    const lost = sharedRow(lookup({ '02001@1.0.3 1.0.3': other }));
    const second = sharedRow(lookup({ '02001@1.0.3 1.0.3': other, [pea.key + ' 1.0.3']: partial }));
    for (const affected of [lost, second]) {
      expect(findRows([[affected]], '', 'published', 'limits', false)).toEqual([affected]);
    }
    expect(releaseCsv([lost], library.commit)).toContain(
      '"02001@1.0.3 | 02001@1.0.3~pea","5 | Not available","5 | Not available",' +
        '"present 5, equals 2 | Not available","None | Not available"'
    );
  });
  it('leaves the request columns empty for a release without a guide and keeps the earlier columns', () => {
    const [row] = findRows(index, '', 'published', 'classic', false);
    const [header, line] = releaseCsv([row], library.commit).trim().split('\r\n');
    expect(header.split(',')).toHaveLength(18);
    expect(header.startsWith('"Identifier","Template","Status","Release","Guided",')).toBe(true);
    expect(line.endsWith(',"","","","",""')).toBe(true);
    const limitedRow = indexLibrary(library, guides, lookup({ '02004 2.0.3': partial }))[0][1];
    // A path is text from a template. A spreadsheet must not run it.
    expect(
      releaseCsv([{ ...limitedRow, requestFields: [{ code: '02004', support: partial }] }], 'c')
    ).toContain('"\'=Part.A (conflictingType)"');
  });

  it('joins the unavailable paths of a guide with commas and writes None when nothing can be checked', () => {
    const closed: FieldSupport = {
      fields: 2,
      usable: 0,
      operators: [],
      excluded: [
        { field: 'Example.Part', reason: 'conflictingType' },
        { field: 'Example.Other', reason: 'typeMismatch' },
      ],
    };
    const row = indexLibrary(library, guides, lookup({ '02004 2.0.3': closed }))[0][1];
    const [header, line] = readCsv(releaseCsv([row], library.commit));
    expect(header.slice(13)).toEqual([
      'Buyer request guide',
      'Buyer fields',
      'Usable buyer fields',
      'Buyer checks',
      'Unavailable buyer fields',
    ]);
    expect(line.slice(13)).toEqual([
      '02004',
      '2',
      '0',
      'None',
      'Example.Part (conflictingType), Example.Other (typeMismatch)',
    ]);
  });
  it('writes Not available for a guided release whose bundled entry is for another release', () => {
    // No lookup is given, so the index reads the bundled report. Its 02004 entry is v2.0.3.
    const [[row]] = indexLibrary(library, { ...guides, '02004': { ...pin, version: '2.0.4' } });
    expect([row.release.version, row.requestFields]).toEqual([
      '2.0.4',
      [{ code: '02004', support: null }],
    ]);
    expect(readCsv(releaseCsv([row], library.commit))[1].slice(13)).toEqual([
      '02004',
      'Not available',
      'Not available',
      'Not available',
      'Not available',
    ]);
  });
  it('keeps hostile paths of a shared row inside their cells and stops spreadsheet formulas', () => {
    const tail = 'SUM(A1)"Part",\r\nB';
    const starts = ['+', '-', '@', '\t=', '\r=', '\0='];
    const rows = starts.map((start) =>
      sharedRow(
        lookup({
          '02001@1.0.3 1.0.3': {
            fields: 3,
            usable: 1,
            operators: [['present', 1]],
            excluded: [
              { field: start + tail, reason: 'conflictingType' },
              { field: 'Example.Part', reason: 'conflictingType' },
            ],
          },
          [pea.key + ' 1.0.3']: {
            fields: 2,
            usable: 1,
            operators: [['present', 1]],
            excluded: [{ field: '=Example"Other,\nC', reason: 'typeMismatch' }],
          },
        })
      )
    );
    const records = readCsv(releaseCsv(rows, library.commit));
    // One header and one record per row, each with every column of the header.
    expect(records.map((record) => record.length)).toEqual(Array(starts.length + 1).fill(18));
    expect(records.slice(1).map((record) => record.slice(13))).toEqual(
      starts.map((start) => [
        '02001@1.0.3 | 02001@1.0.3~pea',
        '3 | 2',
        '1 | 1',
        'present 1 | present 1',
        "'" +
          start +
          tail +
          ' (conflictingType), Example.Part (conflictingType) | =Example"Other,\nC (typeMismatch)',
      ])
    );
  });
  it('shows no figures for any guided release once the report belongs to another client release', () => {
    const releases: Library = JSON.parse(releasesText);
    const published: Record<string, PublishedGuide> = JSON.parse(guidesText);
    // The five quick starts, known by the release and source digest this client pins.
    const all: Catalogue = { ...quickStarts, ...published };
    for (const number of guideCodes) {
      const { version, sha256 } = clientRelease.quickStarts[number];
      const match = releases.entries
        .flatMap((line) => (line.number === number ? line.releases : []))
        .find((r) => r.version === version && r.files.some((f) => f.sha256 === sha256));
      const semanticId = match?.checks.semanticId;
      if (!semanticId) throw new Error('Missing quick-start identity for ' + number);
      all[number] = { number, title: number, version, sha256, semanticId, environment: {} };
    }
    const next = { ...bundledSupport, version: 'v' + (Number(clientRelease.version.slice(1)) + 1) };
    const [now, later] = [bundledSupport, next].map((report) =>
      indexLibrary(releases, all, (code, version) => fieldSupport(code, version, report))
        .flat()
        .filter((row) => row.requestFields.length)
    );
    // The same guided rows hold all 77 guides of this client either way.
    expect(now.flatMap((row) => row.requestFields.map(({ code }) => code)).sort()).toEqual(
      Object.keys(clientRelease.buyerFields).sort()
    );
    expect(later.map((row) => row.release.path)).toEqual(now.map((row) => row.release.path));
    expect(now.filter(limited).map((row) => row.guided)).toEqual(['02021@1.0.3']);
    expect(later.filter((row) => !limited(row))).toEqual([]);
    const records = readCsv(releaseCsv(later, releases.commit)).slice(1);
    expect(records.map((cells) => cells.slice(14))).toEqual(
      later.map(({ requestFields }) =>
        Array(4).fill(requestFields.map(() => 'Not available').join(' | '))
      )
    );
  });
});

// A strict RFC 4180 reader: records end with CRLF, and quotes only enclose a whole field.
function readCsv(text: string) {
  const records: string[][] = [];
  let record: string[] = [];
  let i = text.startsWith('\ufeff') ? 1 : 0;
  while (i < text.length) {
    let value = '';
    if (text[i] === '"') {
      for (i++; ; i++) {
        if (i >= text.length) throw new Error('A quoted field does not end');
        if (text[i] === '"' && text[i + 1] === '"') value += text[i++];
        else if (text[i] === '"') break;
        else value += text[i];
      }
      i++;
    } else while (i < text.length && !',"\r\n'.includes(text[i])) value += text[i++];
    record.push(value);
    if (text[i] === ',') i++;
    else if (text.startsWith('\r\n', i)) {
      records.push(record);
      record = [];
      i += 2;
    } else throw new Error('Unexpected character at ' + i);
  }
  if (record.length) throw new Error('The last record does not end with CRLF');
  return records;
}

function sharedRow(support: SupportLookup) {
  return indexLibrary(sharedLibrary, sharedCatalogue, support)[0][0];
}

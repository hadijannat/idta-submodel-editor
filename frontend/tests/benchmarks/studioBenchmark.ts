// SPDX-License-Identifier: MPL-2.0
// Repeatable timing of the work Supplier Studio does in the browser, with a
// check of every result. The functions are called directly: no page, no
// service and no storage. See docs/reference/benchmarks-interoperability.md.
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { readFileSync, realpathSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { gunzipSync } from 'node:zlib';

import clientRelease from '../../src/studio/clientRelease.json';
import { templateTitles } from '../../src/studio/language';
import {
  findRows,
  indexLibrary,
  quickSearch,
  type Library,
  type LibraryRow,
} from '../../src/studio/libraryIndex';
import {
  assureField,
  attachTemplate,
  createDraft,
  comparable,
  diff,
  duplicate,
  identities,
  idsOf,
  lookup,
  shellOf,
  snapshot,
  subRef,
} from '../../src/studio/model';
import { indexIdentities, quickIssues } from '../../src/studio/productChecks';
import { filterProducts, indexProducts } from '../../src/studio/productIndex';
import { pea } from '../../src/studio/releaseSearch';
import type {
  Catalogue,
  Code,
  Draft,
  Environment,
  QuickCode,
  Template,
} from '../../src/studio/types';
import { index as published } from '../publishedFixtures';

export const FORMAT = 1;
export const TIER = 'unit';

export interface Profile {
  warmups: number;
  repetitions: number;
  products: number[];
}
export const PROFILES: Record<string, Profile> = {
  // Small enough for the ordinary test run: it checks results, not speed.
  check: { warmups: 0, repetitions: 1, products: [12] },
  standard: { warmups: 3, repetitions: 25, products: [100, 1000] },
};

export class CheckFailed extends Error {
  name = 'CheckFailed';
}
export function expectThat(condition: unknown, message: string): asserts condition {
  if (!condition) throw new CheckFailed(message);
}

// A small generator with a seed, so that two runs build the same products.
function random(seed: number) {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let t = state;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const resources = '../backend/app/services/studio/resources/';
const digest = (data: Buffer) => createHash('sha256').update(data).digest('hex');

/** Full local quick starts. Node-only CI needs no XML, ZIP or Python dependency.
 * The 02006 snapshot is checked against quick_start('02006') by the service tests.
 * It adapts the IDTA 4.0 package to JSON. See resources/NOTICE.md for IDTA attribution.
 */
export function catalogue(read: (file: string) => Buffer = readFileSync): Catalogue {
  const nameplate = JSON.parse(
    gunzipSync(read('tests/benchmarks/02006-4.0.json.gz')).toString()
  ) as Template;
  const source = read(resources + '02006-4.0.aasx');
  expectThat(
    nameplate.number === '02006' &&
      nameplate.version === clientRelease.quickStarts['02006'].version &&
      nameplate.sha256 === clientRelease.quickStarts['02006'].sha256 &&
      digest(source) === nameplate.sha256,
    'the nameplate release differs'
  );
  function shipped(number: QuickCode): Template {
    const { version, sha256 } = clientRelease.quickStarts[number];
    const raw = gunzipSync(read(resources + number + '-' + version + '.json.gz'));
    expectThat(digest(raw) === sha256, 'a pinned quick start differs');
    const environment = JSON.parse(raw.toString()) as Environment;
    return {
      number,
      title: templateTitles[number][0],
      version,
      sha256,
      semanticId: environment.submodels![0].semanticId!.keys[0].value,
      environment,
    };
  }
  return {
    '02006': nameplate,
    '02003': shipped('02003'),
    '02004': shipped('02004'),
    '02034': shipped('02034'),
    '02066': shipped('02066'),
    ...published,
  };
}

export function library(): Library {
  return JSON.parse(readFileSync(resources + 'idta-catalogue.json', 'utf8')) as Library;
}

// As the editor does: add the field from the template if the product lacks it, then fill it.
function setText(draft: Draft, all: Catalogue, key: string, text: string) {
  const field = assureField(draft, all, key);
  field.value = field.modelType === 'MultiLanguageProperty' ? [{ language: 'en', text }] : text;
}

export const serial = (seed: number, index: number) =>
  'SN-' + seed + '-' + String(index).padStart(5, '0');

/**
 * Fictional products. Every fifth lacks its manufacturer name, and the last
 * shares its submodel identifier with the first, as a copied file would.
 */
export function products(all: Catalogue, seed: number, count: number): Draft[] {
  const next = random(seed);
  const drafts: Draft[] = [];
  for (let index = 0; index < count; index += 1) {
    const draft = createDraft(all['02006'], 'Fictional pump ' + index, 'Instance');
    const code = Math.floor(next() * 1e8)
      .toString()
      .padStart(8, '0');
    if (index % 5 !== 4) setText(draft, all, 'ManufacturerName', 'Example Pumps ' + (index % 7));
    setText(draft, all, 'CityName', 'Jena');
    setText(draft, all, 'PostalCode', '07743');
    setText(draft, all, 'CountryCode', 'DE');
    setText(draft, all, 'TypeNameOfProduct', 'Pump type ' + code);
    setText(draft, all, 'SerialNumber', serial(seed, index));
    setText(draft, all, 'ArticleNumber', 'A-' + code);
    draft.updated = 1_800_000_000_000 - index;
    drafts.push(draft);
  }
  if (count > 1) {
    const [first, last] = [drafts[0], drafts[count - 1]];
    const copied = first.environment.submodels![0].id;
    last.environment.submodels![0].id = copied;
    shellOf(last)!.submodels = [subRef(copied)];
  }
  return drafts;
}

export type Facts = Record<string, string | number | boolean>;
export interface Workload {
  name: string;
  sizes: Record<string, number>;
  run: () => unknown;
  check: (value: unknown) => Facts;
}

const queries = ['02006', 'nameplate', 'Typenschild', 'battery', '1.0.1', 'no-such-template-zz'];
const hitCounts = (hits: unknown[][]) =>
  Object.fromEntries(queries.map((query, i) => [query, hits[i].length]));

/** The runner holds heterogeneous answers. Keep run and check typed together at definition. */
export function workloads(seed: number, profile: Profile): Workload[] {
  const all = catalogue();
  const source = library();
  const list: Workload[] = [];
  function add<T>(
    name: string,
    sizes: Workload['sizes'],
    run: () => T,
    check: (value: T) => Facts
  ) {
    list.push({ name, sizes, run, check: (value) => check(value as T) });
  }
  const quick: QuickCode[] = ['02006', '02003', '02004', '02034', '02066'];
  const originalIds = quick.flatMap((code) => idsOf(all[code].environment));
  const templateDefinitions = comparable(
    quick.flatMap((code) => all[code].environment.conceptDescriptions ?? [])
  );
  const assemble = () => {
    const draft = createDraft(all['02006'], 'Fictional pump', 'Instance');
    for (const code of quick.slice(1)) attachTemplate(draft, all[code]);
    setText(draft, all, 'SerialNumber', serial(seed, 0));
    return draft;
  };

  function checkProduct(draft: Draft, forbidden: string[]) {
    const models = draft.environment.submodels!;
    expectThat(models.length === quick.length, 'a product lacks a submodel');
    const ids = identities(draft);
    expectThat(
      draft.environment.assetAdministrationShells?.length === 1 &&
        ids.length === quick.length + 2 &&
        new Set(ids).size === ids.length &&
        ids.every((id) => id && !forbidden.includes(id)),
      'a product kept or repeated an identifier'
    );
    const refs = shellOf(draft)!.submodels!;
    expectThat(
      refs.length === models.length &&
        refs.every(
          (ref, i) =>
            ref.type === 'ModelReference' &&
            ref.keys.length === 1 &&
            ref.keys[0].type === 'Submodel' &&
            ref.keys[0].value === models[i].id
        ),
      'the shell no longer points at its submodels'
    );
    expectThat(
      comparable(draft.environment.conceptDescriptions) === templateDefinitions,
      'a product lost or changed a definition'
    );
    return { submodels: models.length, definitions: draft.environment.conceptDescriptions!.length };
  }

  add('edit-create-product', { submodels: 5 }, assemble, (draft) => {
    const checked = checkProduct(draft, originalIds);
    expectThat(
      lookup(draft.environment.submodels![0], 'SerialNumber')?.value === serial(seed, 0),
      'the edited field lost its text'
    );
    return {
      ...checked,
      edited: 1,
      fields: Object.keys(snapshot(draft)).length - identities(draft).length,
    };
  });

  const whole = assemble();
  setText(whole, all, 'ManufacturerName', 'Example Pumps');
  setText(whole, all, 'PostalCode', '07743');
  const beforeCopy = comparable(whole);
  const beforeIds = [...originalIds, ...identities(whole)];
  add(
    'edit-duplicate-product',
    { submodels: 5 },
    () => duplicate(whole, 'Fictional pump 2', 'Instance'),
    (copy) => {
      const checked = checkProduct(copy, beforeIds);
      const plate = copy.environment.submodels![0];
      expectThat(
        lookup(plate, 'SerialNumber')!.value === undefined,
        'a copy kept its original serial number'
      );
      expectThat(
        comparable(lookup(plate, 'ManufacturerName')!.value) ===
          comparable([{ language: 'en', text: 'Example Pumps' }]),
        'a copy lost its manufacturer name'
      );
      expectThat(comparable(whole) === beforeCopy, 'copying changed the original');
      return checked;
    }
  );

  const edited = structuredClone(whole);
  setText(edited, all, 'PostalCode', '07745');
  add(
    'edit-compare-versions',
    { submodels: 5 },
    () => {
      const before = snapshot(whole);
      return { before, changes: diff(before, snapshot(edited)) };
    },
    ({ before, changes }) => {
      expectThat(changes.length === 1, 'one edit is not one change');
      const change = changes[0];
      expectThat(
        change.key.endsWith('PostalCode.value') && change.from === '07743' && change.to === '07745',
        'the change is not the edited field'
      );
      expectThat(diff(before, snapshot(whole)).length === 0, 'an unchanged product differs');
      return { fields: Object.keys(before).length, changes: changes.length };
    }
  );

  const paths = source.entries
    .flatMap((entry) => entry.releases.map((release) => release.path))
    .sort();
  const releases = paths.length;
  const codes = Object.keys(all) as Code[];
  const byCode = [...codes].sort();
  function pinned(row: LibraryRow, code: Code | undefined) {
    if (!code) return true;
    const guide = all[code];
    return (
      guide?.number === row.entry.number &&
      guide.version === row.release.version &&
      row.release.files.some(
        (file) =>
          !file.sample &&
          file.sha256 === guide.sha256 &&
          (!('source' in guide) || guide.source === row.release.path + '/' + file.name)
      )
    );
  }
  function checkGuides(rows: LibraryRow[]) {
    const guides = rows.flatMap((row) => [row.guided, row.secondary].filter(Boolean)).sort();
    expectThat(
      comparable(guides) === comparable(byCode) &&
        rows.every(
          (row) =>
            pinned(row, row.guided) &&
            pinned(row, row.secondary) &&
            row.secondary === (row.guided === pea.primary ? pea.key : undefined)
        ),
      'guided releases differ from their pins'
    );
    return guides.length;
  }
  add(
    'index-catalogue',
    { lines: source.entries.length, releases },
    () => indexLibrary(source, all).flat(),
    (rows) => {
      expectThat(
        comparable(rows.map((row) => row.release.path).sort()) === comparable(paths),
        'the index lost a release'
      );
      const guided = rows.filter((row) => row.guided);
      const guides = checkGuides(guided);
      const current = rows.filter((row) => row.current).length;
      expectThat(current === source.entries.length, 'the index lost a current release');
      return { rows: rows.length, guided: guided.length, guides, current };
    }
  );

  const indexed = indexLibrary(source, all);
  const guidedPaths = indexed
    .flat()
    .filter((row) => row.guided)
    .map((row) => row.release.path)
    .sort();
  add(
    'search-catalogue',
    { releases, queries: queries.length + 2 },
    () => ({
      hits: queries.map((query) => findRows(indexed, query, 'all', 'any', true)),
      everything: findRows(indexed, '', 'all', 'any', true),
      guided: findRows(indexed, '', 'all', 'guided', true),
    }),
    ({ hits, everything, guided }) => {
      expectThat(
        hits.slice(0, 3).every((matches) => matches.some((row) => row.guided === '02006')),
        'the nameplate is not found by number or name'
      );
      expectThat(hits[5].length === 0, 'a word that is nowhere found a release');
      expectThat(
        hits[3].some((row) => /battery/i.test(row.entry.title)),
        'battery search lost affected releases'
      );
      expectThat(
        hits[4].some((row) => row.release.version === '1.0.1'),
        'version search lost matching releases'
      );
      expectThat(
        comparable(everything.map((row) => row.release.path).sort()) === comparable(paths),
        'an empty search hides a release'
      );
      expectThat(
        guided.length > 0 &&
          guided.every((row) => row.guided) &&
          comparable(guided.map((row) => row.release.path).sort()) === comparable(guidedPaths),
        'the guided filter lost or added releases'
      );
      checkGuides(guided);
      return { ...hitCounts(hits), guided: guided.length };
    }
  );
  add(
    'search-guides',
    { guides: codes.length, queries: queries.length + 1 },
    () => ({
      hits: queries.map((query) => codes.filter(quickSearch(all, query))),
      everything: codes.filter(quickSearch(all, '')),
    }),
    ({ hits, everything }) => {
      expectThat(
        hits.slice(0, 3).every((matches) => matches.includes('02006')),
        'the guide search lost the nameplate'
      );
      expectThat(hits[5].length === 0, 'a word that is nowhere found a guide');
      expectThat(
        hits[3].some((code) => /battery/i.test(all[code].title)),
        'battery search lost affected guides'
      );
      expectThat(
        hits[4].some((code) => all[code].version === '1.0.1'),
        'version search lost matching guides'
      );
      expectThat(
        comparable([...everything].sort()) === comparable(byCode),
        'an empty search hides a guide'
      );
      return hitCounts(hits);
    }
  );

  for (const count of profile.products) {
    const drafts = products(all, seed, count);
    const missing = (i: number) => i % 5 === 4;
    const shared = (i: number) => i === 0 || i === count - 1;
    const needsInput = (i: number) => missing(i) || shared(i);
    const incomplete = drafts.filter((_, i) => needsInput(i)).map((d) => d.id);
    const complete = drafts.filter((_, i) => !needsInput(i)).map((d) => d.id);
    add(
      'validate-product-list-' + count,
      { products: count },
      () => {
        const owners = indexIdentities(drafts);
        return drafts.map((draft) => quickIssues(draft, owners, all));
      },
      (issues) => {
        expectThat(issues.length === count, 'validation lost a product');
        let missingName = 0;
        let sharedIdentifier = 0;
        let withIssue = 0;
        issues.forEach((items, i) => {
          const names = items.filter((issue) => issue.key === 'ManufacturerName').length;
          const duplicates = items.filter((issue) => issue.group === 'identity').length;
          expectThat(names === Number(missing(i)), 'incorrect missing manufacturer name');
          expectThat(duplicates === Number(shared(i)), 'incorrect shared identifier');
          expectThat(items.length === names + duplicates, 'unexpected product issue');
          missingName += names;
          sharedIdentifier += duplicates;
          if (items.length) withIssue++;
        });
        return { products: count, withIssue, missingName, sharedIdentifier };
      }
    );

    add(
      'index-product-list-' + count,
      { products: count },
      () => indexProducts(drafts, all),
      (rows) => {
        expectThat(
          rows.length === count && rows.every((row, i) => row.d.id === drafts[i].id),
          'the product index changed the order or lost a product'
        );
        expectThat(
          rows.every((row, i) => row.status === (needsInput(i) ? 'input' : 'ready')),
          'wrong product status'
        );
        const ready = rows.filter((row) => row.status === 'ready').length;
        return { products: count, ready, input: count - ready };
      }
    );

    const rows = indexProducts(drafts, all);
    const wanted = Math.floor(count / 2);
    add(
      'search-product-list-' + count,
      { products: count },
      () => ({
        one: filterProducts(rows, serial(seed, wanted), 'all'),
        none: filterProducts(rows, 'no-such-product-zz', 'all'),
        everything: filterProducts(rows, '', 'all'),
        input: filterProducts(rows, '', 'input'),
        ready: filterProducts(rows, 'example pumps', 'ready'),
        allReady: filterProducts(rows, '', 'ready'),
      }),
      ({ one, none, everything, input, ready, allReady }) => {
        expectThat(
          one.length === 1 && one[0].d.id === drafts[wanted].id,
          'serial number finds the wrong product'
        );
        expectThat(none.length === 0, 'a word that is nowhere found a product');
        expectThat(
          everything.length === count && everything.every((row, i) => row.d.id === drafts[i].id),
          'an empty search hides a product'
        );
        const ids = (items: typeof rows) => items.map((row) => row.d.id);
        expectThat(comparable(ids(input)) === comparable(incomplete), 'the input filter changed');
        expectThat(
          comparable(ids(ready)) === comparable(complete) &&
            comparable(ids(allReady)) === comparable(complete),
          'the ready filter changed'
        );
        return { products: count, input: input.length, ready: ready.length };
      }
    );
  }
  return list;
}

function percentile(samples: number[], share: number) {
  const ordered = [...samples].sort((a, b) => a - b);
  return ordered[Math.max(0, Math.ceil(share * ordered.length) - 1)];
}
const round = (value: number) => Math.round(value * 1000) / 1000;

export function summarise(samples: number[]) {
  const ordered = [...samples].sort((a, b) => a - b);
  const middle = ordered.length >> 1;
  const median = ordered.length % 2 ? ordered[middle] : (ordered[middle - 1] + ordered[middle]) / 2;
  const mean = samples.reduce((sum, value) => sum + value, 0) / samples.length;
  const variance =
    samples.length > 1
      ? samples.reduce((sum, value) => sum + (value - mean) ** 2, 0) / (samples.length - 1)
      : 0;
  return {
    median_ms: round(median),
    p95_ms: round(percentile(samples, 0.95)),
    min_ms: round(ordered[0]),
    max_ms: round(ordered[ordered.length - 1]),
    mean_ms: round(mean),
    stdev_ms: round(Math.sqrt(variance)),
  };
}

export interface Measurement {
  samples_ms: number[];
  errors: string[];
  failure_count: number;
  checked: boolean;
  stable?: boolean;
  result?: Facts;
  results: Facts[];
  sizes: Workload['sizes'];
  median_ms?: number;
  p95_ms?: number;
}

function reason(error: unknown) {
  // CheckFailed messages are fixed by the harness. Library errors can carry file names.
  return error instanceof CheckFailed && /^[a-z A-Z0-9,-]+$/.test(error.message)
    ? 'CheckFailed: ' + error.message
    : 'Could not complete the local operation';
}

/** The clock brackets only the operation. Retain checked samples before the first failure. */
export function measure(
  workload: Workload,
  warmups: number,
  repetitions: number,
  now = () => performance.now()
): Measurement {
  const record: Measurement = {
    samples_ms: [],
    errors: [],
    failure_count: 0,
    checked: false,
    sizes: workload.sizes,
    results: [],
  };
  const facts = record.results;
  try {
    for (let turn = 0; turn < warmups; turn++) workload.check(workload.run());
    for (let turn = 0; turn < repetitions; turn++) {
      const start = now();
      const value = workload.run();
      const elapsed = now() - start;
      facts.push(workload.check(value));
      record.samples_ms.push(elapsed);
    }
  } catch (error) {
    record.errors.push(reason(error));
  }
  record.failure_count = record.errors.length;
  record.checked = !record.errors.length && facts.length === repetitions;
  if (record.checked) Object.assign(record, summarise(record.samples_ms));
  if (facts.length) {
    record.result = facts[0];
    record.stable = facts.every((fact) => JSON.stringify(fact) === JSON.stringify(facts[0]));
  }
  return record;
}

function git(...args: string[]) {
  try {
    return execFileSync('git', args, {
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'ignore'],
    }).trim();
  } catch {
    return null;
  }
}

export function environmentFacts(command = git) {
  const top = command('rev-parse', '--show-toplevel');
  const checkout = top !== null && realpathSync(top) === realpathSync(path.resolve('..'));
  const status = checkout ? command('status', '--porcelain', '--untracked-files=no') : null;
  const processors = os.cpus();
  return {
    commit: checkout ? command('rev-parse', 'HEAD') : null,
    uncommitted_changes: status === null ? null : status !== '',
    node: process.versions.node,
    v8: process.versions.v8,
    system: os.type(),
    release: os.release(),
    machine: os.arch(),
    cpu: processors[0]?.model ?? null,
    logical_cpus: processors.length,
    memory_total: os.totalmem(),
  };
}

function checkSeed(seed: number) {
  expectThat(
    Number.isSafeInteger(seed) && seed >= 0 && seed < 2 ** 32,
    'seed must fit an unsigned 32-bit integer'
  );
  return seed;
}

export function parseSeed(value: string | undefined) {
  if (value === undefined) return 20261218;
  expectThat(/^[0-9]+$/.test(value), 'seed must be decimal digits');
  return checkSeed(Number(value));
}

export interface Report {
  studioBenchmark: number;
  tier: string;
  profile: string;
  seed: number;
  warmups: number;
  repetitions: number;
  started: string;
  environment: ReturnType<typeof environmentFacts>;
  workloads: Record<string, Measurement>;
  errors: string[];
  failure_count: number;
}

/** Same report shape as the service. Compare with studio_benchmark.py compare. */
export function run(
  profileName: string,
  seed: number,
  only?: string[],
  prepare: (seed: number, profile: Profile) => Workload[] = workloads
): Report {
  expectThat(Object.hasOwn(PROFILES, profileName), 'no such profile');
  const profile = PROFILES[profileName];
  const report: Report = {
    studioBenchmark: FORMAT,
    tier: TIER,
    profile: profileName,
    seed: checkSeed(seed),
    warmups: profile.warmups,
    repetitions: profile.repetitions,
    started: new Date().toISOString().slice(0, 19) + 'Z',
    environment: environmentFacts(),
    workloads: {},
    errors: [],
    failure_count: 0,
  };
  try {
    for (const workload of prepare(seed, profile)) {
      if (only && !only.includes(workload.name)) continue;
      const record = measure(workload, profile.warmups, profile.repetitions);
      report.workloads[workload.name] = record;
      report.errors.push(...record.errors.map((message) => workload.name + ': ' + message));
    }
    if (
      !Object.keys(report.workloads).length ||
      only?.some((name) => !Object.hasOwn(report.workloads, name))
    )
      report.errors.push('Unknown or empty workload selection');
  } catch (error) {
    report.errors.push(reason(error));
  }
  report.failure_count = report.errors.length;
  return report;
}

/** Serialize the same report the opt-in command writes to disk or stdout. */
export function measureFromEnvironment(env: NodeJS.ProcessEnv): string {
  const report = run(env.STUDIO_BENCH ?? 'check', parseSeed(env.STUDIO_BENCH_SEED));
  return JSON.stringify(report, null, 1) + '\n';
}

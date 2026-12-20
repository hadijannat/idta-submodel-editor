// SPDX-License-Identifier: MPL-2.0
// @vitest-environment node
//
// The ordinary run uses the smallest profile once: it shows that every
// workload returns a checked result and says nothing about speed.
// `npm run bench:studio` measures the standard profile and writes the report
// to the file named in STUDIO_BENCH_OUT, or prints it.
import { execFileSync } from 'node:child_process';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { describe, expect, it, vi } from 'vitest';

import type { Draft } from '../src/studio/types';
import pins from '../src/studio/clientRelease.json';
import { identities, lookup, textOf } from '../src/studio/model';
import * as editor from '../src/studio/model';
import {
  CheckFailed,
  PROFILES,
  catalogue,
  measure,
  products,
  run,
  serial,
  summarise,
  workloads,
  parseSeed,
  measureFromEnvironment,
  environmentFacts,
  type Workload,
  type Facts,
} from './benchmarks/studioBenchmark';

const SEED = 20261218;

describe('the smallest profile', () => {
  const report = run('check', SEED);

  it('checks every workload and none fails', () => {
    expect(report.errors).toEqual([]);
    expect(Object.keys(report.workloads)).toEqual([
      'edit-create-product',
      'edit-duplicate-product',
      'edit-compare-versions',
      'index-catalogue',
      'search-catalogue',
      'search-guides',
      'validate-product-list-12',
      'index-product-list-12',
      'search-product-list-12',
    ]);
    for (const [name, record] of Object.entries(report.workloads)) {
      expect(record.checked, name).toBe(true);
      expect(record.failure_count, name).toBe(0);
      expect(record.results, name).toEqual([record.result]);
      expect(record.stable, name).toBe(true);
      expect(record.samples_ms, name).toHaveLength(1);
      expect(record.median_ms, name).toBeGreaterThanOrEqual(0);
      expect(Object.keys(record.result ?? {}), name).not.toHaveLength(0);
    }
  });

  it('says what was run', () => {
    expect(report).toMatchObject({
      studioBenchmark: 1,
      tier: 'unit',
      profile: 'check',
      seed: SEED,
      warmups: 0,
      repetitions: 1,
    });
    expect(report.started).toMatch(/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/);
  });

  it('reports what the functions returned', () => {
    const result = (name: string) => report.workloads[name].result as Record<string, number>;

    expect(result('edit-create-product').submodels).toBe(5);
    expect(result('edit-create-product').definitions).toBe(130);
    expect(result('edit-create-product').edited).toBe(1);
    expect(result('edit-duplicate-product').definitions).toBe(
      result('edit-create-product').definitions
    );
    expect(result('edit-compare-versions').changes).toBe(1);
    expect(result('index-catalogue').rows).toBeGreaterThan(result('index-catalogue').current);
    expect(result('index-catalogue')).toMatchObject({
      rows: 235,
      guided: 76,
      guides: 77,
      current: 84,
    });
    expect(result('search-catalogue').guided).toBe(76);
    expect(report.workloads['search-catalogue'].sizes.queries).toBe(8);
    expect(report.workloads['search-guides'].sizes.queries).toBe(7);
    expect(result('search-catalogue')['no-such-template-zz']).toBe(0);
    expect(result('search-catalogue')['02006']).toBeGreaterThan(0);
    // Twelve products: two lack a name, and the first and last share an identifier.
    expect(result('validate-product-list-12')).toEqual({
      products: 12,
      withIssue: 4,
      missingName: 2,
      sharedIdentifier: 2,
    });
    expect(result('index-product-list-12')).toEqual({ products: 12, ready: 8, input: 4 });
    expect(result('search-product-list-12')).toEqual({ products: 12, input: 4, ready: 8 });
  });

  it('keeps the requested seed and environment in the written report', () => {
    const text = measureFromEnvironment({ STUDIO_BENCH: 'check', STUDIO_BENCH_SEED: '7' });
    const data = JSON.parse(text);
    expect(data.seed).toBe(7);
    expect(data.profile).toBe('check');
    expect(data.environment).toEqual(environmentFacts());
    expect(Object.keys(data.workloads)).toEqual(Object.keys(report.workloads));
    expect(data.errors).toEqual([]);
  });

  it('gives the same results for the same seed', () => {
    const again = run('check', SEED);

    for (const [name, record] of Object.entries(report.workloads)) {
      expect(again.workloads[name].result, name).toEqual(record.result);
    }
  });

  it('runs only the workloads that are named', () => {
    const one = run('check', SEED, ['search-guides']);

    expect(Object.keys(one.workloads)).toEqual(['search-guides']);
  });

  it('reports a workload that fails its check, and measures the others', () => {
    const failing = run('check', SEED, undefined, () => [
      {
        name: 'wrong',
        check: () => ({}),
        sizes: {},
        run: () => {
          throw new CheckFailed('the answer was wrong');
        },
      },
      { name: 'right', sizes: {}, run: () => ({ value: 1 }), check: (v) => v as Facts },
    ]);

    expect(failing.errors).toEqual(['wrong: CheckFailed: the answer was wrong']);
    expect(failing.workloads.wrong).toMatchObject({ checked: false, samples_ms: [] });
    expect(failing.workloads.right).toMatchObject({ checked: true, result: { value: 1 } });
  });

  it('reports input that could not be prepared, and measures nothing', () => {
    const unprepared = run('check', SEED, undefined, () => {
      throw new CheckFailed('the catalogue is empty');
    });

    expect(unprepared.errors).toEqual(['CheckFailed: the catalogue is empty']);
    expect(unprepared.workloads).toEqual({});
  });
});

describe('fictional products', () => {
  const all = catalogue();
  const values = (seed: number) =>
    products(all, seed, 6).map((draft) => {
      const plate = draft.environment.submodels![0];
      return ['SerialNumber', 'ArticleNumber', 'TypeNameOfProduct', 'ManufacturerName']
        .map((key) => textOf(lookup(plate, key)))
        .join('|');
    });

  it('uses the pinned quick starts, including all nameplate definitions', () => {
    for (const [code, pin] of Object.entries(pins.quickStarts)) {
      expect(all[code as keyof typeof pins.quickStarts]).toMatchObject(pin);
    }
    const model = all['02006'].environment;
    expect(model.submodels![0].submodelElements).toHaveLength(21);
    expect(model.conceptDescriptions).toHaveLength(35);
    expect(model.assetAdministrationShells).toHaveLength(1);
    expect(lookup(model.submodels![0], 'Markings')).toBeDefined();
  });

  it.each(['02006-4.0.aasx', '02003-2.0.4.json.gz'])('rejects a changed source %s', (suffix) => {
    const read = (file: string) => {
      if (!file.endsWith(suffix)) return readFileSync(file);
      return suffix.endsWith('aasx')
        ? Buffer.from('different source')
        : readFileSync('tests/benchmarks/02006-4.0.json.gz');
    };
    expect(() => catalogue(read)).toThrow(CheckFailed);
  });

  it('depend on the seed alone, apart from their random identifiers', () => {
    // The serial number names the seed. The type and article numbers are drawn from it.
    const drawn = (seed: number) =>
      values(seed).map((text) => text.split('|').slice(1, 3).join('|'));

    expect(values(7)).toEqual(values(7));
    expect(values(8)).not.toEqual(values(7));
    expect(drawn(7)).toEqual(drawn(7));
    expect(drawn(8)).not.toEqual(drawn(7));
    expect(new Set(drawn(7)).size).toBe(6);
    expect(values(7)[3].startsWith(serial(7, 3) + '|A-')).toBe(true);
  });

  it('carry the faults the checks must find', () => {
    const drafts = products(all, 7, 10);
    const plate = (index: number) => drafts[index].environment.submodels![0];

    expect(textOf(lookup(plate(4), 'ManufacturerName'))).toBe('');
    expect(textOf(lookup(plate(9), 'ManufacturerName'))).toBe('');
    expect(textOf(lookup(plate(3), 'ManufacturerName'))).not.toBe('');
    expect(plate(9).id).toBe(plate(0).id);
    expect(plate(5).id).not.toBe(plate(0).id);
    expect(new Set(drafts.flatMap((draft) => identities(draft))).size).toBe(10 * 3 - 1);
  });

  it('leave the templates as they were', () => {
    const before = JSON.stringify(all['02006'].environment);

    products(all, 7, 3);

    expect(JSON.stringify(all['02006'].environment)).toBe(before);
  });
});

describe('measurement', () => {
  const workload = (run: () => Facts): Workload => ({
    name: 'test',
    sizes: {},
    run,
    check: (v) => v as Facts,
  });

  it('keeps every sample and no warm-up', () => {
    let calls = 0;

    const record = measure(
      workload(() => {
        calls += 1;
        return { value: 1 };
      }),
      2,
      5
    );

    expect(calls).toBe(7);
    expect(record.samples_ms).toHaveLength(5);
    expect(record).toMatchObject({ checked: true, stable: true, result: { value: 1 } });
  });

  it('does not report a failed check as a timing', () => {
    let calls = 0;

    const record = measure(
      workload(() => {
        calls += 1;
        if (calls === 3) throw new CheckFailed('the third answer was wrong');
        return { value: 1 };
      }),
      0,
      5
    );

    expect(record.checked).toBe(false);
    expect(record.samples_ms).toHaveLength(2);
    expect(record).not.toHaveProperty('median_ms');
    expect(record).not.toHaveProperty('p95_ms');
    expect(record.failure_count).toBe(1);
    expect(record.errors).toEqual(['CheckFailed: the third answer was wrong']);
    expect(
      measure(
        workload(() => {
          throw new CheckFailed('wrong at once');
        }),
        0,
        3
      )
    ).toMatchObject({ checked: false, samples_ms: [], errors: ['CheckFailed: wrong at once'] });
  });

  it('marks a result that changes between runs', () => {
    let calls = 0;

    const record = measure(
      workload(() => ({ value: (calls += 1) })),
      0,
      3
    );

    expect(record).toMatchObject({ checked: true, stable: false });
  });

  it('summarises as the service benchmark does', () => {
    // The same numbers are expected in backend/tests/test_studio_benchmark.py.
    expect(summarise([1, 2, 3, 10])).toEqual({
      median_ms: 2.5,
      p95_ms: 10,
      min_ms: 1,
      max_ms: 10,
      mean_ms: 4,
      stdev_ms: 4.082,
    });
    expect(summarise([5]).stdev_ms).toBe(0);
    const hundred = Array.from({ length: 100 }, (_, index) => index + 1);
    expect(summarise(hundred).p95_ms).toBe(95);
    expect(summarise([3, 1, 2]).p95_ms).toBe(3);
  });

  it('uses the documented profiles to select list sizes and count runs', () => {
    for (const [name, sizes, warmups, samples] of [
      ['check', [12], 0, 1],
      ['standard', [100, 1000], 3, 25],
    ] as const) {
      const calls: number[] = [];
      const result = run(name, SEED, undefined, (_, profile) =>
        profile.products.map((products) => ({
          ...workload(() => {
            calls.push(products);
            return { products };
          }),
          name: 'list-' + products,
          sizes: { products },
        }))
      );
      expect(result.errors).toEqual([]);
      expect(result).toMatchObject({ profile: name, warmups, repetitions: samples });
      expect(calls).toEqual(sizes.flatMap((size) => Array(warmups + samples).fill(size)));
      for (const size of sizes) {
        expect(result.workloads['list-' + size].samples_ms).toHaveLength(samples);
      }
    }
    expect(() => run('fast', SEED)).toThrow(CheckFailed);
  });

  it('ignores a parent checkout when running from a source copy', () => {
    const facts = environmentFacts((...command: string[]) =>
      command[1] === '--show-toplevel' ? path.resolve('../..') : 'private-parent-data'
    );
    expect([facts.commit, facts.uncommitted_changes]).toEqual([null, null]);
    expect(JSON.stringify(facts)).not.toContain('private-parent-data');
  });

  it('records the actual runtime and machine on the measured report without private fields', () => {
    const user = vi
      .spyOn(os, 'userInfo')
      .mockReturnValue({ ...os.userInfo(), username: 'fictional-login-name' });
    const host = vi.spyOn(os, 'hostname').mockReturnValue('fictional-hostname.invalid');
    const report = (() => {
      try {
        return run('check', SEED, ['search-guides']);
      } finally {
        host.mockRestore();
        user.mockRestore();
      }
    })();
    const facts = environmentFacts();
    expect(facts).not.toHaveProperty('hostname');
    expect(report.environment).toEqual({
      commit: facts.commit,
      uncommitted_changes: facts.uncommitted_changes,
      system: os.type(),
      release: os.release(),
      machine: os.arch(),
      cpu: os.cpus()[0]?.model ?? null,
      logical_cpus: os.cpus().length,
      memory_total: os.totalmem(),
      node: process.versions.node,
      v8: process.versions.v8,
    });
    const text = JSON.stringify(report);
    for (const privateValue of [
      'fictional-hostname.invalid',
      'fictional-login-name',
      process.cwd(),
      os.homedir(),
    ]) {
      if (privateValue !== '/') {
        expect(text).not.toContain(privateValue);
        expect(JSON.stringify(facts)).not.toContain(privateValue);
      }
    }
  });

  it('distinguishes tracked changes from new report files', () => {
    for (const [status, dirty] of [
      ['', false],
      ['M  a', true],
      [' M a', true],
      [null, null],
    ] as const) {
      const args: string[][] = [];
      const facts = environmentFacts((...command: string[]) => {
        args.push(command);
        if (command[1] === '--show-toplevel') return path.resolve('..');
        if (command[0] === 'status') return status;
        return 'b'.repeat(40);
      });
      expect(args).toContainEqual(['status', '--porcelain', '--untracked-files=no']);
      expect(facts.uncommitted_changes).toBe(dirty);
      expect(facts.commit).toBe('b'.repeat(40));
    }
  });

  it('rejects invalid CLI and direct seeds, missing workloads and inherited profile keys', () => {
    for (const input of [
      '',
      ' ',
      '-1',
      '+1',
      'Infinity',
      'NaN',
      '0x1',
      '2.5',
      '4294967296',
      '1e100',
      ' 9',
    ]) {
      expect(() => parseSeed(input), input).toThrow(CheckFailed);
    }
    expect(parseSeed(undefined)).toBe(SEED);
    expect(parseSeed('0')).toBe(0);
    expect(parseSeed('4294967295')).toBe(4294967295);
    for (const seed of [-1, 2 ** 32, 0.1, NaN, Infinity])
      expect(() => run('check', seed)).toThrow(CheckFailed);
    expect(() => run('constructor', 0)).toThrow(CheckFailed);
    expect(run('check', 0, ['search-guides', 'typo']).errors).not.toHaveLength(0);
    expect(run('check', 0, ['typo']).errors).not.toHaveLength(0);
    expect(run('check', 0, undefined, () => []).errors).not.toHaveLength(0);
  });

  it('keeps paths out of failures and checks performed after timing', () => {
    const crash = () => {
      throw new Error('example-person.test ' + process.cwd() + ' /home/example-person');
    };
    const prepare = () => [{ name: 'failure', sizes: {}, run: () => 1, check: crash }];
    for (const report of [
      run('check', SEED, undefined, crash),
      run('check', SEED, undefined, prepare),
    ]) {
      expect(report.failure_count).toBe(1);
      expect(JSON.stringify(report)).not.toContain(process.cwd());
      expect(JSON.stringify(report)).not.toContain('example-person');
    }
  });

  it('times just the work and verifies warm-ups and samples', () => {
    const events: string[] = [];
    const clock = () => {
      events.push('clock');
      return events.length;
    };
    const checked = measure(
      {
        name: 'observable',
        sizes: {},
        run: () => {
          events.push('work');
          return 'answer';
        },
        check: (value) => {
          expect(value).toBe('answer');
          events.push('check');
          return { index: events.length };
        },
      },
      1,
      2,
      clock
    );
    expect(events).toEqual([
      'work',
      'check',
      'clock',
      'work',
      'clock',
      'check',
      'clock',
      'work',
      'clock',
      'check',
    ]);
    expect(checked.samples_ms).toEqual([2, 2]);
    expect(checked.results).toEqual([{ index: 6 }, { index: 10 }]);
    expect(checked.stable).toBe(false);
  });

  it('keeps a failed check out of the samples and summaries', () => {
    let calls = 0;
    const record = measure(
      {
        name: 'bad',
        sizes: {},
        run: () => ++calls,
        check: (v) => {
          if (v !== 1) throw new CheckFailed('unexpected result');
          return { count: 1 };
        },
      },
      0,
      3
    );
    expect(calls).toBe(2);
    expect(record.checked).toBe(false);
    expect(record.samples_ms).toHaveLength(1);
    expect(record).not.toHaveProperty('median_ms');
    expect(record).not.toHaveProperty('p95_ms');
  });

  it('gives a commit only for a checkout', () => {
    const facts = environmentFacts();

    // A copy of the sources without their history has no commit, and none is made up.
    if (existsSync(path.resolve('..', '.git'))) {
      expect(facts.commit).toBe(
        execFileSync('git', ['rev-parse', 'HEAD'], { encoding: 'utf8' }).trim()
      );
    } else expect([facts.commit, facts.uncommitted_changes]).toEqual([null, null]);
  });
});

describe('workload checks on damaged answers', () => {
  const source = catalogue()['02006'].environment.assetAdministrationShells![0];
  const shell = (v: unknown) => (v as Draft).environment.assetAdministrationShells![0];
  const replaceOne = (v: unknown) => {
    const rows = (v as { everything: unknown[] }).everything;
    rows[0] = rows[1];
  };
  const cases: [string, string, string, (result: unknown) => void][] = [
    [
      'edit-create-product',
      'identifier from template shell',
      'a product kept or repeated an identifier',
      (v) => {
        shell(v).id = source.id;
      },
    ],
    [
      'edit-create-product',
      'identifier from template asset',
      'a product kept or repeated an identifier',
      (v) => {
        shell(v).assetInformation.globalAssetId = source.assetInformation.globalAssetId;
      },
    ],
    [
      'edit-duplicate-product',
      'identifier from template shell',
      'a product kept or repeated an identifier',
      (v) => {
        shell(v).id = source.id;
      },
    ],
    [
      'edit-create-product',
      'shell reference type',
      'the shell no longer points at its submodels',
      (v) => {
        shell(v).submodels![0].type = 'ExternalReference';
      },
    ],
    [
      'edit-create-product',
      'shell key type',
      'the shell no longer points at its submodels',
      (v) => {
        shell(v).submodels![0].keys[0].type = 'AssetAdministrationShell';
      },
    ],
    [
      'edit-duplicate-product',
      'shell extra key',
      'the shell no longer points at its submodels',
      (v) => {
        const keys = shell(v).submodels![0].keys;
        keys.push(keys[0]);
      },
    ],
    [
      'edit-duplicate-product',
      'manufacturer',
      'a copy lost its manufacturer name',
      (v) => {
        lookup((v as Draft).environment.submodels![0], 'ManufacturerName')!.value = [];
      },
    ],
    [
      'edit-compare-versions',
      'change field',
      'the change is not the edited field',
      (v) => {
        (v as { changes: { key: string }[] }).changes[0].key = 'Other.value';
      },
    ],
    [
      'index-catalogue',
      'guided association',
      'guided releases differ from their pins',
      (v) => {
        const [a, b] = (v as { guided?: string }[]).filter((row) => row.guided);
        [a.guided, b.guided] = [b.guided, a.guided];
      },
    ],
    [
      'index-catalogue',
      'guided companion',
      'guided releases differ from their pins',
      (v) => {
        const row = (v as { guided?: string; secondary?: string }[]).find((row) => row.secondary)!;
        [row.guided, row.secondary] = [row.secondary, row.guided];
      },
    ],
    ['search-catalogue', 'empty', 'an empty search hides a release', replaceOne],
    ['search-guides', 'empty', 'an empty search hides a guide', replaceOne],
    ['search-product-list-12', 'empty', 'an empty search hides a product', replaceOne],
    [
      'search-product-list-12',
      'input',
      'the input filter changed',
      (v) => {
        (v as { input: unknown[] }).input.length = 0;
      },
    ],
    [
      'edit-create-product',
      'identifier',
      'a product kept or repeated an identifier',
      (v) => {
        const models = (v as Draft).environment.submodels!;
        models[0].id = models[1].id;
      },
    ],
    [
      'edit-create-product',
      'shell',
      'the shell no longer points at its submodels',
      (v) => {
        (v as Draft).environment.assetAdministrationShells![0].submodels = [];
      },
    ],
    [
      'edit-create-product',
      'field',
      'the edited field lost its text',
      (v) => {
        lookup((v as Draft).environment.submodels![0], 'SerialNumber')!.value = 'wrong';
      },
    ],
    [
      'edit-create-product',
      'submodel',
      'a product lacks a submodel',
      (v) => {
        (v as Draft).environment.submodels!.pop();
      },
    ],
    [
      'edit-duplicate-product',
      'definition',
      'a product lost or changed a definition',
      (v) => {
        (v as Draft).environment.conceptDescriptions![0].id = 'urn:example:different';
      },
    ],
    [
      'edit-duplicate-product',
      'serial',
      'a copy kept its original serial number',
      (v) => {
        lookup((v as Draft).environment.submodels![0], 'SerialNumber')!.value = 'retained';
      },
    ],
    [
      'edit-compare-versions',
      'change',
      'one edit is not one change',
      (v) => {
        (v as { changes: unknown[] }).changes.length = 0;
      },
    ],
    [
      'index-catalogue',
      'guided',
      'guided releases differ from their pins',
      (v) => {
        const rows = v as { guided?: string }[];
        delete rows.find((row) => row.guided)!.guided;
      },
    ],
    [
      'index-catalogue',
      'release',
      'the index lost a release',
      (v) => {
        // Keep counts, guide flags and the number of current releases unchanged.
        const [lost, replacement] = (v as { guided?: string; release: { path: string } }[]).filter(
          (row) => !row.guided
        );
        lost.release.path = replacement.release.path;
      },
    ],
    [
      'search-catalogue',
      'battery',
      'battery search lost affected releases',
      (v) => {
        (v as { hits: unknown[][] }).hits[3] = [];
      },
    ],
    [
      'search-guides',
      'version',
      'version search lost matching guides',
      (v) => {
        (v as { hits: unknown[][] }).hits[4] = [];
      },
    ],
    [
      'search-catalogue',
      'guided',
      'the guided filter lost or added releases',
      (v) => {
        (v as { guided: unknown[] }).guided.length = 0;
      },
    ],
    [
      'search-catalogue',
      'guided paths',
      'the guided filter lost or added releases',
      (v) => {
        // The real row also occurs in the unfiltered search results.
        // Replace only the filtered row, preserving its guide and digest.
        const rows = (v as { guided: { guided: string; release: { path: string } }[] }).guided;
        const i = rows.findIndex((row) => row.guided === '02006');
        rows[i] = structuredClone(rows[i]);
        rows[i].release.path += '-other';
      },
    ],
    [
      'search-catalogue',
      'nameplate',
      'the nameplate is not found by number or name',
      (v) => {
        (v as { hits: unknown[][] }).hits[1] = [];
      },
    ],
    [
      'search-guides',
      'nameplate',
      'the guide search lost the nameplate',
      (v) => {
        (v as { hits: string[][] }).hits[0] = [];
      },
    ],
    [
      'validate-product-list-12',
      'manufacturer',
      'incorrect missing manufacturer name',
      (v) => {
        (v as unknown[][])[4] = [];
      },
    ],
    [
      'validate-product-list-12',
      'identifier',
      'incorrect shared identifier',
      (v) => {
        (v as unknown[][])[0] = [];
      },
    ],
    [
      'index-product-list-12',
      'status',
      'wrong product status',
      (v) => {
        (v as { status: string }[])[0].status = 'ready';
      },
    ],
    [
      'search-product-list-12',
      'serial',
      'serial number finds the wrong product',
      (v) => {
        (v as { one: unknown[] }).one.length = 0;
      },
    ],
    [
      'search-product-list-12',
      'ready',
      'the ready filter changed',
      (v) => {
        (v as { ready: unknown[] }).ready.length = 0;
      },
    ],
  ];
  const prepared = workloads(SEED, PROFILES.check);
  it.each(cases)('rejects damaged %s %s', (name, _reason, expected, damage) => {
    const op = prepared.find((item) => item.name === name)!;
    expect(op.check(op.run())).toBeTruthy();
    const answer = structuredClone(op.run());
    damage(answer);
    expect(() => op.check(answer)).toThrow(new CheckFailed(expected));
  });

  it('rejects a duplicate that changed its original', () => {
    const real = editor.duplicate;
    const spy = vi.spyOn(editor, 'duplicate').mockImplementation((...args) => {
      const copy = real(...args);
      args[0].environment.assetAdministrationShells![0].idShort = 'Changed';
      return copy;
    });
    try {
      const op = workloads(SEED, PROFILES.check).find(
        (item) => item.name === 'edit-duplicate-product'
      )!;
      expect(() => op.check(op.run())).toThrow(/changed the original/);
    } finally {
      spy.mockRestore();
    }
  });
});

// Opt-in: the measurement itself. Not part of the ordinary run.
describe.runIf(process.env.STUDIO_BENCH)('npm run bench:studio', () => {
  it('measures the chosen profile and writes the report', () => {
    const text = measureFromEnvironment(process.env);
    if (process.env.STUDIO_BENCH_OUT) writeFileSync(process.env.STUDIO_BENCH_OUT, text);
    else process.stdout.write(text);
    const parsed = JSON.parse(text);
    expect(parsed.errors).toEqual([]);
    expect(parsed.seed).toBe(parseSeed(process.env.STUDIO_BENCH_SEED));
    expect(parsed.environment).toEqual(environmentFacts());
  });
});

// SPDX-License-Identifier: MPL-2.0
// @vitest-environment node
/**
 * Which way imports may run between Supplier Studio and the classic editor.
 *
 * Each rule is a function of a project, so the same rule runs on the real
 * source tree and on small examples that break it. A rule that could not
 * fail would prove nothing: every rule below has an example it rejects.
 *
 * The rules read import statements. `importGraph.ts` lists what that cannot
 * see.
 */
import { fileURLToPath } from 'node:url';
import { beforeAll, describe, expect, it } from 'vitest';
import {
  cycles,
  edgesOf,
  globalsUsed,
  importsFromEveryNode,
  importsOf,
  isTest,
  matching,
  pathTo,
  readProject,
  readsEveryNode,
  resolve,
  runtimeGraph,
  type Project,
} from './importGraph';

// Vite also reads a specifier that starts with `/` from the project root.
const ALIASES = { '@/': 'src/', '/src/': 'src/' };
const STUDIO = 'src/studio/';

/** The one classic module Studio may import: the backend address, nothing else. */
const STUDIO_MAY_IMPORT = ['src/services/apiBase.ts'];
/** What both editors use. It imports neither of them, so it cannot tie them together. */
const SHARED = ['src/shared/', 'src/semantic/'];
/** Outside itself, the shared code may only use the backend address and these types. */
const SHARED_MAY_IMPORT = [...STUDIO_MAY_IMPORT, 'src/types/semantic.ts'];
/** The only shared module that talks to the network. */
const SEND = 'src/shared/http.ts';
/** The packages Studio may import. Every other package is a decision to record here. */
const STUDIO_PACKAGES = ['react'];
/** The one way into Studio from the classic editor: the entry point loads it lazily. */
const ENTRY = { from: 'src/main.tsx', to: 'src/studio/Studio.tsx' };

/** The only Studio module that talks to the network. */
const HTTP = 'src/studio/http.ts';
/** The only Studio module that reads or writes browser storage. */
const STORAGE = 'src/studio/storage.ts';

const NETWORK_GLOBALS = [
  'fetch',
  'XMLHttpRequest',
  'WebSocket',
  'EventSource',
  'WebTransport',
  'RTCPeerConnection',
  'navigator.sendBeacon',
  'navigator.serviceWorker',
  'importScripts',
  // Each of these loads the address it is given.
  'Worker',
  'SharedWorker',
  'Image',
];
const STORAGE_GLOBALS = [
  'localStorage',
  'sessionStorage',
  'indexedDB',
  'caches',
  'document.cookie',
  'cookieStore',
  'navigator.storage',
];

/**
 * Studio modules (not components) that may reach the network module.
 * A module that is not listed validates, indexes or converts data and must
 * work without a connection.
 */
const MAY_REACH_NETWORK = [
  'api.ts',
  'backup.ts',
  'catalogueExamples.ts',
  'http.ts',
  'importFiles.ts',
  'useBuyerDesign.ts',
  'useFileLookup.ts',
  'useGuide.ts',
  'useWorkspace.ts',
].map((name) => STUDIO + name);

/** Studio modules (not components) that may reach the shared network module. */
const MAY_REACH_SEND = ['exchange/api.ts', 'exchange/useExchange.ts'].map((name) => STUDIO + name);

/** Studio modules (not components) that may reach browser storage. */
const MAY_REACH_STORAGE = ['storage.ts', 'useBuyerDesign.ts', 'useWorkspace.ts'].map(
  (name) => STUDIO + name
);

const inStudio = (path: string) => path.startsWith(STUDIO);
const inShared = (path: string) => SHARED.some((folder) => path.startsWith(folder));
const production = (path: string) => !isTest(path);
const isModule = (path: string) => inStudio(path) && production(path) && /\.[cm]?ts$/.test(path);

/** Where a relative or aliased specifier points, whether or not a source file is there. */
function target(from: string, specifier: string): string | null {
  if (specifier.startsWith('@/')) return 'src/' + specifier.slice(2);
  if (specifier.startsWith('/')) return specifier.slice(1);
  if (!specifier.startsWith('.')) return null;
  const parts = from.split('/').slice(0, -1);
  for (const part of specifier.split('/')) {
    if (part === '..') parts.pop();
    else if (part !== '.') parts.push(part);
  }
  return parts.join('/');
}

/** Studio imports nothing outside its folder, apart from the allowed modules. */
function studioLeaks(project: Project, allowed = STUDIO_MAY_IMPORT): string[] {
  const leaks: string[] = [];
  for (const edge of edgesOf(project, ALIASES, production)) {
    if (!inStudio(edge.from) || !production(edge.from)) continue;
    const where = edge.to ?? target(edge.from, edge.specifier);
    if (where === null || inStudio(where + '/') || inStudio(where)) continue;
    if (inShared(where)) continue;
    if (!allowed.includes(where)) leaks.push(`${edge.from} -> ${where}`);
  }
  return leaks.sort();
}

/** What the shared code imports from either editor, or from another package than React. */
function sharedLeaks(project: Project): string[] {
  const leaks: string[] = [];
  for (const edge of edgesOf(project, ALIASES, production)) {
    if (!inShared(edge.from) || !production(edge.from)) continue;
    const where = edge.to ?? target(edge.from, edge.specifier) ?? edge.specifier;
    if (inShared(where) || SHARED_MAY_IMPORT.includes(where)) continue;
    if (!STUDIO_PACKAGES.includes(where)) leaks.push(`${edge.from} -> ${where}`);
  }
  return leaks.sort();
}

/** The packages Studio imports beyond the allowed ones. */
function studioPackages(project: Project, allowed = STUDIO_PACKAGES): string[] {
  const found = new Set<string>();
  for (const edge of edgesOf(project, ALIASES, production)) {
    if (!inStudio(edge.from) || !production(edge.from)) continue;
    if (edge.to !== null || target(edge.from, edge.specifier) !== null) continue;
    const name = edge.specifier.startsWith('@')
      ? edge.specifier.split('/').slice(0, 2).join('/')
      : edge.specifier.split('/')[0];
    if (!allowed.includes(name)) found.add(`${edge.from} -> ${name}`);
  }
  return [...found].sort();
}

/** The classic editor reaches Studio only through the entry point. */
function classicReachesStudio(project: Project, entry = ENTRY): string[] {
  const found: string[] = [];
  for (const edge of edgesOf(project, ALIASES, production)) {
    if (inStudio(edge.from) || !production(edge.from)) continue;
    const where = edge.to ?? target(edge.from, edge.specifier);
    if (where === null || !(inStudio(where) || inStudio(where + '/'))) continue;
    if (edge.from !== entry.from || where !== entry.to) found.push(`${edge.from} -> ${where}`);
  }
  return found.sort();
}

const graphOf = (project: Project) =>
  runtimeGraph(edgesOf(project, ALIASES, production), production);

/** Studio modules that use a browser global outside the one module that may. */
function strayGlobals(
  project: Project,
  globals: string[],
  owner: string,
  inside = inStudio
): string[] {
  const found: string[] = [];
  for (const [path, source] of project) {
    if (!inside(path) || !production(path) || path === owner) continue;
    for (const name of globalsUsed(path, source, globals)) found.push(`${path} uses ${name}`);
  }
  return found.sort();
}

/** Studio modules that reach `sink` through imports without being listed. */
function unlistedReach(project: Project, sink: string, listed: string[]): string[] {
  const graph = graphOf(project);
  const found: string[] = [];
  for (const path of project.keys()) {
    if (!isModule(path) || listed.includes(path)) continue;
    const chain = pathTo(graph, path, (step) => step === sink);
    if (chain) found.push(chain.join(' -> '));
  }
  return found.sort();
}

/** Listed modules that no longer reach `sink`: the list must not go stale. */
function staleListing(project: Project, sink: string, listed: string[]): string[] {
  const graph = graphOf(project);
  return listed.filter(
    (path) => path !== sink && pathTo(graph, path, (step) => step === sink) === null
  );
}

// The folder of the frontend, wherever the tests are started from.
const ROOT = fileURLToPath(new URL('..', import.meta.url));
const real = readProject(ROOT, 'src');
const with_ = (changes: Record<string, string>): Project =>
  new Map([...real, ...Object.entries(changes)]);
const source = (path: string) => {
  const text = real.get(path);
  if (text === undefined) throw new Error(`${path} is not in the project`);
  return text;
};

// Parsing the tree is most of the work of this file. It is done once here, so
// that it is not part of whichever test runs first, and in two steps of about
// the same size, so that each has the time limit of a step to itself.
const toRead = [...real].filter(([path]) => production(path));
const firstHalf = (() => {
  const all = toRead.reduce((sum, [, text]) => sum + text.length, 0);
  let seen = 0;
  return toRead.findIndex(([, text]) => (seen += text.length) * 2 >= all) + 1;
})();
// Printed and not asserted: a step grows with the tree, and a run shows how near its limit it is.
const timed = (what: string, work: () => void) => {
  const started = performance.now();
  work();
  console.info(`${what} in ${Math.round(performance.now() - started)} ms`);
};
beforeAll(() =>
  timed(`read the imports of ${firstHalf} of ${toRead.length} files`, () => {
    for (const [path, text] of toRead.slice(0, firstHalf)) importsOf(path, text);
  })
);
beforeAll(() =>
  timed(`read the imports of the other ${toRead.length - firstHalf} files and resolved all`, () => {
    edgesOf(real, ALIASES, production);
  })
);

describe('the source tree', () => {
  it('was read', () => {
    expect(real.size).toBeGreaterThan(250);
    expect([...real.keys()].filter((path) => isModule(path)).length).toBeGreaterThan(40);
    for (const path of [HTTP, STORAGE, ENTRY.from, ENTRY.to, ...STUDIO_MAY_IMPORT])
      expect(real.has(path), path).toBe(true);
  });

  it('lets Studio import nothing from the classic editor but the backend address', () => {
    expect(studioLeaks(real)).toEqual([]);
  });

  it('lets the shared code import neither editor', () => {
    expect([...real.keys()].filter(inShared).length).toBeGreaterThan(5);
    expect(sharedLeaks(real)).toEqual([]);
  });

  it('lets the shared code use the network in one module and storage nowhere', () => {
    expect(strayGlobals(real, NETWORK_GLOBALS, SEND, inShared)).toEqual([]);
    expect(globalsUsed(SEND, source(SEND), NETWORK_GLOBALS)).toEqual(['fetch']);
    expect(strayGlobals(real, STORAGE_GLOBALS, '', inShared)).toEqual([]);
    expect(unlistedReach(real, SEND, MAY_REACH_SEND)).toEqual([]);
    expect(staleListing(real, SEND, MAY_REACH_SEND)).toEqual([]);
  });

  it('lets Studio import no package but React', () => {
    expect(studioPackages(real)).toEqual([]);
  });

  it('lets the classic editor reach Studio only through the entry point', () => {
    expect(classicReachesStudio(real)).toEqual([]);
    // The entry point really does load it, and lazily.
    const entry = importsOf(ENTRY.from, source(ENTRY.from));
    expect(entry).toContainEqual({
      specifier: './studio/Studio',
      kind: 'dynamic',
      typeOnly: false,
    });
  });

  it('keeps the backend address in a module that imports nothing', () => {
    const path = STUDIO_MAY_IMPORT[0];
    expect(importsOf(path, source(path))).toEqual([]);
    expect(globalsUsed(path, source(path), [...NETWORK_GLOBALS, ...STORAGE_GLOBALS])).toEqual([]);
  });

  it('has no module that imports itself through others', () => {
    expect(cycles(graphOf(real))).toEqual([]);
  });

  it('talks to the network from one Studio module only', () => {
    expect(strayGlobals(real, NETWORK_GLOBALS, HTTP)).toEqual([]);
    expect(globalsUsed(HTTP, source(HTTP), NETWORK_GLOBALS)).toEqual(['fetch']);
  });

  it('touches browser storage from one Studio module only', () => {
    expect(strayGlobals(real, STORAGE_GLOBALS, STORAGE)).toEqual([]);
    expect(globalsUsed(STORAGE, source(STORAGE), STORAGE_GLOBALS)).toEqual(['indexedDB']);
  });

  it('keeps every unlisted Studio module away from the network module', () => {
    expect(unlistedReach(real, HTTP, MAY_REACH_NETWORK)).toEqual([]);
    expect(staleListing(real, HTTP, MAY_REACH_NETWORK)).toEqual([]);
  });

  it('keeps every unlisted Studio module away from browser storage', () => {
    expect(unlistedReach(real, STORAGE, MAY_REACH_STORAGE)).toEqual([]);
    expect(staleListing(real, STORAGE, MAY_REACH_STORAGE)).toEqual([]);
  });
});

describe('the real tree with one fault', () => {
  it('reports Studio loading the classic client for the backend address', () => {
    // This is the import the rule was written for.
    const before = source(HTTP).replace('../services/apiBase', '../services/api');
    expect(before).not.toBe(source(HTTP));
    expect(studioLeaks(with_({ [HTTP]: before }))).toEqual([`${HTTP} -> src/services/api.ts`]);
  });

  it('reports the classic client behind an alias, a barrel, a lazy import and a require', () => {
    const model = 'src/studio/modelSize.ts';
    for (const line of [
      "import { apiFetch } from '@/services/api';",
      "import '../services/api';",
      "export * from '../services/api';",
      "export { apiFetch } from '../services/api';",
      "import type { ApiError } from '../services/api';",
      "const client = import('../services/api');",
      "const client = require('../services/api');",
      "import client = require('../services/api');",
      "import { apiFetch } from '../services/api.ts';",
      "import { apiFetch } from '/src/services/api';",
      "const client = import.meta.glob('../services/api.ts');",
      "const client = new URL('../services/api.ts', import.meta.url);",
      'const client = () => import(`../services/api`);',
      "const client = import.meta.glob(['./*.ts', '../services/api.ts'], { eager: true });",
    ]) {
      const leaks = studioLeaks(with_({ [model]: `${line}\n${source(model)}` }));
      expect(leaks, line).toEqual([`${model} -> src/services/api.ts`]);
    }
  });

  it('reports any other classic module, a classic folder and a classic stylesheet', () => {
    const model = 'src/studio/modelSize.ts';
    const leaks = (line: string) => studioLeaks(with_({ [model]: `${line}\n${source(model)}` }));
    expect(leaks("import App from '../App';")).toEqual([`${model} -> src/App.tsx`]);
    expect(leaks("import { x } from '../utils/fieldRequirements';")).toEqual([
      `${model} -> src/utils/fieldRequirements.ts`,
    ]);
    expect(leaks("import '../App.css';")).toEqual([`${model} -> src/App.css`]);
    expect(leaks("import x from '../components';")).toEqual([`${model} -> src/components`]);
    expect(leaks("import x from '/src/nothing/there';")).toEqual([`${model} -> src/nothing/there`]);
    // In a component as in a module that only checks data.
    const component = 'src/studio/ReviewHeading.tsx';
    const classic = "import { apiFetch } from '../services/api';";
    expect(studioLeaks(with_({ [component]: `${classic}\n${source(component)}` }))).toEqual([
      `${component} -> src/services/api.ts`,
    ]);
    // A pattern is an import of every file it matches, the allowed one aside.
    const all = leaks("const all = import.meta.glob('../services/*.ts');");
    expect(all).toContain(`${model} -> src/services/api.ts`);
    expect(all.length).toBeGreaterThan(1);
    expect(all.filter((leak) => !leak.startsWith(`${model} -> src/services/`))).toEqual([]);
    expect(all).not.toContain(`${model} -> ${STUDIO_MAY_IMPORT[0]}`);
    expect(leaks("const all = import.meta.glob('../**/ap?.{ts,tsx}');")).toEqual([
      `${model} -> src/services/api.ts`,
    ]);
    // One that matches nothing is judged by where it points.
    expect(leaks("const all = import.meta.glob('../nothing/*.ts');")).toEqual([
      `${model} -> src/nothing/*.ts`,
    ]);
    // A pattern inside Studio, and one that only leaves files out, are not leaks.
    expect(leaks("const all = import.meta.glob(['./*.ts', '!../services/api.ts']);")).toEqual([]);
    expect(leaks("const all = import.meta.glob('./nothing/*.ts');")).toEqual([]);
  });

  it('reports shared code that imports an editor, a package or the network', () => {
    const shared = 'src/shared/locale.ts';
    const leaks = (line: string) => sharedLeaks(with_({ [shared]: `${line}\n${source(shared)}` }));
    expect(leaks("import { request } from '../studio/http';")).toEqual([`${shared} -> ${HTTP}`]);
    expect(leaks("import type { Draft } from '../studio/types';")).toEqual([
      `${shared} -> src/studio/types.ts`,
    ]);
    expect(leaks("import { apiFetch } from '../services/api';")).toEqual([
      `${shared} -> src/services/api.ts`,
    ]);
    expect(leaks("const x = import('zod');")).toEqual([`${shared} -> zod`]);
    const calls = with_({ [shared]: `fetch('/x');\n${source(shared)}` });
    expect(strayGlobals(calls, NETWORK_GLOBALS, SEND, inShared)).toEqual([`${shared} uses fetch`]);
    const used = with_({
      'src/studio/modelSize.ts': `import '../shared/http';\n${source('src/studio/modelSize.ts')}`,
    });
    expect(unlistedReach(used, SEND, MAY_REACH_SEND)).toContain(
      `src/studio/modelSize.ts -> ${SEND}`
    );
  });

  it('reports a new package in Studio', () => {
    const model = 'src/studio/modelSize.ts';
    const found = (line: string) => studioPackages(with_({ [model]: `${line}\n${source(model)}` }));
    expect(found("import axios from 'axios';")).toEqual([`${model} -> axios`]);
    expect(found("import { z } from 'zod/v4';")).toEqual([`${model} -> zod`]);
    expect(found("import x from '@scope/name/deep';")).toEqual([`${model} -> @scope/name`]);
    expect(found("const x = import('localforage');")).toEqual([`${model} -> localforage`]);
    expect(found("import { useMemo } from 'react';")).toEqual([]);
    const component = 'src/studio/ReviewHeading.tsx';
    const added = "import clsx from 'clsx';";
    expect(studioPackages(with_({ [component]: `${added}\n${source(component)}` }))).toEqual([
      `${component} -> clsx`,
    ]);
  });

  it('reports a classic module that imports Studio', () => {
    const api = 'src/services/api.ts';
    const reached = (line: string) =>
      classicReachesStudio(with_({ [api]: `${line}\n${source(api)}` }));
    expect(reached("import { request } from '../studio/http';")).toEqual([`${api} -> ${HTTP}`]);
    expect(reached("import type { Draft } from '@/studio/types';")).toEqual([
      `${api} -> src/studio/types.ts`,
    ]);
    expect(reached("const studio = import('../studio/Studio');")).toEqual([
      `${api} -> ${ENTRY.to}`,
    ]);
    const all = reached("const studio = import.meta.glob('../studio/*.ts');");
    expect(all).toContain(`${api} -> ${HTTP}`);
    expect(all.length).toBeGreaterThan(40);
    expect(all.filter((found) => !found.startsWith(`${api} -> ${STUDIO}`))).toEqual([]);
    // A pattern over the whole tree reaches Studio as well.
    expect(reached("const studio = import.meta.glob('../**/htt?.ts');")).toEqual([
      `${api} -> ${HTTP}`,
    ]);
    expect(reached("const studio = import.meta.glob('../studio/nothing/*.ts');")).toEqual([
      `${api} -> src/studio/nothing/*.ts`,
    ]);
    expect(reached("const studio = import.meta.glob('/src/studio/http.ts');")).toEqual([
      `${api} -> ${HTTP}`,
    ]);
    expect(reached("const worker = new URL('../studio/http.ts', import.meta.url);")).toEqual([
      `${api} -> ${HTTP}`,
    ]);
    // The entry point may load the Studio component and nothing else of it.
    const entry = `import { request } from './studio/http';\n${source(ENTRY.from)}`;
    expect(classicReachesStudio(with_({ [ENTRY.from]: entry }))).toEqual([
      `${ENTRY.from} -> ${HTTP}`,
    ]);
  });

  it('reports an import in the backend address module', () => {
    const path = STUDIO_MAY_IMPORT[0];
    const changed = `import { ApiError } from './api';\n${source(path)}`;
    expect(importsOf(path, changed)).toHaveLength(1);
    // And the circle this would close with the client that re-exports it.
    expect(cycles(graphOf(with_({ [path]: changed })))).toEqual([
      ['src/services/api.ts', 'src/services/apiBase.ts'],
    ]);
  });

  it('reports a module that validates and now reaches the network or storage', () => {
    const model = 'src/studio/modelSize.ts';
    const direct = with_({
      [model]: `import { request } from './http';\n${source(model)}`,
    });
    expect(unlistedReach(direct, HTTP, MAY_REACH_NETWORK)).toContain(`${model} -> ${HTTP}`);

    // Through a module in between, which is how it usually happens.
    const helper = 'src/studio/webAddress.ts';
    const indirect = with_({
      [helper]: `import './storage';\n${source(helper)}`,
    });
    const found = unlistedReach(indirect, STORAGE, MAY_REACH_STORAGE);
    expect(found).toContain(`${helper} -> ${STORAGE}`);
    expect(found.some((chain) => chain.split(' -> ').length > 2)).toBe(true);

    // Through a module with another extension, named as the compiled file is named.
    const other = 'src/studio/sends.mts';
    const renamed = with_({
      [other]: "export { request } from './http';\n",
      [model]: `import { request } from './sends.mjs';\n${source(model)}`,
    });
    const through = unlistedReach(renamed, HTTP, MAY_REACH_NETWORK);
    expect(through).toContain(`${model} -> ${other} -> ${HTTP}`);
    expect(through).toContain(`${other} -> ${HTTP}`);
    // Through a pattern that matches the network module among others.
    const pattern = with_({
      [model]: `const all = import.meta.glob('./h*.ts', { eager: true });\n${source(model)}`,
    });
    expect(unlistedReach(pattern, HTTP, MAY_REACH_NETWORK)).toContain(`${model} -> ${HTTP}`);
  });

  it('reports a listed module that no longer needs its listing', () => {
    expect(staleListing(real, HTTP, [...MAY_REACH_NETWORK, 'src/studio/modelSize.ts'])).toEqual([
      'src/studio/modelSize.ts',
    ]);
  });

  it('reports a network call or storage access outside the module that owns it', () => {
    const model = 'src/studio/modelSize.ts';
    const stray = (line: string, globals: string[], owner: string) =>
      strayGlobals(with_({ [model]: `${source(model)}\n${line}\n` }), globals, owner);
    const network = [
      ["export const load = () => fetch('/x');", 'fetch'],
      ["export const load = () => window.fetch('/x');", 'fetch'],
      ["export const load = () => globalThis['fetch']('/x');", 'fetch'],
      ['export const send = fetch;', 'fetch'],
      ["export const socket = () => new WebSocket('wss://x');", 'WebSocket'],
      ['export const xhr = () => new XMLHttpRequest();', 'XMLHttpRequest'],
      ["export const ping = () => navigator.sendBeacon('/x');", 'navigator.sendBeacon'],
      ["export const ping = () => window.navigator.sendBeacon('/x');", 'navigator.sendBeacon'],
      ["export const load = () => (globalThis as any).fetch('/x');", 'fetch'],
      ["export const load = () => (<any>window).fetch('/x');", 'fetch'],
      ["export const load = () => (window satisfies object)!['fetch']('/x');", 'fetch'],
      ["export const load = () => (fetch as typeof fetch)('/x');", 'fetch'],
      ["const { fetch: send } = window;\nexport const load = () => send('/x');", 'fetch'],
      [
        'export const ping = () => {\n  const { sendBeacon } = navigator;\n};',
        'navigator.sendBeacon',
      ],
      ["export const load = () => self.fetch('/x');", 'fetch'],
      ["export const events = () => new EventSource('/x');", 'EventSource'],
      ["export const stream = () => new WebTransport('https://x');", 'WebTransport'],
      ['export const peer = () => new RTCPeerConnection();', 'RTCPeerConnection'],
      [
        "export const offline = () => navigator.serviceWorker.register('/x.js');",
        'navigator.serviceWorker',
      ],
      ["export const more = () => importScripts('/x.js');", 'importScripts'],
      ["export const work = () => new Worker('/x.js');", 'Worker'],
      ["export const shared = () => new SharedWorker('/x.js');", 'SharedWorker'],
      ["export const pixel = () => {\n  new Image().src = '/x';\n};", 'Image'],
      ["export const pick = (from: any) => from[fetch('/x') as any];", 'fetch'],
    ];
    for (const [line, name] of network)
      expect(stray(line, NETWORK_GLOBALS, HTTP), line).toEqual([`${model} uses ${name}`]);
    const storage = [
      ["export const read = () => localStorage.getItem('x');", 'localStorage'],
      ["export const read = () => window.sessionStorage.getItem('x');", 'sessionStorage'],
      ["export const open = () => indexedDB.open('x');", 'indexedDB'],
      ['export const has = typeof indexedDB;', 'indexedDB'],
      ['export const read = () => document.cookie;', 'document.cookie'],
      ['export const quota = () => navigator.storage.estimate();', 'navigator.storage'],
      [
        "const { 'localStorage': store } = globalThis as any;\nexport const s = store;",
        'localStorage',
      ],
      ['export const read = () => {\n  const { cookie } = window.document;\n};', 'document.cookie'],
      ["export const kept = () => caches.open('x');", 'caches'],
      ["export const read = () => cookieStore.get('x');", 'cookieStore'],
    ];
    for (const [line, name] of storage)
      expect(stray(line, STORAGE_GLOBALS, STORAGE), line).toEqual([`${model} uses ${name}`]);
    // In a component as in a module that only checks data.
    const component = 'src/studio/ReviewHeading.tsx';
    const within = (line: string, globals: string[], owner: string) =>
      strayGlobals(with_({ [component]: `${source(component)}\n${line}\n` }), globals, owner);
    expect(within(network[0][0], NETWORK_GLOBALS, HTTP)).toEqual([`${component} uses fetch`]);
    expect(within(storage[0][0], STORAGE_GLOBALS, STORAGE)).toEqual([
      `${component} uses localStorage`,
    ]);
    // No name is on either list without a line here that it reports.
    const shown = (cases: string[][]) => [...new Set(cases.map(([, name]) => name))].sort();
    expect(shown(network)).toEqual([...NETWORK_GLOBALS].sort());
    expect(shown(storage)).toEqual([...STORAGE_GLOBALS].sort());
  });
});

describe('what the scan does not report', () => {
  const scan = (text: string, globals = NETWORK_GLOBALS) => globalsUsed('x.ts', text, globals);

  it('is a name in a comment, a string, a property, a key, a type or a local', () => {
    expect(scan("// fetch('/x')\nexport const a = 'fetch';")).toEqual([]);
    expect(scan('export const a = (options: { fetch: number }) => options.fetch;')).toEqual([]);
    expect(scan('export const a = { fetch: 1, WebSocket: 2 };')).toEqual([]);
    expect(scan('export type A = typeof fetch extends never ? WebSocket : EventSource;')).toEqual(
      []
    );
    expect(scan('export const a = (fetch: () => void) => fetch();')).toEqual([]);
    expect(scan("import { fetch } from './mine';\nexport const a = fetch();")).toEqual([]);
  });

  it('is the name of a key, a method, a field or an attribute, while its value is reported', () => {
    expect(scan('export interface A { fetch: number }')).toEqual([]);
    expect(scan('export const a = { fetch() { return 1; } };')).toEqual([]);
    expect(scan('export class A { fetch() { return 1; } }')).toEqual([]);
    expect(scan('export class A { fetch = 1; }')).toEqual([]);
    expect(
      scan(
        'export const a = (o: { fetch: number }) => { const { fetch: mine } = o; return mine; };'
      )
    ).toEqual([]);
    expect(globalsUsed('x.tsx', 'export const a = <Thing fetch={1} />;', NETWORK_GLOBALS)).toEqual(
      []
    );

    expect(scan('export const a = { send: fetch };')).toEqual(['fetch']);
    expect(scan('export class A { send = fetch; }')).toEqual(['fetch']);
    expect(scan('export const a = (o = { fetch }) => o;')).toEqual(['fetch']);
    expect(
      globalsUsed('x.tsx', 'export const a = <Thing send={fetch} />;', NETWORK_GLOBALS)
    ).toEqual(['fetch']);
  });

  it('is a global reached under another name, which is a limit of the scan', () => {
    expect(scan("const w = window;\nexport const a = () => w.fetch('/x');")).toEqual([]);
    expect(scan("export const a = () => window['fe' + 'tch']('/x');")).toEqual([]);
    expect(scan("export const a = () => Reflect.get(globalThis, 'fetch')('/x');")).toEqual([]);
    expect(scan("export const a = () => top.fetch('/x');")).toEqual([]);
    expect(scan('const { fetch: send } = window.top;\nexport const a = send;')).toEqual([]);
  });

  it('is a global in a file that gives the same name to something of its own, also a limit', () => {
    // A declared name counts for the whole file, not for its own scope.
    const text =
      "export const a = (fetch: () => void) => fetch();\nexport const b = () => fetch('/x');";
    expect(scan(text)).toEqual([]);
    expect(scan("export const b = () => fetch('/x');")).toEqual(['fetch']);
  });

  it('is a request sent without one of the listed names, which is a limit of the scan', () => {
    const image = "const image = document.createElement('img');\nimage.src = '/x';";
    expect(scan(image)).toEqual([]);
    expect(scan("export const a = () => window.open('/x');")).toEqual([]);
    expect(scan("export const a = () => location.assign('/x');")).toEqual([]);
  });

  it('is an import whose specifier is computed, which is a limit of the scan', () => {
    expect(importsOf('x.ts', "const name = './http';\nexport const a = import(name);")).toEqual([]);
    expect(
      importsOf('x.ts', "const name = './*.ts';\nexport const a = import.meta.glob(name);")
    ).toEqual([]);
    expect(importsOf('x.ts', 'export const a = import.meta.glob();')).toEqual([]);
    // A pattern with a set of characters is read as the path it spells, which names no file.
    const api = 'src/services/api.ts';
    expect(matching(real, api, '../studio/htt?.ts', ALIASES)).toEqual([HTTP]);
    expect(matching(real, api, '../studio/htt[p].ts', ALIASES)).toEqual([]);
    expect(matching(real, api, '../studio/@(http).ts', ALIASES)).toEqual([]);
    const wide = `const studio = import.meta.glob('../[s]tudio/*.ts');\n${source(api)}`;
    expect(classicReachesStudio(with_({ [api]: wide }))).toEqual([]);
    expect(importsOf('x.ts', "export const a = other.glob('./*.ts');")).toEqual([]);
    expect(importsOf('x.ts', "export const a = module.require('./http');")).toEqual([]);
  });
});

describe('scanning a file again', () => {
  const text = "export const a = () => fetch('/x');\nexport const b = () => indexedDB.open('x');";

  it('answers for the names asked for, not for those of an earlier scan', () => {
    expect(globalsUsed('x.ts', text, NETWORK_GLOBALS)).toEqual(['fetch']);
    expect(globalsUsed('x.ts', text, STORAGE_GLOBALS)).toEqual(['indexedDB']);
    expect(globalsUsed('x.ts', text, ['fetch', 'indexedDB'])).toEqual(['fetch', 'indexedDB']);
    expect(globalsUsed('x.ts', text, NETWORK_GLOBALS)).toEqual(['fetch']);
  });

  it('answers for the text and the path given, not for an earlier one', () => {
    expect(globalsUsed('y.ts', 'export const a = 1;', NETWORK_GLOBALS)).toEqual([]);
    expect(globalsUsed('y.ts', 'export const a = fetch;', NETWORK_GLOBALS)).toEqual(['fetch']);
    const generic = 'export const a = <T,>(value: T) => fetch;';
    expect(globalsUsed('z.ts', generic, NETWORK_GLOBALS)).toEqual(['fetch']);
    expect(globalsUsed('z.tsx', generic, NETWORK_GLOBALS)).toEqual(['fetch']);
    const cast = 'export const a = <string>(fetch as unknown);';
    expect(globalsUsed('z.ts', cast, NETWORK_GLOBALS)).toEqual(['fetch']);
    expect(globalsUsed('z.tsx', cast, NETWORK_GLOBALS)).toEqual([]);
  });

  it('hands out a list that a caller may change', () => {
    globalsUsed('x.ts', text, NETWORK_GLOBALS).push('changed');
    expect(globalsUsed('x.ts', text, NETWORK_GLOBALS)).toEqual(['fetch']);
  });
});

describe('reading imports', () => {
  it('finds every form and tells erased imports from the others', () => {
    const text = [
      "import a from './a';",
      "import * as b from './b';",
      "import { c } from './c';",
      "import type { D } from './d';",
      "import { type E } from './e';",
      "import { type F, g } from './f';",
      "import './h.css';",
      "export * from './i';",
      "export * as j from './j';",
      "export { k } from './k';",
      "export type { L } from './l';",
      "export { type M } from './m';",
      "const n = import('./n');",
      "const o = require('./o');",
      "import p = require('./p');",
      "type Q = import('./q').Q;",
      "// import r from './r';",
      'const s = "import t from \'./t\'";',
    ].join('\n');
    expect(
      importsOf('x.ts', text).map((found) => [found.specifier, found.kind, found.typeOnly])
    ).toEqual([
      ['./a', 'import', false],
      ['./b', 'import', false],
      ['./c', 'import', false],
      ['./d', 'import', true],
      ['./e', 'import', true],
      ['./f', 'import', false],
      ['./h.css', 'import', false],
      ['./i', 'export', false],
      ['./j', 'export', false],
      ['./k', 'export', false],
      ['./l', 'export', true],
      ['./m', 'export', true],
      ['./n', 'dynamic', false],
      ['./o', 'require', false],
      ['./p', 'require', false],
      ['./q', 'import', true],
    ]);
  });

  it('hands out entries that a caller may change', () => {
    const text = "import { a } from './a';";
    const first = importsOf('x.ts', text);
    first[0].specifier = './changed';
    first.push(first[0]);
    expect(importsOf('x.ts', text)).toEqual([
      { specifier: './a', kind: 'import', typeOnly: false },
    ]);
  });

  it('reads an import inside JSX and inside a function', () => {
    const text = "export const A = () => <div onClick={() => import('./late')} />;";
    expect(importsOf('x.tsx', text)).toEqual([
      { specifier: './late', kind: 'dynamic', typeOnly: false },
    ]);
  });

  it('reads a .jsx file as JSX, where the same text means something else', () => {
    // As JSX the first import is text between two tags. As TypeScript it is a call.
    const text = "const view = <a>text import('./words') {require('./code')}</a>;";
    const code = [{ specifier: './code', kind: 'require', typeOnly: false }];
    expect(importsOf('x.jsx', text)).toEqual(code);
    expect(importsOf('x.tsx', text)).toEqual(code);
    expect(importsOf('x.ts', text).map((entry) => entry.specifier)).toContain('./words');
    expect(globalsUsed('x.jsx', 'const view = <a>fetch {fetch}</a>;', ['fetch'])).toEqual([
      'fetch',
    ]);
    expect(globalsUsed('x.jsx', 'const view = <a>fetch</a>;', ['fetch'])).toEqual([]);
  });

  it('reads an import below the top of a file however it is written', () => {
    const inside = (line: string) =>
      importsOf('x.ts', `export function late() {\n  if (true) {\n    ${line}\n  }\n}`).map(
        (found) => [found.specifier, found.kind, found.typeOnly]
      );
    expect(inside("return import('./a');")).toEqual([['./a', 'dynamic', false]]);
    expect(inside("return import ('./a');")).toEqual([['./a', 'dynamic', false]]);
    expect(inside("return import\n('./a');")).toEqual([['./a', 'dynamic', false]]);
    expect(inside("return import/* later */('./a');")).toEqual([['./a', 'dynamic', false]]);
    expect(inside("return import /* later */ ('./a');")).toEqual([['./a', 'dynamic', false]]);
    expect(inside('return import(`./a`);')).toEqual([['./a', 'dynamic', false]]);
    expect(inside("return require('./a');")).toEqual([['./a', 'require', false]]);
    expect(inside("return require /* later */ ('./a');")).toEqual([['./a', 'require', false]]);
    // The word spelled with an escape is the same word.
    expect(inside("return r\\u0065quire('./a');")).toEqual([['./a', 'require', false]]);
    expect(readsEveryNode("export const a = () => r\\u0065quire('./a');")).toBe(true);
    expect(inside("return import.meta.glob('./a/*.ts');")).toEqual([['./a/*.ts', 'glob', false]]);
    expect(inside("return import.meta.glob(['./a/*.ts', '!./a/b.ts', './c.ts']);")).toEqual([
      ['./a/*.ts', 'glob', false],
      ['./c.ts', 'glob', false],
    ]);
    expect(inside("return new URL('./a.ts', import.meta.url);")).toEqual([
      ['./a.ts', 'dynamic', false],
    ]);
    expect(inside("const a: import('./a').A = null as never;")).toEqual([['./a', 'import', true]]);
    // An address that is not the file's own is not an import.
    expect(inside("return new URL('./a.ts', location.href);")).toEqual([]);
    expect(inside("return new Other('./a.ts', import.meta.url);")).toEqual([]);
    expect(inside("return new URL('./a.ts', import.meta.env);")).toEqual([]);
  });

  it('reads a statement in a declared module, which is not the top of the file', () => {
    const text = "declare module 'x' {\n  import a from './a';\n  export { b } from './b';\n}";
    expect(readsEveryNode(text)).toBe(false);
    expect(importsOf('x.ts', text).map((found) => found.specifier)).toEqual(['./a', './b']);
  });

  it('reads the same from the statements alone as from every node, for every file the rules read', () => {
    // Most files are read by their statements alone. Both ways must agree on
    // each file of the tree, and each way must have files to agree on.
    const ways = { statements: 0, everyNode: 0 };
    for (const [path, text] of real) {
      // The files the rules read. They are parsed already, so this costs one walk each.
      if (!production(path)) continue;
      expect(importsOf(path, text), path).toEqual(importsFromEveryNode(path, text));
      ways[readsEveryNode(text) ? 'everyNode' : 'statements'] += 1;
    }
    expect(ways.statements).toBeGreaterThan(100);
    expect(ways.everyNode).toBeGreaterThan(5);
    // Without the short way the answer is the same, so the short way alone must be shown to act.
    const nested = "export const a = () => import('./a');";
    expect(readsEveryNode(nested)).toBe(true);
    expect(readsEveryNode("import a from './a';\nexport { b } from './b';")).toBe(false);
    expect(
      readsEveryNode(
        "import a from './a';\nimport type { B } from './b';\nimport * as c from './c';\nimport './d';\nimport {\n  e,\n} from './e';"
      )
    ).toBe(false);
    expect(readsEveryNode('export const a = "an import (of sorts)";')).toBe(true);
  });

  it('reads only the files asked for, while the others can still be imported', () => {
    const project: Project = new Map([
      ['src/a.ts', "import './b.test';"],
      ['src/b.test.ts', "import './a';"],
    ]);
    const pairs = (edges: { from: string; to: string | null }[]) =>
      edges.map((edge) => [edge.from, edge.to]);
    expect(pairs(edgesOf(project))).toEqual([
      ['src/a.ts', 'src/b.test.ts'],
      ['src/b.test.ts', 'src/a.ts'],
    ]);
    expect(pairs(edgesOf(project, {}, production))).toEqual([['src/a.ts', 'src/b.test.ts']]);
  });

  it('reads a pattern as an import of every file it matches', () => {
    const project: Project = new Map(
      [
        'src/main.ts',
        'src/a.ts',
        'src/b.tsx',
        'src/dir/c.ts',
        'src/dir/c.test.ts',
        'src/dir/cxts',
        'src/dir/deep/d.ts',
        'lib/src/a.ts',
      ].map((path) => [path, ''])
    );
    const from = 'src/main.ts';
    const found = (pattern: string) => matching(project, from, pattern, ALIASES);
    // One star stays in its folder, and the file that holds the pattern is not among its matches.
    expect(found('./*.ts')).toEqual(['src/a.ts']);
    expect(found('./*.{ts,tsx}')).toEqual(['src/a.ts', 'src/b.tsx']);
    expect(found('./**/*.ts')).toEqual([
      'src/a.ts',
      'src/dir/c.ts',
      'src/dir/c.test.ts',
      'src/dir/deep/d.ts',
    ]);
    expect(found('./dir/**')).toEqual([
      'src/dir/c.ts',
      'src/dir/c.test.ts',
      'src/dir/cxts',
      'src/dir/deep/d.ts',
    ]);
    expect(found('./**/a.ts')).toEqual(['src/a.ts']);
    expect(found('./dir/?.ts')).toEqual(['src/dir/c.ts']);
    expect(found('./dir/c?ts')).toEqual(['src/dir/c.ts', 'src/dir/cxts']);
    // A dot is a dot, and a pattern is a whole path.
    expect(found('./dir/c.ts')).toEqual(['src/dir/c.ts']);
    expect(found('./dir/c')).toEqual([]);
    expect(found('./a.ts')).toEqual(['src/a.ts']);
    expect(found('@/dir/*.ts')).toEqual(['src/dir/c.ts', 'src/dir/c.test.ts']);
    expect(found('/src/dir/deep/*')).toEqual(['src/dir/deep/d.ts']);
    expect(found('../src/a.ts')).toEqual(['src/a.ts']);
    expect(found('./main.ts')).toEqual([]);
    expect(found('react/*.ts')).toEqual([]);
    expect(found('./{a,b.ts')).toEqual([]);

    const edges = (text: string) =>
      edgesOf(new Map([...project, [from, text]])).map((edge) => [edge.kind, edge.to]);
    expect(edges("import.meta.glob(['./*.ts', './dir/deep/*.ts']);")).toEqual([
      ['glob', 'src/a.ts'],
      ['glob', 'src/dir/deep/d.ts'],
    ]);
    // Nothing matched: one edge that names no file. A file named in full is not a pattern.
    expect(edges("import.meta.glob('./none/*.ts');")).toEqual([['glob', null]]);
    expect(edges("import.meta.glob('./main.ts');")).toEqual([['glob', null]]);
    expect(edges("import('./a');")).toEqual([['dynamic', 'src/a.ts']]);
    // In the graph a pattern is an import like any other.
    const graph = runtimeGraph(
      edgesOf(new Map([...project, [from, "import.meta.glob('./d*/*.ts');"]]))
    );
    expect([...(graph.get(from) ?? [])]).toEqual(['src/dir/c.ts', 'src/dir/c.test.ts']);
  });

  it('resolves relative paths, the alias, extensions and folders', () => {
    const project: Project = new Map(
      [
        'src/a.ts',
        'src/b.tsx',
        'src/dir/index.ts',
        'src/dir/c.ts',
        'src/e.js',
        'src/view/index.tsx',
        'src/f.mjs',
        'src/g.jsx',
        'src/h.mts',
        'src/i.cts',
        'src/lib/index.js',
        'src/j.cjs',
      ].map((path) => [path, ''])
    );
    const to = (from: string, specifier: string) => resolve(project, from, specifier, ALIASES);
    expect(to('src/dir/c.ts', '../a')).toBe('src/a.ts');
    expect(to('src/dir/c.ts', '../a.ts')).toBe('src/a.ts');
    expect(to('src/dir/c.ts', '../a.js')).toBe('src/a.ts');
    expect(to('src/a.ts', './b')).toBe('src/b.tsx');
    expect(to('src/a.ts', './b.js')).toBe('src/b.tsx');
    expect(to('src/a.ts', './dir')).toBe('src/dir/index.ts');
    expect(to('src/a.ts', './dir/')).toBe('src/dir/index.ts');
    expect(to('src/a.ts', './dir/c')).toBe('src/dir/c.ts');
    expect(to('src/dir/c.ts', '@/a')).toBe('src/a.ts');
    expect(to('src/dir/c.ts', '@/dir')).toBe('src/dir/index.ts');
    expect(to('src/a.ts', './e')).toBe('src/e.js');
    expect(to('src/a.ts', './view')).toBe('src/view/index.tsx');
    expect(to('src/a.ts', './f')).toBe('src/f.mjs');
    expect(to('src/a.ts', './g')).toBe('src/g.jsx');
    expect(to('src/a.ts', './h')).toBe('src/h.mts');
    expect(to('src/a.ts', './i')).toBe('src/i.cts');
    expect(to('src/a.ts', './j')).toBe('src/j.cjs');
    expect(to('src/a.ts', './lib')).toBe('src/lib/index.js');
    // The name of the compiled file names the source, each extension its own.
    expect(to('src/a.ts', './h.mjs')).toBe('src/h.mts');
    expect(to('src/a.ts', './i.cjs')).toBe('src/i.cts');
    expect(to('src/a.ts', './b.jsx')).toBe('src/b.tsx');
    expect(to('src/a.ts', './f.mjs')).toBe('src/f.mjs');
    expect(to('src/a.ts', './a.mjs')).toBeNull();
    expect(to('src/a.ts', './a.cjs')).toBeNull();
    expect(to('src/a.ts', './a.jsx')).toBeNull();
    expect(to('src/a.ts', './h.cjs')).toBeNull();
    expect(to('src/a.ts', '/src/a')).toBe('src/a.ts');
    expect(to('src/a.ts', './a?raw')).toBe('src/a.ts');
    expect(to('src/a.ts', './missing')).toBeNull();
    expect(to('src/a.ts', './style.css')).toBeNull();
    expect(to('src/a.ts', 'react')).toBeNull();
    expect(to('src/a.ts', '@scope/name')).toBeNull();
  });
});

describe('finding circles', () => {
  const project = (files: Record<string, string>): Project => new Map(Object.entries(files));
  const found = (files: Record<string, string>) => cycles(graphOf(project(files)));

  it('finds two modules that import each other', () => {
    expect(found({ 'src/a.ts': "import './b';", 'src/b.ts': "import './a';" })).toEqual([
      ['src/a.ts', 'src/b.ts'],
    ]);
  });

  it('finds a circle of three behind a barrel, an alias and a lazy import', () => {
    expect(
      found({
        'src/a.ts': "export * from './b';",
        'src/b.ts': "import { c } from '@/c';",
        'src/c.ts': "export const c = () => import('./a');",
        'src/d.ts': "import './a';",
      })
    ).toEqual([['src/a.ts', 'src/b.ts', 'src/c.ts']]);
  });

  it('finds a module that imports itself and two separate circles', () => {
    expect(
      found({
        'src/a.ts': "import './a';",
        'src/b.ts': "import './c';",
        'src/c.ts': "import './b';",
        'src/d.ts': "import './e';",
        'src/e.ts': '',
      })
    ).toEqual([['src/a.ts'], ['src/b.ts', 'src/c.ts']]);
  });

  it('does not take a type-only import or a test for part of a circle', () => {
    expect(
      found({
        'src/a.ts': "import type { B } from './b';",
        'src/b.ts': "import { a } from './a';",
        'src/c.ts': "import './c.test';",
        'src/c.test.ts': "import './c';",
      })
    ).toEqual([]);
  });

  it('follows a long chain without running out of stack', () => {
    const files: Record<string, string> = {};
    for (let i = 0; i < 5000; i += 1) files[`src/m${i}.ts`] = `import './m${(i + 1) % 5000}';`;
    const circles = found(files);
    expect(circles).toHaveLength(1);
    expect(circles[0]).toHaveLength(5000);
  });
});

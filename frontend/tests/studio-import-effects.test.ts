// SPDX-License-Identifier: MPL-2.0
// @vitest-environment node
/**
 * Importing a Supplier Studio module does nothing in the browser.
 *
 * Every module is loaded here with the network, browser storage, the page,
 * timers and listeners replaced by recorders. A module may use any of them
 * when its functions are called. None may do so merely by being imported:
 * the catalogue, the checks and the model code are loaded by tests, by the
 * editor before a workspace is open and by each other.
 *
 * This runs the modules, so unlike `studio-dependencies.test.ts` it also sees
 * a global reached under another name. It sees only what happens during the
 * import, in this order of loading, under Node.
 */
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import 'react';
import 'react/jsx-runtime';
import 'react/jsx-dev-runtime';

const studio = import.meta.glob(['../src/studio/**/*.{ts,tsx,mts,cts}', '!**/*.test.*']);
const examples = import.meta.glob('./importEffects/*.ts');

/** What a module did while it was being imported. */
let seen: string[] = [];

const REPLACED = [
  'fetch',
  'XMLHttpRequest',
  'WebSocket',
  'EventSource',
  'WebTransport',
  'RTCPeerConnection',
  'BroadcastChannel',
  'Worker',
  'SharedWorker',
  'Image',
  'localStorage',
  'sessionStorage',
  'indexedDB',
  'caches',
  'cookieStore',
  'window',
  'document',
  'navigator',
  'location',
  'history',
  'setTimeout',
  'setInterval',
  'requestAnimationFrame',
  'addEventListener',
  'onmessage',
  'onstorage',
  'ononline',
  'onoffline',
  'onbeforeunload',
] as const;
const original = new Map<string, PropertyDescriptor | undefined>();
const CALLED = ['fetch', 'setTimeout', 'setInterval', 'requestAnimationFrame', 'addEventListener'];
const BUILT = [
  'XMLHttpRequest',
  'WebSocket',
  'EventSource',
  'WebTransport',
  'RTCPeerConnection',
  'BroadcastChannel',
  'Worker',
  'SharedWorker',
  'Image',
];
const ASSIGNED = ['onmessage', 'onstorage', 'ononline', 'onoffline', 'onbeforeunload'];

/** An object that records every read of it, however deep. */
function recorder(name: string): object {
  return new Proxy(function () {}, {
    get: (_target, key) => {
      if (typeof key === 'symbol') return undefined;
      seen.push(`${name}.${key}`);
      return recorder(`${name}.${key}`);
    },
    set: (_target, key) => {
      seen.push(`${name}.${String(key)} =`);
      return true;
    },
    apply: () => {
      seen.push(`${name}()`);
      return recorder(`${name}()`);
    },
    construct: () => {
      seen.push(`new ${name}`);
      return recorder(`new ${name}`);
    },
  });
}

beforeAll(() => {
  for (const name of REPLACED) {
    original.set(name, Object.getOwnPropertyDescriptor(globalThis, name));
    if (CALLED.includes(name)) {
      // A function is recorded when it is called. The test runner keeps its own timers.
      Object.defineProperty(globalThis, name, {
        configurable: true,
        writable: true,
        value: () => {
          seen.push(`${name}()`);
          return 0;
        },
      });
      continue;
    }
    if (ASSIGNED.includes(name)) {
      // A handler is recorded when one is assigned, which starts listening without a call.
      Object.defineProperty(globalThis, name, {
        configurable: true,
        get: () => null,
        set: () => {
          seen.push(`${name} =`);
        },
      });
      continue;
    }
    Object.defineProperty(globalThis, name, {
      configurable: true,
      get: () => {
        // A class is recorded when it is built, an object when it is read at all.
        if (!BUILT.includes(name)) seen.push(name);
        return recorder(name);
      },
    });
  }
});

afterAll(() => {
  for (const [name, descriptor] of original) {
    if (descriptor) Object.defineProperty(globalThis, name, descriptor);
    else delete (globalThis as Record<string, unknown>)[name];
  }
});

beforeEach(() => {
  vi.resetModules();
  seen = [];
});

async function effectsOf(load: () => Promise<unknown>): Promise<string[]> {
  seen = [];
  await load();
  return [...seen];
}

describe('importing a Studio module', () => {
  const paths = Object.keys(studio).sort();

  it('covers the whole folder', () => {
    expect(paths.length).toBeGreaterThan(90);
    for (const name of ['http.ts', 'storage.ts', 'Studio.tsx', 'model.ts', 'libraryIndex.ts'])
      expect(paths, name).toContain(`../src/studio/${name}`);
    expect(paths.filter((path) => path.includes('.test.'))).toEqual([]);
  });

  it.each(paths)('%s does nothing in the browser', async (path) => {
    // Each module is loaded afresh, with everything it imports.
    expect(await effectsOf(studio[path])).toEqual([]);
  });
});

describe('the recorders', () => {
  const example = (name: string) => effectsOf(examples[`./importEffects/${name}.ts`]);

  it('see a network call made on import', async () => {
    expect(await example('callsFetch')).toEqual(['fetch()']);
  });

  it('see storage read on import, behind a guard too', async () => {
    expect(await example('readsStorage')).toEqual([
      'localStorage',
      'localStorage',
      'localStorage.getItem',
      'localStorage.getItem()',
    ]);
    expect(await example('opensDatabase')).toEqual([
      'indexedDB',
      'indexedDB.open',
      'indexedDB.open()',
    ]);
  });

  it('see the page read and a listener or timer started on import', async () => {
    expect(await example('readsPage')).toEqual(['document', 'document.title']);
    expect(await example('listens')).toEqual([
      'window',
      'window',
      'window.addEventListener',
      'window.addEventListener()',
    ]);
    expect(await example('startsTimer')).toEqual(['setInterval()']);
    expect(await example('readsAddress')).toEqual(['location', 'location', 'location.pathname']);
    expect(await example('assignsListener')).toEqual(['onmessage =']);
  });

  it('see each object that is built, each function that is called and each handler that is set', async () => {
    expect(await example('buildsEach')).toEqual(BUILT.map((name) => `new ${name}`));
    expect(await example('callsEach')).toEqual([
      'setTimeout()',
      'requestAnimationFrame()',
      'addEventListener()',
    ]);
    expect(await example('readsEach')).toEqual([
      'sessionStorage',
      'caches',
      'cookieStore',
      'history',
    ]);
    expect(await example('assignsEach')).toEqual([
      'onstorage =',
      'ononline =',
      'onoffline =',
      'onbeforeunload =',
    ]);
  });

  it('have an example for every name they replace', async () => {
    // A name on the list that no example makes them record would be on it for nothing.
    const recorded = new Set<string>();
    for (const path of Object.keys(examples).sort()) {
      vi.resetModules();
      for (const entry of await effectsOf(examples[path]))
        recorded.add(entry.replace(/^new /, '').replace(/[ .(].*$/, ''));
    }
    expect(REPLACED.filter((name) => !recorded.has(name))).toEqual([]);
    expect([...CALLED, ...BUILT, ...ASSIGNED].filter((name) => !recorded.has(name))).toEqual([]);
  });

  it('see a request sent through a browser object reached under another name', async () => {
    // The scan of the source cannot see this one: the module never writes `navigator.sendBeacon`.
    expect(await example('beaconUnderAnotherName')).toEqual([
      'navigator',
      'navigator.sendBeacon',
      'navigator.sendBeacon()',
    ]);
  });

  it('see what a module does through another it imports or re-exports', async () => {
    expect(await example('throughAnother')).toEqual(['fetch()']);
  });

  it('see nothing when a module only uses them inside its functions', async () => {
    expect(await example('onlyWhenCalled')).toEqual([]);
  });

  it('see a module again each time, not only the first time it is loaded', async () => {
    expect(await example('callsFetch')).toEqual(['fetch()']);
    vi.resetModules();
    expect(await example('callsFetch')).toEqual(['fetch()']);
  });
});

// SPDX-License-Identifier: MPL-2.0
/**
 * Read which module imports which, from source text.
 *
 * Used by the dependency tests. It parses each file with the TypeScript
 * compiler and resolves relative specifiers and the `@/` alias the way the
 * build does. It does not run or type-check anything.
 *
 * What it cannot see:
 * - a specifier that is not a string literal, such as `import(name)` or
 *   `import.meta.glob(pattern)`. A glob pattern that is a string is read as
 *   an import of every project file it matches, with `*`, `**`, `?` and
 *   `{a,b}`. A pattern that leaves files out (`!./a.ts`) is not applied, so
 *   more may be reported than the build loads. A set of characters (`[ab]`)
 *   and the forms `!(a)`, `+(a)`, `@(a)` are not read: such a pattern matches
 *   no file here and is judged as the path it spells;
 * - `module.require(...)` and other ways to load a file that are not an
 *   import, `require(...)`, `import.meta.glob(...)` or
 *   `new URL(..., import.meta.url)`;
 * - code built at run time (`eval`, `new Function`) and what a bundler adds;
 * - what happens inside a package from `node_modules`;
 * - whether an import without the `type` keyword is used only as a type. It
 *   is counted as a run-time import.
 * - a browser global reached under another name, such as
 *   `const w = window; w.fetch(...)`, `top.fetch(...)` or
 *   `Reflect.get(globalThis, 'fetch')`;
 * - a browser global in a file that gives the same name to something of its
 *   own. A declared name counts for the whole file, not for its scope.
 * - a request sent without one of the globals a rule lists: an element given
 *   a `src`, `href` or `action`, `window.open`, a style sheet that loads a URL.
 */
import { readdirSync, readFileSync } from 'node:fs';
import { posix } from 'node:path';
import ts from 'typescript';

/** Source text by path. Paths use `/` and are relative to the project root. */
export type Project = Map<string, string>;

export interface Import {
  /** The specifier as written. */
  specifier: string;
  /** `import`, `export … from`, `import()`, `require()` or `import x = require()`, or a glob pattern. */
  kind: 'import' | 'export' | 'dynamic' | 'require' | 'glob';
  /** Erased by the compiler: `import type`, `export type` or only `type` names. */
  typeOnly: boolean;
}

export interface Edge extends Import {
  from: string;
  /** The file the specifier resolves to, or null for a package or an asset. */
  to: string | null;
}

const SOURCE = /\.(ts|tsx|mts|cts|js|jsx|mjs|cjs)$/;
const TEST = /(^|\/)(__tests__|__mocks__)\/|\.(test|spec)\.[a-z]+$|(^|\/)setupTests\.ts$/;

/** Whether a path is a test or test support file. */
export const isTest = (path: string) => TEST.test(path);

/** Read every source file below `directory` (relative to `root`). */
export function readProject(root: string, directory: string): Project {
  const project: Project = new Map();
  const walk = (relative: string) => {
    for (const entry of readdirSync(posix.join(root, relative), {
      withFileTypes: true,
    })) {
      const path = posix.join(relative, entry.name);
      if (entry.isDirectory()) walk(path);
      else if (SOURCE.test(entry.name) && !entry.name.endsWith('.d.ts'))
        project.set(path, readFileSync(posix.join(root, path), 'utf8'));
    }
  };
  walk(directory);
  return project;
}

const parsed = new Map<string, ts.SourceFile>();
// Comments hold no import and no use of a global, so their contents are not parsed.
const OPTIONS: ts.CreateSourceFileOptions = {
  languageVersion: ts.ScriptTarget.Latest,
  jsDocParsingMode: ts.JSDocParsingMode.ParseNone,
};

/** One syntax tree per path and text: the import reader and the scan of globals share it. */
function parse(path: string, source: string): ts.SourceFile {
  const key = `${path}\n${source}`;
  let file = parsed.get(key);
  if (!file) {
    const kind = /\.[jt]sx$/.test(path) ? ts.ScriptKind.TSX : ts.ScriptKind.TS;
    // Without parent links, which a fifth of the parsing time went into: the
    // scan of globals hands the parent down itself.
    file = ts.createSourceFile(path, source, OPTIONS, false, kind);
    parsed.set(key, file);
  }
  return file;
}

const read = new Map<string, Import[]>();

/** Every import, re-export, dynamic import and require in one file. */
export function importsOf(path: string, source: string): Import[] {
  // The tests read the same tree many times with one file changed.
  const key = `${path}\n${source}`;
  let found = read.get(key);
  if (!found) {
    found = parseImports(path, source);
    read.set(key, found);
  }
  return found.map((entry) => ({ ...entry }));
}

/**
 * Text that may hold an import below the top of a file: the word `require`,
 * or `import` followed by anything but the start of an import statement
 * (`import(`, `import.meta`, `import` with a comment before the bracket), or
 * a `\u` escape, with which either word can be spelled another way. Most
 * files have none of these, and then only their statements are read and not
 * every node, which was two fifths of the time of reading a tree. A word in
 * a comment or a string counts too, which only costs time.
 */
const NESTED = /\brequire\b|\bimport\b(?!\s+[\w${*'"])|\\u/;

/** Whether a file is read node by node, and not by its statements alone. */
export const readsEveryNode = (source: string) => NESTED.test(source);

/** The imports of a file, read from every node whatever its text says. A test compares the two ways. */
export const importsFromEveryNode = (path: string, source: string) =>
  parseImports(path, source, true);

function parseImports(path: string, source: string, everyNode = NESTED.test(source)): Import[] {
  const found: Import[] = [];
  const literal = (node: ts.Node | undefined) =>
    node && ts.isStringLiteralLike(node) ? node.text : null;

  const visit = (node: ts.Node) => {
    if (ts.isImportDeclaration(node)) {
      const specifier = literal(node.moduleSpecifier);
      const clause = node.importClause;
      const named = clause?.namedBindings;
      const onlyTypeNames =
        !!clause &&
        !clause.name &&
        !!named &&
        ts.isNamedImports(named) &&
        named.elements.length > 0 &&
        named.elements.every((element) => element.isTypeOnly);
      if (specifier !== null)
        found.push({
          specifier,
          kind: 'import',
          typeOnly: !!clause?.isTypeOnly || onlyTypeNames,
        });
    } else if (ts.isExportDeclaration(node) && node.moduleSpecifier) {
      const specifier = literal(node.moduleSpecifier);
      const clause = node.exportClause;
      const onlyTypeNames =
        !!clause &&
        ts.isNamedExports(clause) &&
        clause.elements.length > 0 &&
        clause.elements.every((element) => element.isTypeOnly);
      if (specifier !== null)
        found.push({
          specifier,
          kind: 'export',
          typeOnly: node.isTypeOnly || onlyTypeNames,
        });
    } else if (ts.isImportEqualsDeclaration(node)) {
      const reference = node.moduleReference;
      if (ts.isExternalModuleReference(reference)) {
        const specifier = literal(reference.expression);
        if (specifier !== null)
          found.push({ specifier, kind: 'require', typeOnly: node.isTypeOnly });
      }
    } else if (ts.isCallExpression(node)) {
      const specifier = literal(node.arguments[0]);
      if (specifier !== null && node.expression.kind === ts.SyntaxKind.ImportKeyword)
        found.push({ specifier, kind: 'dynamic', typeOnly: false });
      else if (
        specifier !== null &&
        ts.isIdentifier(node.expression) &&
        node.expression.text === 'require'
      )
        found.push({ specifier, kind: 'require', typeOnly: false });
      else if (
        ts.isPropertyAccessExpression(node.expression) &&
        ts.isMetaProperty(node.expression.expression) &&
        node.expression.name.text === 'glob'
      ) {
        // Vite's `import.meta.glob('./a/*.ts')` and `glob(['./a/*.ts', '!./a/b.ts'])`:
        // each pattern is an import of whatever it matches. `edgesOf` finds the files.
        const first = node.arguments[0];
        const patterns = first && ts.isArrayLiteralExpression(first) ? first.elements : [first];
        for (const pattern of patterns) {
          const text = literal(pattern);
          if (text !== null && !text.startsWith('!'))
            found.push({ specifier: text, kind: 'glob', typeOnly: false });
        }
      }
    } else if (ts.isNewExpression(node)) {
      // `new URL('./worker.ts', import.meta.url)`: the build bundles the file named.
      const [first, second] = node.arguments ?? [];
      const specifier = literal(first);
      if (
        specifier !== null &&
        ts.isIdentifier(node.expression) &&
        node.expression.text === 'URL' &&
        second !== undefined &&
        ts.isPropertyAccessExpression(second) &&
        ts.isMetaProperty(second.expression) &&
        second.name.text === 'url'
      )
        found.push({ specifier, kind: 'dynamic', typeOnly: false });
    } else if (ts.isImportTypeNode(node)) {
      // `import('./x').Name` in a type position.
      const argument = node.argument;
      const specifier = ts.isLiteralTypeNode(argument) ? literal(argument.literal) : null;
      if (specifier !== null) found.push({ specifier, kind: 'import', typeOnly: true });
    }
    // Import statements stand at the top of a file or of a `declare module` block.
    if (
      everyNode ||
      ts.isSourceFile(node) ||
      ts.isModuleDeclaration(node) ||
      ts.isModuleBlock(node)
    )
      ts.forEachChild(node, visit);
  };
  visit(parse(path, source));
  return found;
}

const EXTENSIONS = [
  '',
  '.ts',
  '.tsx',
  '.mts',
  '.cts',
  '.js',
  '.jsx',
  '.mjs',
  '.cjs',
  '/index.ts',
  '/index.tsx',
  '/index.js',
];

/** A specifier written with the extension of the compiled file names the source, as in the build. */
const COMPILED: [RegExp, string[]][] = [
  [/\.js$/, ['.ts', '.tsx']],
  [/\.jsx$/, ['.tsx']],
  [/\.mjs$/, ['.mts']],
  [/\.cjs$/, ['.cts']],
];

/** Where a relative or aliased specifier points, before any extension is tried. */
function located(from: string, specifier: string, aliases: Record<string, string>): string | null {
  let base: string | null = null;
  if (specifier.startsWith('.')) base = posix.join(posix.dirname(from), specifier);
  for (const [prefix, directory] of Object.entries(aliases)) {
    if (specifier.startsWith(prefix)) base = posix.join(directory, specifier.slice(prefix.length));
  }
  return base;
}

/**
 * The project file a specifier names, or null for a package or an asset.
 * `aliases` maps a prefix such as `@/` to a directory such as `src/`.
 */
export function resolve(
  project: Project,
  from: string,
  specifier: string,
  aliases: Record<string, string> = {}
): string | null {
  const place = located(from, specifier, aliases);
  if (place === null) return null;
  const base = posix.normalize(place.replace(/[?#].*$/, '')).replace(/\/$/, '');
  for (const extension of EXTENSIONS) {
    if (project.has(base + extension)) return base + extension;
  }
  // `./x.js` may name `x.ts` in an ES module project, and `./x.mjs` names `x.mts`.
  for (const [written, sources] of COMPILED) {
    if (!written.test(base)) continue;
    for (const extension of sources) {
      const renamed = base.replace(written, extension);
      if (project.has(renamed)) return renamed;
    }
  }
  return null;
}

/** A glob pattern as a test of a whole path: `*`, `**`, `?` and `{a,b}`. */
function pathTest(pattern: string): RegExp | null {
  let text = '';
  let depth = 0;
  for (let at = 0; at < pattern.length; at += 1) {
    const char = pattern[at];
    if (char === '*' && pattern[at + 1] === '*') {
      at += 1;
      if (pattern[at + 1] === '/') {
        at += 1;
        text += '(?:[^/]+/)*';
      } else text += '.*';
    } else if (char === '*') text += '[^/]*';
    else if (char === '?') text += '[^/]';
    else if (char === '{') {
      depth += 1;
      text += '(?:';
    } else if (char === '}' && depth > 0) {
      depth -= 1;
      text += ')';
    } else if (char === ',' && depth > 0) text += '|';
    else text += /[.+^$()|[\]\\{}]/.test(char) ? '\\' + char : char;
  }
  return depth === 0 ? new RegExp(`^${text}$`) : null;
}

/**
 * The project files a glob pattern names, as the build would find them. The
 * file that holds the pattern is left out, as the build leaves it out.
 */
export function matching(
  project: Project,
  from: string,
  pattern: string,
  aliases: Record<string, string> = {}
): string[] {
  const base = located(from, pattern, aliases);
  const test = base === null ? null : pathTest(posix.normalize(base));
  if (test === null) return [];
  return [...project.keys()].filter((path) => path !== from && test.test(path));
}

/**
 * Every import of every file, resolved. A glob pattern gives one edge for each
 * file it matches. With `read`, only the files it accepts are read; the
 * others can still be imported.
 */
export function edgesOf(
  project: Project,
  aliases: Record<string, string> = {},
  read: (path: string) => boolean = () => true
): Edge[] {
  const edges: Edge[] = [];
  for (const [from, source] of project) {
    if (!read(from)) continue;
    for (const found of importsOf(from, source)) {
      if (found.kind !== 'glob') {
        edges.push({ ...found, from, to: resolve(project, from, found.specifier, aliases) });
        continue;
      }
      // A pattern is an import of each file it matches. One that matches
      // nothing is kept as it is written, so that a rule can still judge it.
      const matched = matching(project, from, found.specifier, aliases);
      for (const to of matched) edges.push({ ...found, from, to });
      if (matched.length === 0) edges.push({ ...found, from, to: null });
    }
  }
  return edges;
}

/** Which files each file imports at run time. Type-only imports are left out. */
export function runtimeGraph(edges: Edge[], keep: (path: string) => boolean = () => true) {
  const graph = new Map<string, Set<string>>();
  for (const edge of edges) {
    if (!keep(edge.from)) continue;
    const targets = graph.get(edge.from) ?? new Set<string>();
    if (edge.to !== null && !edge.typeOnly && keep(edge.to)) targets.add(edge.to);
    graph.set(edge.from, targets);
  }
  return graph;
}

/**
 * The chain of imports from `start` to a file `wanted` accepts, or null.
 * The chain names each file on the way, so that a failure shows the leak.
 */
export function pathTo(
  graph: Map<string, Set<string>>,
  start: string,
  wanted: (path: string) => boolean
): string[] | null {
  const before = new Map<string, string | null>([[start, null]]);
  const queue = [start];
  while (queue.length > 0) {
    const current = queue.shift() as string;
    if (current !== start && wanted(current)) {
      const chain: string[] = [];
      for (let step: string | null = current; step !== null; step = before.get(step) ?? null)
        chain.unshift(step);
      return chain;
    }
    for (const next of graph.get(current) ?? []) {
      if (before.has(next)) continue;
      before.set(next, current);
      queue.push(next);
    }
  }
  return null;
}

/** Groups of files that import each other in a circle, each sorted. */
export function cycles(graph: Map<string, Set<string>>): string[][] {
  const index = new Map<string, number>();
  const low = new Map<string, number>();
  const stack: string[] = [];
  const onStack = new Set<string>();
  const found: string[][] = [];
  let counter = 0;

  // Tarjan's algorithm with an explicit stack: the graph can be deep.
  for (const root of graph.keys()) {
    if (index.has(root)) continue;
    const work: { node: string; targets: string[]; next: number }[] = [];
    const enter = (node: string) => {
      index.set(node, counter);
      low.set(node, counter);
      counter += 1;
      stack.push(node);
      onStack.add(node);
      work.push({ node, targets: [...(graph.get(node) ?? [])], next: 0 });
    };
    enter(root);
    while (work.length > 0) {
      const frame = work[work.length - 1];
      if (frame.next < frame.targets.length) {
        const target = frame.targets[frame.next];
        frame.next += 1;
        if (!index.has(target)) enter(target);
        else if (onStack.has(target))
          low.set(frame.node, Math.min(low.get(frame.node)!, index.get(target)!));
        continue;
      }
      work.pop();
      const parent = work[work.length - 1];
      if (parent) low.set(parent.node, Math.min(low.get(parent.node)!, low.get(frame.node)!));
      if (low.get(frame.node) !== index.get(frame.node)) continue;
      const group: string[] = [];
      let member: string;
      do {
        member = stack.pop() as string;
        onStack.delete(member);
        group.push(member);
      } while (member !== frame.node);
      const selfImport = graph.get(frame.node)?.has(frame.node) ?? false;
      if (group.length > 1 || selfImport) found.push(group.sort());
    }
  }
  return found.sort((a, b) => a[0].localeCompare(b[0]));
}

const GLOBAL_OBJECTS = new Set(['window', 'globalThis', 'self']);

/** The expression inside brackets, a cast (`x as T`, `<T>x`, `x satisfies T`) or `x!`. */
function bare(node: ts.Expression): ts.Expression {
  while (
    ts.isParenthesizedExpression(node) ||
    ts.isAsExpression(node) ||
    ts.isSatisfiesExpression(node) ||
    ts.isTypeAssertionExpression(node) ||
    ts.isNonNullExpression(node)
  )
    node = node.expression;
  return node;
}

/** `window.navigator.sendBeacon` as `navigator.sendBeacon`, or null for anything else. */
function globalName(expression: ts.Expression, declared: Set<string>): string | null {
  const node = bare(expression);
  if (ts.isIdentifier(node)) return declared.has(node.text) ? null : node.text;
  let name: string;
  if (ts.isPropertyAccessExpression(node)) name = node.name.text;
  else if (ts.isElementAccessExpression(node) && ts.isStringLiteralLike(node.argumentExpression))
    name = node.argumentExpression.text;
  else return null;
  const owner = globalName(node.expression, declared);
  if (owner === null) return null;
  return GLOBAL_OBJECTS.has(owner) ? name : `${owner}.${name}`;
}

/**
 * The names from `globals` that a file uses as browser globals: `fetch(…)`,
 * `window.fetch`, `globalThis['fetch']`, `typeof indexedDB`. A dotted name
 * such as `navigator.sendBeacon` or `document.cookie` matches that member.
 *
 * A property of another object (`options.fetch`), an object key, a type and
 * a name the file declares itself are not counted.
 */
export function globalsUsed(path: string, source: string, globals: Iterable<string>): string[] {
  // As with imports, the tests scan the same tree many times with one file changed.
  const wanted = new Set(globals);
  const key = `${path}\n${[...wanted].sort().join(' ')}\n${source}`;
  let found = scanned.get(key);
  if (!found) {
    found = scanGlobals(path, source, wanted);
    scanned.set(key, found);
  }
  return [...found];
}

const scanned = new Map<string, string[]>();

function scanGlobals(path: string, source: string, wanted: Set<string>): string[] {
  const used = new Set<string>();
  const file = parse(path, source);

  const declared = new Set<string>();
  const collect = (node: ts.Node) => {
    if (
      (ts.isVariableDeclaration(node) ||
        ts.isParameter(node) ||
        ts.isFunctionDeclaration(node) ||
        ts.isClassDeclaration(node) ||
        ts.isImportSpecifier(node) ||
        ts.isImportClause(node) ||
        ts.isNamespaceImport(node) ||
        ts.isBindingElement(node)) &&
      node.name &&
      ts.isIdentifier(node.name)
    )
      declared.add(node.name.text);
    ts.forEachChild(node, collect);
  };
  collect(file);

  const visit = (node: ts.Node, parent?: ts.Node) => {
    if (ts.isTypeNode(node) && !ts.isTypeQueryNode(node)) return;
    if (
      ts.isVariableDeclaration(node) &&
      ts.isObjectBindingPattern(node.name) &&
      node.initializer
    ) {
      // `const { fetch: send } = window` and `const { cookie } = document`.
      const owner = globalName(node.initializer, declared);
      for (const element of owner === null ? [] : node.name.elements) {
        const key = element.propertyName ?? element.name;
        if (!ts.isIdentifier(key) && !ts.isStringLiteralLike(key)) continue;
        const name = GLOBAL_OBJECTS.has(owner as string) ? key.text : `${owner}.${key.text}`;
        if (wanted.has(name)) used.add(name);
      }
    }
    if (ts.isPropertyAccessExpression(node) || ts.isElementAccessExpression(node)) {
      // Every prefix of the chain is looked at: `window.document.cookie`
      // uses `document` and `document.cookie`.
      const name = globalName(node, declared);
      if (name !== null && wanted.has(name)) used.add(name);
      visit(node.expression, node);
      if (ts.isElementAccessExpression(node)) visit(node.argumentExpression, node);
      return;
    }
    if (ts.isIdentifier(node) && wanted.has(node.text) && !declared.has(node.text)) {
      const isKey =
        parent !== undefined &&
        ((ts.isPropertyAssignment(parent) && parent.name === node) ||
          (ts.isPropertySignature(parent) && parent.name === node) ||
          (ts.isMethodDeclaration(parent) && parent.name === node) ||
          (ts.isPropertyDeclaration(parent) && parent.name === node) ||
          (ts.isBindingElement(parent) && parent.propertyName === node) ||
          ts.isJsxAttribute(parent));
      if (!isKey) used.add(node.text);
    }
    ts.forEachChild(node, (child) => visit(child, node));
  };
  visit(file);
  return [...used].sort();
}

// @vitest-environment node
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import semver from 'semver';

function readJson(file) {
  return JSON.parse(readFileSync(new URL('../' + file, import.meta.url), 'utf8'));
}

describe('frontend Node support', () => {
  const { engines } = readJson('package.json');
  const { packages } = readJson('package-lock.json');

  it('keeps strict installs compatible with the advertised range', () => {
    expect(packages[''].engines.node).toBe(engines.node);
    const incompatible = Object.entries(packages)
      .filter(([name, entry]) => name && entry.engines?.node)
      .filter(([, entry]) => !semver.subset(engines.node, entry.engines.node))
      .map(([name, entry]) => [name, entry.engines.node]);
    expect(incompatible).toEqual([]);
  });

  it.each([
    ['20.18.3', false],
    ['20.19.0', true],
    ['21.7.3', false],
    ['22.12.0', false],
    ['22.13.0', true],
    ['23.11.1', false],
    ['24.0.0', true],
    ['25.7.0', true],
    ['26.0.0', true],
  ])('declares Node %s support as %s', (version, supported) => {
    expect(semver.satisfies(version, engines.node)).toBe(supported);
  });
});

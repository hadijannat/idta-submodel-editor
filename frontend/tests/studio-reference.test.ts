import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { Script } from 'node:vm';
import { afterEach, expect, it, vi } from 'vitest';
import { fireEvent, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { findRows, indexLibrary, type Library } from '../src/studio/libraryIndex';
import { registry } from './publishedFixtures';

it('ships the current Studio search implementation with the static reference', () => {
  execFileSync(process.execPath, ['scripts/build-release-search.mjs', '--check']);
});

it('keeps the classic script URL usable by cached documentation pages', async () => {
  const script = readFileSync('../docs/javascripts/studio-guides.js', 'utf8');
  // Browsers parse this URL as a classic script in previously built HTML.
  new Script(script);
  const subscribe = vi.fn();
  vi.stubGlobal('document$', { subscribe });
  await import('../../docs/javascripts/studio-guides.js');
  await vi.dynamicImportSettled();
  expect(subscribe).toHaveBeenCalledOnce();
});

afterEach(() => {
  document.body.replaceChildren();
  vi.unstubAllGlobals();
  vi.resetModules();
});

it('filters the docs table across instant navigation without changing source links', async () => {
  const user = userEvent.setup();
  let navigate = () => {};
  vi.stubGlobal('document$', { subscribe: (fn: () => void) => (navigate = fn) });
  await import('../../docs/javascripts/studio-guide-table.js');
  const table = `<table>
    <thead><tr><th>IDTA</th><th>Title</th><th>Source</th><th>Original</th><th>Classic</th><th>ZIP</th></tr></thead>
    <tbody>
      <tr><td>02017</td><td><a href="/pub/IDTA%2002017-1-0_Submodel_Asset%20Interfaces.pdf" title="Asset Interfaces Description">Asset interfaces</a></td><td><a href="/v1">1.0.1</a></td><td>Opens</td><td>Passed</td><td>Blocked</td></tr>
      <tr><td>02017</td><td><a href="/pdf" title="Asset Interfaces Description">Asset interfaces</a></td><td><a href="/v2">1.2.2</a></td><td>Opens</td><td>Passed</td><td>Passed</td></tr>
      <tr><td>02035-6</td><td>Battery</td><td>1.0.2</td><td>Blocked</td><td>Check</td><td>N/A</td></tr>
      <tr><td>02011</td><td>IEC 81346 structure</td><td>1.0.3</td><td>Opens</td><td>Check</td><td>N/A</td></tr>
      <tr><td>02011</td><td>Hierarchical structures</td><td>1.1.4</td><td>Opens</td><td>Check</td><td>N/A</td></tr>
      <tr><td>02099-1</td><td>Metadata</td><td>1.0.2</td><td>Opens</td><td>Check</td><td>N/A</td></tr>
    </tbody>
  </table>`;
  document.body.innerHTML = '<article>' + table + '</article>';
  navigate();
  expect(screen.queryByRole('searchbox')).toBeNull();

  const heading = '<h2 id="published-releases">Published releases</h2>';
  document.body.innerHTML = '<article>' + heading + '<div><div>' + table + '</div></div></article>';
  navigate();
  navigate();
  const search = screen.getByRole('searchbox', { name: /Number, title or version/ });
  const result = screen.getByRole('combobox', { name: /Check result/ });
  const rows = () =>
    within(screen.getByRole('table', { name: 'Published releases' }))
      .getAllByRole('row')
      .slice(1);
  expect(rows()).toHaveLength(6);
  await user.type(search, 'IDTA 02011-1');
  expect(rows()).toHaveLength(1);
  expect(rows()[0]).toHaveTextContent('IEC 81346');
  await user.clear(search);
  await user.type(search, '02099');
  expect(rows()).toHaveLength(1);
  expect(rows()[0]).toHaveTextContent('02099-1');
  await user.clear(search);
  for (const [terms, count] of [
    ['Asset Interfaces Description', 2],
    ['description 02017 v1.2', 1],
    ['IDTA02017 v1.2', 1],
    ['02017@1.2.2', 1],
    ['IDTA 02017 · Version 1.2.2', 1],
    ['IDTA-02035-6', 1],
    ['IDTA_02035-6', 1],
    ['IDTA 02017-1-0', 1],
    ['IDTA 02017-1-0_Submodel_Asset Interfaces.pdf', 1],
    ['IDTA 02017-1-0-1', 0],
    ['IDTA 02017-1-0 v1.2', 0],
    ['1.2.20', 0],
    ['2.2', 0],
    ['1.2.2', 1],
    ['1.2.2 02011', 0],
    ['asset 02017', 2],
  ] as const) {
    await user.type(search, terms);
    expect(rows(), terms).toHaveLength(count);
    await user.clear(search);
  }
  await user.type(search, ' IDTA   02017 V1.2.2 ');
  expect(rows()).toHaveLength(1);
  expect(
    within(rows()[0]).getByRole('link', { name: /Asset interfaces.*02017 1.2.2/ })
  ).toHaveAttribute('href', '/pdf');
  expect(within(rows()[0]).getByRole('link', { name: /1.2.2.*source files/ })).toHaveAttribute(
    'href',
    '/v2'
  );
  await user.selectOptions(result, 'Buyer ZIP blocked');
  expect(rows()).toHaveLength(0);
  expect(screen.getByRole('status')).toHaveTextContent('No matches');
  await user.click(screen.getByRole('button', { name: 'Clear filters' }));
  expect(search).toHaveFocus();
  expect(rows()).toHaveLength(6);
  for (const [label, expected] of [
    ['Original opens', 5],
    ['Original blocked', 1],
    ['Classic checks passed', 2],
    ['Classic checks need attention', 4],
    ['Buyer ZIP passed', 1],
    ['Buyer ZIP blocked', 1],
    ['Buyer ZIP ineligible', 4],
  ] as const) {
    await user.selectOptions(result, label);
    expect(rows()).toHaveLength(expected);
  }

  document.body.innerHTML = '<article>' + heading + table + '</article>';
  navigate();
  expect(screen.getByRole('status')).toHaveTextContent('6 of 6');
  expect(rows()).toHaveLength(6);
});

it('uses the same release identities, printed revisions and aliases as Studio', async () => {
  const library: Library = JSON.parse(
    readFileSync('../backend/app/services/studio/resources/idta-catalogue.json', 'utf8')
  );
  const index = indexLibrary(library, registry);
  document.body.innerHTML = `<article><h2 id="published-releases">Published releases</h2>
    <table><thead><tr><th>IDTA</th><th>Title</th><th>Source</th></tr></thead><tbody></tbody></table></article>`;
  const body = document.querySelector('tbody');
  if (!body) throw new Error('Missing release table');
  for (const entry of library.entries.filter((e) => e.status === 'published')) {
    const { pdf, version } = entry.releases[0];
    if (!pdf) throw new Error('Missing specification for ' + entry.number);
    const row = body.insertRow();
    row.insertCell().textContent = entry.number;
    const link = document.createElement('a');
    link.href = '/' + pdf;
    link.title = entry.title;
    link.textContent = entry.title;
    row.insertCell().append(link);
    row.insertCell().textContent = version;
  }
  await import('../../docs/javascripts/studio-guide-table.js');
  const field = screen.getByRole('searchbox');
  const shown = (query: string) => {
    fireEvent.input(field, { target: { value: query } });
    return Array.from(body.rows)
      .filter((row) => !row.hidden)
      .map((row) => row.cells[0].textContent + '@' + row.cells[2].textContent);
  };
  for (const [query, expected] of [
    ['DPP', '02099-1@1.0.2'],
    ['02066 PVM', '02066@1.0.1'],
    ['digitales Typenschild v4.0', '02006@4.0'],
    ['02001@1.0.3~pea', '02001@1.0.3'],
    ['02001 @ v1.0.3~pea', '02001@1.0.3'],
    ['ProcessEquipmentAssembly', '02001@1.0.3'],
    ['02011@1.0.3~pea', ''],
    ['Sensor 4.0', '02029-1@1.0.2'],
    ['sensor  4.0 measurement value', '02029-1@1.0.2'],
    ['Sensor v4.0', ''],
    ['Sensor 4.0.1', ''],
    ['IDTA 02002-1-0-1', '02002@1.0.4'],
    ['IDTA 02012-1-0', '02012@1.0.2'],
    ['IDTA 02011-1-1', '02011@1.1.4'],
    ['IDTA 02011-1', '02011@1.0.3'],
    ['IDTA-02035-1', '02035-1@1.0.1'],
    ['IDTA-02035-4', '02035-4@1.0.2'],
  ]) {
    const results = shown(query);
    expect(results, query).toEqual(expected ? [expected] : []);
    expect(
      findRows(index, query, 'published', 'any', false).map(
        ({ entry, release }) => entry.number + '@' + release.version
      ),
      query
    ).toEqual(results);
  }
  for (const entry of library.entries.filter((e) => e.status === 'published')) {
    const { version, pdf } = entry.releases[0];
    const key = entry.number + '@' + version;
    for (const query of [
      key,
      'IDTA ' + entry.number + ' v' + version,
      pdf?.split('/').pop() ?? '',
    ]) {
      expect(shown(query), query).toEqual([key]);
    }
  }
});

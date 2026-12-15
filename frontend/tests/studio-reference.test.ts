import { afterEach, expect, it, vi } from 'vitest';
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

afterEach(() => {
  document.body.replaceChildren();
  vi.unstubAllGlobals();
});

it('filters the docs table across instant navigation without changing source links', async () => {
  const user = userEvent.setup();
  let navigate = () => {};
  vi.stubGlobal('document$', { subscribe: (fn: () => void) => (navigate = fn) });
  await import('../../docs/javascripts/studio-guides.js');
  const table = `<table>
    <thead><tr><th>IDTA</th><th>Title</th><th>Source</th><th>Original</th><th>Classic</th><th>ZIP</th></tr></thead>
    <tbody>
      <tr><td>02017</td><td><a href="/pdf-old">Asset interfaces</a></td><td><a href="/v1">1.0.1</a></td><td>Opens</td><td>Passed</td><td>Blocked</td></tr>
      <tr><td>02017</td><td><a href="/pdf">Asset interfaces</a></td><td><a href="/v2">1.2.2</a></td><td>Opens</td><td>Passed</td><td>Passed</td></tr>
      <tr><td>02035-6</td><td>Battery</td><td>1.0.2</td><td>Blocked</td><td>Check</td><td>N/A</td></tr>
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
  expect(rows()).toHaveLength(3);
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
  expect(rows()).toHaveLength(3);
  for (const [label, expected] of [
    ['Original opens', 2],
    ['Classic checks passed', 2],
    ['Buyer ZIP passed', 1],
    ['Buyer ZIP blocked', 1],
  ] as const) {
    await user.selectOptions(result, label);
    expect(rows()).toHaveLength(expected);
  }

  document.body.innerHTML = '<article>' + heading + table + '</article>';
  navigate();
  expect(screen.getByRole('status')).toHaveTextContent('3 of 3');
  expect(rows()).toHaveLength(3);
});

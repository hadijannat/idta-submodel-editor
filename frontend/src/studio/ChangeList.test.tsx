import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import { ChangeList } from './ChangeList';
import { Language } from './locale';
import { diff } from './model';

afterEach(cleanup);

it('localizes a single change and keeps source text inert', () => {
  const name = '<mark>Supplier import</mark>';
  const changes = diff({ part: 'a' }, { part: '<b>new</b>' });
  const { container } = render(
    <Language.Provider value="de">
      <ChangeList name={name} changes={changes} />
    </Language.Provider>
  );
  expect(container.querySelector('summary')).toHaveTextContent('1 Änderung seit ' + name);
  expect(container.querySelector('del')).toHaveTextContent('a');
  expect(screen.getByText('<b>new</b>')).toBeInTheDocument();
  expect(container.querySelector('b, mark')).toBeNull();
});

it('bounds large previews without trimming the recorded changes', () => {
  const before = Object.fromEntries(
    Array.from({ length: 101 }, (_, i) => ['field' + i, 'x'.repeat(161)])
  );
  const changes = diff(before, {});
  const { container } = render(<ChangeList name="baseline" changes={changes} />);
  expect(container.querySelector('summary')).toHaveTextContent('101 changes since baseline');
  expect(container.querySelectorAll('del')).toHaveLength(100);
  expect(container.querySelector('del')?.textContent).toHaveLength(160);
  expect(container.querySelector('.change strong')).toHaveTextContent('—');
  expect(screen.getByText('Showing the first 100 changes.')).toBeInTheDocument();
  expect(changes).toHaveLength(101);
  expect(changes[0].from).toHaveLength(161);
});

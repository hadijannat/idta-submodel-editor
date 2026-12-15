import { useState } from 'react';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import { EntityIdentity } from './LinkedFields';
import { ReferenceInput } from './ReferenceInput';
import type { Element, Reference } from './types';

afterEach(cleanup);

it('pages imported asset IDs, edits only the selected entry and focuses new or incomplete rows', () => {
  const ids = Array.from({ length: 5000 }, (_, i) => ({
    name: 'Sensor' + (i + 1),
    value: i === 4998 ? ' ' : 'ID' + (i + 1),
  }));
  ids[4999].value = 'Last';
  let saved: Element = {
    modelType: 'Entity',
    entityType: 'SelfManagedEntity',
    specificAssetIds: ids,
  };
  function Editor() {
    const [entity, setEntity] = useState(saved);
    return (
      <EntityIdentity
        item={entity}
        update={(edit) => {
          saved = structuredClone(entity);
          edit(saved);
          setEntity(saved);
          return true;
        }}
      />
    );
  }
  const { container } = render(<Editor />);
  expect(container.querySelectorAll('input')).toHaveLength(41);
  const pages = screen.getByLabelText('Specific IDs');
  expect(screen.getByLabelText('Specific ID value 4999')).toHaveAttribute('aria-invalid', 'true');
  fireEvent.change(pages, { target: { value: '0' } });
  expect(screen.getByLabelText('Specific ID name 1')).toHaveFocus();
  fireEvent.click(screen.getByText('Go to incomplete entry 4999'));
  fireEvent.change(screen.getByLabelText('Specific ID value 4999'), { target: { value: 'Fixed' } });
  fireEvent.click(screen.getByText('Add specific ID'));
  expect(screen.getByLabelText('Specific ID name 5001')).toHaveFocus();
  fireEvent.click(screen.getByText('Remove specific ID 5001'));
  expect(screen.getByLabelText('Specific ID name 5000')).toHaveFocus();
  expect(saved.specificAssetIds).toHaveLength(5000);
  expect(saved.specificAssetIds?.slice(-2).map((row) => row.value)).toEqual(['Fixed', 'Last']);
  expect(saved.specificAssetIds?.[18].value).toBe('ID19');
});

it('preserves the preceding key type, absolute key order and focus across pages', () => {
  let saved: Reference | undefined = {
    type: 'ModelReference',
    keys: Array.from({ length: 21 }, (_, i) => ({
      type: i === 0 ? 'Submodel' : i === 19 ? 'SubmodelElementList' : 'SubmodelElementCollection',
      value: i === 0 ? 'urn:example:sensors' : i === 20 ? '0' : 'Sensor' + i,
    })),
  };
  function Editor() {
    const [ref, setRef] = useState(saved);
    return (
      <ReferenceInput
        title="Model"
        reference={ref}
        onChange={(v) => {
          saved = v;
          setRef(v);
        }}
      />
    );
  }
  const { container } = render(<Editor />);
  expect(container.querySelectorAll('.keyParts')).toHaveLength(20);
  fireEvent.change(screen.getByLabelText('Reference keys · Model'), { target: { value: '20' } });
  const position = screen.getByLabelText(/^Key value 21/);
  expect(position).toHaveFocus();
  expect(position).toHaveAttribute('inputmode', 'numeric');
  fireEvent.change(position, { target: { value: '12' } });
  fireEvent.click(screen.getByText('Add key'));
  expect(screen.getByLabelText('Key value 22')).toHaveFocus();
  fireEvent.click(screen.getByText('Remove key 22'));
  expect(saved?.keys).toHaveLength(21);
  expect(saved?.keys[20]?.value).toBe('12');
  expect(saved?.keys[0]?.value).toBe('urn:example:sensors');
  fireEvent.click(screen.getByText('Clear reference'));
  expect(screen.queryByLabelText('Reference keys · Model')).toBeNull();
  expect(screen.getByLabelText('Key value 1')).toHaveValue('');
});

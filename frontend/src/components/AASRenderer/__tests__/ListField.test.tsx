import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { FormProvider, useForm } from 'react-hook-form';
import { afterEach, describe, expect, it, vi } from 'vitest';

import AASRenderer from '../index';
import { ListField } from '../ListField';
import type { UIElementSchema } from '../../../types/ui-schema';

vi.mock('../../semantic/SemanticLookupModal', () => ({
  default: () => null,
}));

vi.mock('../../semantic/SemanticChip', () => ({
  default: () => <button type="button">Semantic</button>,
}));

afterEach(() => {
  cleanup();
});

const blobTemplate: UIElementSchema = {
  idShort: '',
  modelType: 'Blob',
  semanticId: null,
  semanticLabel: null,
  description: null,
  qualifiers: [],
  cardinality: '[1]',
  category: null,
  contentType: 'application/octet-stream',
  value: 'base64:AA==',
  valueEncoding: 'base64',
};

const listSchema: UIElementSchema = {
  idShort: 'BlobList',
  modelType: 'SubmodelElementList',
  semanticId: null,
  semanticLabel: null,
  description: null,
  qualifiers: [],
  cardinality: '[0..*]',
  category: null,
  itemTemplate: blobTemplate,
  items: [],
  orderRelevant: true,
  semanticIdListElement: null,
};

const renderList = () => {
  const TestHarness = () => {
    const form = useForm({
      defaultValues: {
        elements: {
          BlobList: {
            items: [],
            semanticIdListElement: null,
          },
        },
      },
    });

    return (
      <FormProvider {...form}>
        <ListField
          path="elements.BlobList"
          schema={listSchema}
          depth={0}
          renderItem={(itemPath, _index, itemSchema) => (
            <AASRenderer schema={itemSchema} path={itemPath} />
          )}
        />
      </FormProvider>
    );
  };

  render(<TestHarness />);
};

describe('ListField', () => {
  it('names each row action once and disables moves at list boundaries', async () => {
    renderList();
    fireEvent.click(screen.getByRole('button', { name: 'Add item' }));

    for (const name of ['Move up', 'Move down', 'Remove item']) {
      const action = await screen.findByRole('button', { name });
      expect(action.querySelector('svg[aria-hidden="true"][focusable="false"]')).toBeTruthy();
      if (name.startsWith('Move')) expect(action).toBeDisabled();
      else expect(action).toBeEnabled();
    }
  });

  it('adds blob list items with the template shape', async () => {
    renderList();

    fireEvent.click(screen.getByRole('button', { name: 'Add item' }));

    expect(await screen.findByLabelText('Upload Binary Payload')).toBeInTheDocument();
    expect(screen.getByLabelText('Content Type')).toHaveValue(
      'application/octet-stream'
    );
    await waitFor(() => {
      expect(screen.getByPlaceholderText('Blob payload text or base64:...')).toHaveValue(
        'base64:AA=='
      );
    });
  });
});

describe('list row identity', () => {
  const vendor = { ...blobTemplate, idShort: 'Vendor', modelType: 'Property' as const };
  const product = { ...vendor, idShort: 'Product' };
  const definition = { ...listSchema, items: [vendor, product], itemTemplate: vendor };

  it('keeps the original definition when moving, removing and adding legacy rows', () => {
    const Harness = () => {
      const form = useForm({
        defaultValues: { items: { items: [{ value: 'A' }, { value: '007' }] } },
      });
      return (
        <FormProvider {...form}>
          <ListField
            path="items" schema={definition} depth={0}
            renderItem={(path, _index, schema) => (
              <span data-testid="data">{schema.idShort} {path}</span>
            )}
          />
          <output data-testid="rows">{JSON.stringify(form.watch('items.items'))}</output>
        </FormProvider>
      );
    };
    render(<Harness />);
    const rows = () => JSON.parse(screen.getByTestId('rows').textContent ?? '[]');
    fireEvent.click(screen.getAllByRole('button', { name: 'Move down' })[0]);
    expect(rows()).toEqual([{ sourceItem: 1, value: '007' }, { sourceItem: 0, value: 'A' }]);
    expect(screen.getAllByTestId('data')[0]).toHaveTextContent('Product items.items.0');
    fireEvent.click(screen.getAllByRole('button', { name: 'Remove item' })[1]);
    expect(rows()).toEqual([{ sourceItem: 1, value: '007' }]);
    fireEvent.click(screen.getByRole('button', { name: 'Add item' }));
    expect(rows()[1]).toMatchObject({ sourceItem: 'new', value: '' });
    expect(screen.getAllByTestId('data')[1]).toHaveTextContent('Vendor');
    fireEvent.click(screen.getAllByRole('button', { name: 'Move up' })[1]);
    expect(rows().map((row: { sourceItem: number | 'new' }) => row.sourceItem)).toEqual(['new', 1]);
    expect(screen.getAllByTestId('data')[1]).toHaveTextContent('Product items.items.1');
  });
});

import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { FormProvider, useForm } from 'react-hook-form';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ConceptChoice, UIElementSchema } from '../types/ui-schema';
import type { SubmodelFormData } from '../types/aas-elements';
import { conceptReceipt, reviewedDefinitions } from '../utils/reviewedDefinitions';
import { ConceptReview } from './ConceptReview';

const key = 'b'.repeat(64);
const source = 'c'.repeat(64);
const choices = [{
  id: 'urn:demo:controller', key, options: ['First', 'Second'].map((name, i) => ({
    sha256: String(i).repeat(64), definition: { id: 'urn:demo:controller', idShort: name },
  })),
}];

function field(idShort: string, extra: Partial<UIElementSchema> = {}): UIElementSchema {
  return {
    idShort, modelType: 'Property', semanticId: null, semanticLabel: null, description: null,
    qualifiers: [], cardinality: '[1]', category: null, ...extra,
  };
}

function Harness({ elements = [], uses }: {
  elements?: UIElementSchema[];
  uses?: ConceptChoice['valueListUses'];
}) {
  const form = useForm<SubmodelFormData>({ defaultValues: { elements: {} } });
  const selected = form.watch('metadata.conceptSelections');
  return (
    <FormProvider {...form}>
      <ConceptReview
        choices={uses ? [{ ...choices[0], valueListUses: uses }] : choices}
        templateSha256={source}
        elements={elements}
      />
      <button type="button" disabled={!reviewedDefinitions(choices, selected)}>Continue</button>
      <output data-testid="data">{JSON.stringify(selected)}</output>
    </FormProvider>
  );
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe('concept definition decisions', () => {
  it('distinguishes source list entries from a single visible option', () => {
    const owner = 'd'.repeat(64);
    render(<Harness elements={[field('Type', {
      allowedValues: [{ value: 'Axis', valueId: choices[0].id }],
    })]} uses={[
      { conceptId: 'urn:test:first', definitionSha256: owner, specification: 2, positions: [1, 4] },
      { conceptId: 'urn:test:next', definitionSha256: 'e'.repeat(64), specification: 1, positions: [5] },
    ]} />);
    expect(screen.getAllByText('Allowed value “Axis”')).toHaveLength(1);
    expect(screen.getByText('Value lists in the source package')).toBeVisible();
    expect(screen.getByText('urn:test:first')).toBeVisible();
    expect(screen.getByText('Specification 2 · Entries 1, 4')).toBeVisible();
    expect(screen.getByText('Specification 1 · Entry 5')).toBeVisible();
    fireEvent.click(screen.getAllByText('Source definition SHA-256')[0]);
    expect(screen.getByText(owner)).toBeVisible();
    expect(screen.getByRole('button', { name: 'Continue' })).toBeDisabled();
    fireEvent.click(screen.getAllByRole('radio')[1]);
    expect(JSON.parse(screen.getByTestId('data').textContent!)).toEqual({ [key]: '1'.repeat(64) });
  });

  it('omits the list section when the source has no matching references', () => {
    render(<Harness uses={[]} />);
    expect(screen.queryByText('Value lists in the source package')).toBeNull();
  });

  it('lets reviewers save just the pinned source and the selected digests', () => {
    const url = vi.fn(() => 'blob:local-review');
    const revoke = vi.fn();
    vi.stubGlobal('URL', Object.assign(class extends URL {}, {
      createObjectURL: url, revokeObjectURL: revoke,
    }));
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    render(<Harness />);
    const download = screen.getByRole('button', { name: 'Save concept receipt' });
    expect(download).toBeDisabled();
    fireEvent.click(screen.getAllByRole('radio')[1]);
    expect(download).toBeEnabled();
    vi.useFakeTimers();
    fireEvent.click(download);
    expect(click).toHaveBeenCalledTimes(1);
    expect(url).toHaveBeenCalledWith(expect.any(Blob));
    vi.runOnlyPendingTimers();
    expect(revoke).toHaveBeenCalledWith('blob:local-review');
    fireEvent.click(screen.getByRole('button', { name: 'Clear concept choices' }));
    expect(download).toBeDisabled();
    const selected = { [key]: '1'.repeat(64) };
    expect(conceptReceipt(choices, source, selected)).toEqual({
      schema: 'classic-concept-receipt/v1', templateSha256: source, selections: selected,
    });
  });

  it('withholds receipts for incomplete, stale or unidentified choices', () => {
    const selected = { [key]: '1'.repeat(64) };
    expect(conceptReceipt(choices, source, {})).toBeNull();
    expect(conceptReceipt(choices, source, { ...selected, old: source })).toBeNull();
    expect(conceptReceipt(choices, source, { [key]: source })).toBeNull();
    expect(conceptReceipt(choices, undefined, selected)).toBeNull();
    expect(conceptReceipt(choices, 'bad', selected)).toBeNull();
    expect(conceptReceipt([], source, {})).toBeNull();
  });

  it('shows every matching field and avoids repeating the first list item as a template', () => {
    const shared = field('DeliveryDate', { semanticId: choices[0].id });
    render(<Harness elements={[
      field('Order', { modelType: 'SubmodelElementCollection', elements: [shared] }),
      field('Lines', {
        modelType: 'SubmodelElementList', items: [shared, shared], itemTemplate: shared,
      }),
      field('Other', { semanticId: choices[0].id + '-extra' }),
    ]} />);
    expect(screen.getByText('Order / DeliveryDate')).toBeVisible();
    expect(screen.getByText('Lines / Item 1')).toBeVisible();
    expect(screen.getByText('Lines / Item 2')).toBeVisible();
    expect(screen.getAllByText('Semantic ID')).toHaveLength(3);
    expect(screen.queryByText('Other')).toBeNull();
    expect(screen.getByRole('button', { name: 'Continue' })).toBeDisabled();
  });

  it('explains indirect value references, empty lists and nested declarations', () => {
    const id = choices[0].id;
    const nested = field('Position', {
      allowedValues: [{ value: 'Axis', valueId: id }, { value: 'Plane', valueId: 'urn:other' }],
    });
    const children = [
      field('Feature', { modelType: 'Entity', statements: [nested] }),
      field('Link', { modelType: 'AnnotatedRelationshipElement', annotations: [
        field('Accuracy', { supplementalSemanticIds: [id] }),
      ] }),
      field('Messages', {
        modelType: 'SubmodelElementList', items: [], semanticIdListElement: id,
        itemTemplate: field('Demo', { semanticId: id }),
      }),
      field('Calibrate', { modelType: 'Operation',
        inputVariables: [field('Target', { valueId: id })],
        outputVariables: [field('Result', { semanticId: id })],
        inoutputVariables: [field('Mode', { semanticId: id })],
      }),
    ];
    render(<Harness elements={children} />);
    expect(screen.getByText('Feature / Position')).toBeVisible();
    expect(screen.getByText('Allowed value “Axis”')).toBeVisible();
    expect(screen.queryByText(/Plane/)).toBeNull();
    expect(screen.getByText('Link / Accuracy')).toBeVisible();
    expect(screen.getByText('Supplemental semantic ID')).toBeVisible();
    expect(screen.getByText('List element semantic ID')).toBeVisible();
    expect(screen.getByText('Messages / Item template')).toBeVisible();
    expect(screen.getByText('Calibrate / Input / Target')).toBeVisible();
    expect(screen.getByText('Calibrate / Output / Result')).toBeVisible();
    expect(screen.getByText('Calibrate / Input and output / Mode')).toBeVisible();
    expect(screen.getByText('Value ID')).toBeVisible();
  });

  it('keeps unresolved references visible and never infers a choice from a similar ID', () => {
    const nearMatch = field('Name', { semanticId: choices[0].id.toUpperCase() });
    render(<Harness elements={[nearMatch]} />);
    expect(screen.getByText(/Check the original package for other uses/)).toBeVisible();
    expect(screen.getByRole('button', { name: 'Continue' })).toBeDisabled();
    for (const radio of screen.getAllByRole('radio')) expect(radio).not.toBeChecked();
  });

  it('starts blank, shows the differences and carries only reviewed hashes', () => {
    render(<Harness />);
    const next = screen.getByRole('button', { name: 'Continue' });
    expect(next).toBeDisabled();
    expect(screen.getByText('"First"')).toBeVisible();
    expect(screen.getByText('"Second"')).toBeVisible();
    const options = screen.getAllByRole('radio');
    expect(options).toHaveLength(2);
    fireEvent.click(options[1]);
    expect(next).toBeEnabled();
    expect(JSON.parse(screen.getByTestId('data').textContent ?? '{}')).toEqual({ [key]: '1'.repeat(64) });
    fireEvent.click(screen.getByRole('button', { name: 'Clear concept choices' }));
    expect(next).toBeDisabled();
    expect(options[1]).not.toBeChecked();
  });

  it('refuses another template or stale options and leaves ordinary forms alone', () => {
    expect(reviewedDefinitions(undefined, undefined)).toBe(true);
    expect(reviewedDefinitions([], { other: 'x' })).toBe(false);
    expect(reviewedDefinitions(choices, { [key]: 'other' })).toBe(false);
    expect(reviewedDefinitions(choices, { [key]: choices[0].options[0].sha256, old: 'x' })).toBe(false);
  });
});

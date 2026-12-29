import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { FormProvider, useForm } from 'react-hook-form';
import { afterEach, describe, expect, it, vi } from 'vitest';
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

function Harness() {
  const form = useForm<SubmodelFormData>({ defaultValues: { elements: {} } });
  const selected = form.watch('metadata.conceptSelections');
  return (
    <FormProvider {...form}>
      <ConceptReview choices={choices} templateSha256={source} />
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

import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { FormProvider, useForm } from 'react-hook-form';
import { afterEach, describe, expect, it } from 'vitest';
import type { SubmodelFormData } from '../types/aas-elements';
import { reviewedDefinitions } from '../utils/reviewedDefinitions';
import { ConceptReview } from './ConceptReview';

const key = 'b'.repeat(64);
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
      <ConceptReview choices={choices} />
      <button type="button" disabled={!reviewedDefinitions(choices, selected)}>Continue</button>
      <output data-testid="data">{JSON.stringify(selected)}</output>
    </FormProvider>
  );
}

afterEach(cleanup);

describe('concept definition decisions', () => {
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

import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { FormProvider, useForm } from 'react-hook-form';
import { afterEach, expect, it, vi } from 'vitest';
import SemanticField from './SemanticField';

vi.mock('./SemanticLookupModal', () => ({
  default: ({
    onApply,
    givenSemanticId,
  }: {
    onApply: (id: string) => void;
    givenSemanticId?: string;
  }) => (
    <button type="button" title={givenSemanticId} onClick={() => onApply('0173-1#02-AAO677#004')}>
      Pick
    </button>
  ),
}));
afterEach(cleanup);

let read: () => unknown;
function Harness({ value, given }: { value?: string | null; given?: string }) {
  const form = useForm({ defaultValues: { field: value } });
  read = () => form.getValues('field');
  return (
    <FormProvider {...form}>
      <SemanticField name="field" given={given} />
    </FormProvider>
  );
}
const button = (name: string) => screen.queryByRole('button', { name });

it('keeps the identifier of a template: it can be restored, never cleared', () => {
  render(<Harness given="urn:template" />);
  expect(screen.getByText('urn:template')).toBeTruthy();
  expect(button('Clear')).toBeNull();
  expect(button('Restore')).toBeNull();
  fireEvent.click(button('Look up')!);
  // The lookup asks before it replaces this one.
  expect(button('Pick')).toHaveAttribute('title', 'urn:template');
  fireEvent.click(button('Pick')!);
  expect(read()).toBe('0173-1#02-AAO677#004');
  expect(screen.getByText('Differs from the template or file')).toBeTruthy();
  fireEvent.click(button('Restore')!);
  expect(read()).toBe('urn:template');
  expect(screen.queryByText('Differs from the template or file')).toBeNull();
});

it('clears an identifier the template left open', () => {
  render(<Harness value="urn:mine" />);
  fireEvent.click(button('Clear')!);
  expect(read()).toBeNull();
  expect(screen.getByText('No semantic ID')).toBeTruthy();
});

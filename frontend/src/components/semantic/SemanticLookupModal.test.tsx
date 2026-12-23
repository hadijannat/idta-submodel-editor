import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import SemanticLookupModal from './SemanticLookupModal';
import { FormOptionsContext, DEFAULT_FORM_OPTIONS } from '../AASRenderer/FormOptionsContext';
import type { Props } from '../../semantic/ConceptLookup';

let given: Props;
vi.mock('../../semantic/ConceptLookup', () => ({
  default: (props: Props) => {
    given = props;
    return (
      <form onSubmit={(event) => event.preventDefault()}>
        <button type="submit">Submit a reason</button>
      </form>
    );
  },
}));

beforeEach(() => {
  // jsdom does not implement native modal dialogs in every supported runtime.
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
    this.querySelector('button')!.focus();
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
});
afterEach(() => {
  cleanup();
  Reflect.deleteProperty(HTMLDialogElement.prototype, 'showModal');
  Reflect.deleteProperty(HTMLDialogElement.prototype, 'close');
});

const submitted = vi.fn((event: React.FormEvent) => event.preventDefault());
function Field() {
  const [open, setOpen] = useState(false);
  return (
    <FormOptionsContext.Provider value={{ ...DEFAULT_FORM_OPTIONS, templateFile: '/file.aasx' }}>
      <form onSubmit={submitted}>
        <button type="button" onClick={() => setOpen(true)}>
          Look up
        </button>
        {open && (
          <SemanticLookupModal
            onClose={() => setOpen(false)}
            onApply={() => {}}
            currentSemanticId="urn:now"
            givenSemanticId="urn:template"
          />
        )}
      </form>
    </FormOptionsContext.Provider>
  );
}

it('returns the focus to the button that opened it', () => {
  render(<Field />);
  const opener = screen.getByRole('button', { name: 'Look up' });
  opener.focus();
  fireEvent.click(opener);
  expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Close' }));
  expect(given).toMatchObject({
    current: 'urn:now',
    given: 'urn:template',
    project: { file: '/file.aasx' },
  });
  act(() => given.onApply!('urn:new'));
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(document.activeElement).toBe(opener);
});

it('does not submit the form around the field', () => {
  render(<Field />);
  fireEvent.click(screen.getByRole('button', { name: 'Look up' }));
  fireEvent.click(screen.getByRole('button', { name: 'Submit a reason' }));
  expect(submitted).not.toHaveBeenCalled();
});

import { act, cleanup, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useEditorFocus, type FocusRequest } from './useEditorFocus';

let ask: (key: string) => void;
let setMarkings: (value: boolean) => void;
const scrolled = vi.fn();

function Page() {
  const [request, setRequest] = useState<FocusRequest>({ key: '', sequence: 0 });
  const [markings, showMarkings] = useState(false);
  ask = (key) => setRequest((last) => ({ key, sequence: last.sequence + 1 }));
  setMarkings = showMarkings;
  useEditorFocus(request, 'files:' + markings);
  return (
    <>
      <input id="studio-CompanyLogo" aria-label="Logo" />
      <input id="studio-submodels[0].id" aria-label="Nameplate ID" />
      <input id="studio-id" aria-label="Wrong ID" />
      <details>
        <summary>More</summary>
        <details>
          <summary>Certificate</summary>
          <input id="studio-DateOfIssue" aria-label="Date of issue" />
        </details>
      </details>
      <input id="element-1-0-2" aria-label="By element ID" />
      <div data-tree="element-1-3">
        <input hidden />
        <input aria-label="By tree position" />
      </div>
      {markings ? (
        <input key="picker" id="studio-MarkingFile" aria-label="Marking file" />
      ) : (
        <button key="add" id="studio-MarkingFile">
          Add marking
        </button>
      )}
      {markings && <input id="studio-TypeOfConformityRegulation" aria-label="Regulation" />}
    </>
  );
}

beforeEach(() => {
  scrolled.mockClear();
  Element.prototype.scrollIntoView = scrolled;
  render(<Page />);
});
afterEach(cleanup);

describe('useEditorFocus', () => {
  it('does nothing without a request', () => {
    expect(document.activeElement).toBe(document.body);
    expect(scrolled).not.toHaveBeenCalled();
  });

  it('scrolls to the named field before focusing it', () => {
    act(() => ask('CompanyLogo'));
    expect(screen.getByLabelText('Logo')).toHaveFocus();
    expect(scrolled).toHaveBeenCalledWith({ block: 'center', behavior: 'instant' });
  });

  it('finds a field of another submodel by its last path segment', () => {
    act(() => ask('submodels[1].ContactInformation.CompanyLogo'));
    expect(screen.getByLabelText('Logo')).toHaveFocus();
  });

  it('keeps the position in a submodel ID so each ID field stays distinct', () => {
    act(() => ask('submodels[0].id'));
    expect(screen.getByLabelText('Nameplate ID')).toHaveFocus();
  });

  it('opens every collapsed group around a nested field', () => {
    act(() => ask('DateOfIssue'));
    expect(screen.getByLabelText('Date of issue')).toHaveFocus();
    expect([...document.querySelectorAll('details')].map((group) => group.open)).toEqual([
      true,
      true,
    ]);
  });

  it('finds a model element by its ID or by the first visible input at its tree position', () => {
    act(() => ask('element-1-0-2'));
    expect(screen.getByLabelText('By element ID')).toHaveFocus();
    act(() => ask('element-1-3'));
    expect(screen.getByLabelText('By tree position')).toHaveFocus();
  });

  it('returns to the same field when the request is repeated', () => {
    act(() => ask('CompanyLogo'));
    screen.getByLabelText('Nameplate ID').focus();
    act(() => ask('CompanyLogo'));
    expect(screen.getByLabelText('Logo')).toHaveFocus();
    expect(scrolled).toHaveBeenCalledTimes(2);
  });

  it('leaves focus where the user moved it when the layout changes', () => {
    act(() => ask('CompanyLogo'));
    const add = screen.getByRole('button', { name: 'Add marking' });
    add.focus();
    act(() => setMarkings(true));
    expect(screen.getByLabelText('Logo')).not.toHaveFocus();
    expect(scrolled).toHaveBeenCalledTimes(1);
    act(() => setMarkings(false));
    expect(screen.getByLabelText('Logo')).not.toHaveFocus();
    expect(scrolled).toHaveBeenCalledTimes(1);
  });

  it('continues to the control that replaces the one it focused', () => {
    act(() => ask('MarkingFile'));
    expect(screen.getByRole('button', { name: 'Add marking' })).toHaveFocus();
    act(() => setMarkings(true));
    expect(screen.getByLabelText('Marking file')).toHaveFocus();
  });

  it('waits for a field that appears with a later layout', () => {
    act(() => ask('TypeOfConformityRegulation'));
    expect(document.activeElement).toBe(document.body);
    act(() => setMarkings(true));
    expect(screen.getByLabelText('Regulation')).toHaveFocus();
  });
});

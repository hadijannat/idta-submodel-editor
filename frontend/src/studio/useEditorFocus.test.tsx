// SPDX-License-Identifier: MPL-2.0
import { act, cleanup, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useEditorFocus, type FocusRequest } from './useEditorFocus';

let ask: (key: string) => void;
let setMarkings: (value: boolean) => void;
const scrolled = vi.fn();
const scrollIntoView = Element.prototype.scrollIntoView;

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
      <div data-tree="element-1-4">
        <select aria-label="Choice by tree position" />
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
  scrolled.mockReset();
  Element.prototype.scrollIntoView = scrolled;
  render(<Page />);
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  if (scrollIntoView) Element.prototype.scrollIntoView = scrollIntoView;
  else Reflect.deleteProperty(Element.prototype, 'scrollIntoView');
});

describe('useEditorFocus', () => {
  it('does nothing without a request', () => {
    expect(document.activeElement).toBe(document.body);
    expect(scrolled).not.toHaveBeenCalled();
  });

  it('scrolls to the named field before focusing it', () => {
    const focused: Element[] = [];
    scrolled.mockImplementationOnce(() => focused.push(document.activeElement!));
    const focus = vi.spyOn(HTMLElement.prototype, 'focus');
    act(() => ask('CompanyLogo'));
    // The jump has already placed the field. Focus must not scroll a second time.
    expect(focus.mock.calls).toEqual([[{ preventScroll: true }]]);
    expect(screen.getByLabelText('Logo')).toHaveFocus();
    expect(scrolled).toHaveBeenCalledWith({ block: 'center', behavior: 'instant' });
    expect(scrolled.mock.contexts).toEqual([screen.getByLabelText('Logo')]);
    expect(focused).toEqual([document.body]);
  });

  it('finds a field of another submodel by its last path segment', () => {
    act(() => ask('submodels[1].ContactInformation.CompanyLogo'));
    expect(screen.getByLabelText('Logo')).toHaveFocus();
  });

  it('prefers the field named by the whole key, so each submodel ID stays distinct', () => {
    act(() => ask('submodels[0].id'));
    expect(screen.getByLabelText('Nameplate ID')).toHaveFocus();
    act(() => ask('submodels[7].id'));
    expect(screen.getByLabelText('Wrong ID')).toHaveFocus();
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
    act(() => ask('element-1-4'));
    expect(screen.getByLabelText('Choice by tree position')).toHaveFocus();
  });

  it('searches the page only for keys that are plain tree positions', () => {
    const search = vi.spyOn(document, 'querySelector');
    act(() => ask('element-1-3"], input'));
    act(() => ask('element-9-9'));
    expect(search.mock.calls).toEqual([
      ['[data-tree="element-9-9"] input:not([hidden]), [data-tree="element-9-9"] select'],
    ]);
    expect(document.activeElement).toBe(document.body);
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

  it('returns to a field that is removed and shown again', () => {
    act(() => setMarkings(true));
    act(() => ask('TypeOfConformityRegulation'));
    screen.getByLabelText('Logo').focus();
    act(() => setMarkings(false));
    expect(screen.getByLabelText('Logo')).toHaveFocus();
    act(() => setMarkings(true));
    expect(screen.getByLabelText('Regulation')).toHaveFocus();
    expect(scrolled).toHaveBeenCalledTimes(2);
  });
});

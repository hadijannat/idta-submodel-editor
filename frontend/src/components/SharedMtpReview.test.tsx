// SPDX-License-Identifier: MPL-2.0
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, renderHook, screen } from '@testing-library/react';

import { useSubmodelForm } from '../hooks/useSubmodelForm';

import { SharedMtpReview } from './SharedMtpReview';

const proposal = { path: '/aasx/Example.aml', companionId: 'urn:other' };
const templateSha256 = 'a'.repeat(64);
const href = 'https://supplier.example.invalid/orders/pump.mtp';
const semanticId = 'https://admin-shell.io/vdi/2658/1/0/MTPSUCLib/ModuleTypePackage';
const current = { value: href, contentType: 'application/mtp', semanticId };
const decision = { templateSha256, companionId: proposal.companionId, href };

describe('Shared MTP link', () => {
  afterEach(cleanup);

  it('requires an explicit decision for both references and can undo it', () => {
    const onChange = vi.fn();
    const props = { proposal, templateSha256, current, onChange };
    const screenView = render(<SharedMtpReview {...props} />);
    expect(onChange).not.toHaveBeenCalled();
    expect(screen.getByText('urn:other')).toBeInTheDocument();
    expect(screen.getByText(href)).toBeInTheDocument();
    expect(screen.queryByRole('link')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /use this link in both/i }));
    expect(onChange).toHaveBeenCalledWith(decision);
    screenView.rerender(<SharedMtpReview {...props} stored={decision} />);
    expect(screen.getByRole('status')).toHaveTextContent('reviewed');
    fireEvent.click(screen.getByRole('button', { name: /clear shared link/i }));
    expect(onChange).toHaveBeenLastCalledWith(undefined);
  });

  it.each([
    { current: { ...current, value: 'https://supplier.example.invalid/next.mtp' } },
    { current: { ...current, contentType: 'text/plain' } },
    { current: { ...current, semanticId: 'urn:other' } },
    { current: { ...current, occurrences: [{ value: href }] } },
    { templateSha256: 'b'.repeat(64) },
    { proposal: { ...proposal, companionId: 'urn:changed' } },
    { proposal: undefined },
  ])('invalidates an old decision when source, target or link changes', (change) => {
    const props = { proposal, templateSha256, current, stored: decision, onChange: vi.fn(), ...change };
    render(<SharedMtpReview {...props} />);
    expect(screen.getByRole('alert')).toHaveTextContent('Clear');
    expect(screen.queryByRole('button', { name: /use this link in both/i })).toBeNull();
    expect(props.onChange).not.toHaveBeenCalled();
  });

  it.each([proposal.path, href + '?key=no', href + '#fragment', 'http://site.example/pump.mtp',
    'https://user:pass@remote.example/pump.mtp', 'https://site.example/folder/../pump.mtp',
    'https://site.example/note.txt', href + '\n',
  ])('withholds approval for unsupported links', (value) => {
    render(<SharedMtpReview {...{ proposal, templateSha256, current: { ...current, value }, onChange: vi.fn() }} />);
    expect(screen.queryByRole('button', { name: /use this link in both/i })).toBeNull();
    expect(screen.getByText(/plain HTTPS/)).toBeInTheDocument();
  });

  it('keeps exactly the reviewed link through validation and drops a cleared decision', async () => {
    const { result } = renderHook(() => useSubmodelForm({ initialSchema: {
      submodelId: 'urn:example:mtp', idShort: 'ModuleTypePackage', semanticId: null,
      description: null, administration: null, supplementaryFiles: [], templateSha256,
      sharedMtpFile: proposal,
      elements: [{
        idShort: 'MTPFile', modelType: 'File', value: proposal.path, semanticId,
        contentType: 'application/mtp', cardinality: '[1]', category: null,
        description: null, semanticLabel: null, qualifiers: [],
      }],
    } }));
    const { form } = result.current;
    const valid = vi.fn();
    const invalid = vi.fn();
    await act(async () => {
      form.setValue('elements.MTPFile.value', href);
      form.setValue('metadata.sharedMtpLink', decision);
      await form.handleSubmit(valid, invalid)();
    });
    expect(valid).toHaveBeenCalledOnce();
    expect(valid.mock.calls[0][0].metadata.sharedMtpLink).toEqual(decision);
    expect(valid.mock.calls[0][0].elements.MTPFile).toMatchObject(current);
    await act(async () => {
      form.setValue('metadata.sharedMtpLink', { ...decision, extra: true });
      await form.handleSubmit(valid, invalid)();
    });
    expect(invalid).toHaveBeenCalledOnce();
    expect(valid).toHaveBeenCalledOnce();
    await act(async () => {
      form.setValue('metadata.sharedMtpLink', undefined);
      await form.handleSubmit(valid, invalid)();
    });
    expect(valid).toHaveBeenCalledTimes(2);
    expect(valid.mock.calls[1][0].metadata.sharedMtpLink).toBeUndefined();
  });

  it('does not add an unrelated action to ordinary templates', () => {
    const { container } = render(<SharedMtpReview onChange={vi.fn()} />);
    expect(container).toBeEmptyDOMElement();
  });
});

import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { FileField } from '../src/studio/FileField';
import type { Draft, Element, FilePart } from '../src/studio/types';

afterEach(cleanup);

const draft: Draft = {
  id: 'draft',
  label: 'Line',
  rev: 1,
  updated: 1,
  environment: {},
  files: [],
  citations: [],
  history: [],
  buyer: null,
  format: 'aasx-json',
  target: '3.1',
};
const base: Element = { modelType: 'File', idShort: 'Manual' };
function edit(accept = true) {
  const change = vi.fn(() => accept);
  const component = (el: Element, d = draft) => (
    <FileField title="Manual" draft={d} el={el} onChange={change} />
  );
  const view = render(component(base));
  fireEvent.click(screen.getByRole('button', { name: 'Use an external link' }));
  const address = screen.getByLabelText('URL');
  const media = screen.getByLabelText('Media type if known');
  const submit = (value: string) => {
    fireEvent.change(address, { target: { value } });
    fireEvent.click(screen.getByRole('button', { name: 'Apply link' }));
  };
  return {
    change,
    address,
    media,
    submit,
    rerender: (file: Element, d?: Draft) => view.rerender(component(file, d)),
  };
}

it.each([
  'http://?x',
  'https://#fragment',
  'http:///missing-host',
  'https://:80',
  'https://:123@host.example/file',
  'https://@host.example/file',
  'https://user@host.example',
  'https://station.example:',
  'https://station.example:0',
  'https://station.example:65536',
  'https://[bad',
  'https://example.org\\file',
  'https://example.org/a b',
  'https://example.org/bad\u0001path',
  'https://example.org/bad\u007fpath',
  'file:///manual.pdf',
])('rejects invalid external file addresses such as %s without a draft change', (value) => {
  const { submit, change, address, media } = edit();
  submit(value);
  expect(change).not.toHaveBeenCalled();
  expect(address).toHaveAccessibleDescription(/absolute web link/);
  expect(media).not.toHaveAttribute('aria-invalid', 'true');
});

it.each([
  'https://[::1]:8443/a%20b.pdf?c=1#d',
  'HTTP://station.local:8080/a',
  'https://münchen.example/ä@1',
])('preserves the supplier spelling in %s', (value) => {
  const { submit, change } = edit();
  submit(value);
  expect(change).toHaveBeenCalledWith(undefined, { value, media: '' });
  expect(screen.queryByLabelText('URL')).toBeNull();
});

it('reports a draft rejection without blaming a valid address or media type', () => {
  const { submit, change, address, media } = edit(false);
  const value = 'https://station.example/manual.pdf';
  fireEvent.change(media, { target: { value: 'application/pdf' } });
  submit(value);
  expect(change).toHaveBeenCalledWith(undefined, { value, media: 'application/pdf' });
  expect(screen.getByRole('alert')).toHaveTextContent('could not be saved');
  expect(screen.getByRole('button', { name: 'Apply link' })).toHaveAccessibleDescription(
    /could not be saved/
  );
  expect(address).toHaveValue(value);
  for (const control of [address, media]) {
    expect(control).not.toHaveAttribute('aria-invalid', 'true');
    expect(control).not.toHaveAccessibleDescription(/could not be saved/);
  }
  fireEvent.change(media, { target: { value: '' } });
  expect(screen.queryByRole('alert')).toBeNull();
});

it('keeps unsaved link text through unrelated edits but resets on a media-only history change', () => {
  const { rerender, address, change } = edit();
  const url = 'https://station.example/unsaved.pdf';
  fireEvent.change(address, { target: { value: url } });
  rerender({ ...base }, { ...draft, label: 'Different', rev: 2 });
  expect(screen.getByLabelText('URL')).toHaveValue(url);
  rerender({ ...base, contentType: 'application/pdf' });
  expect(screen.queryByLabelText('URL')).toBeNull();
  expect(change).not.toHaveBeenCalled();
});

it('clears a failed attachment only once the link is accepted, even when the value stays the same', async () => {
  const change = vi.fn().mockReturnValueOnce(false).mockReturnValueOnce(true);
  const el = { ...base, value: 'https://example.org/manual.pdf' };
  render(<FileField title="Manual" draft={draft} el={el} onChange={change} />);
  fireEvent.click(screen.getByRole('button', { name: 'Edit link' }));
  const picker = screen.getByLabelText('Replace');
  fireEvent.change(picker, { target: { files: [new File([], 'empty.pdf')] } });
  await screen.findByText(/non-empty file/);
  const apply = screen.getByRole('button', { name: 'Apply link' });
  fireEvent.click(apply);
  expect(picker).toHaveAccessibleDescription(/non-empty file/);
  expect(apply).toHaveAccessibleDescription(/could not be saved/);
  fireEvent.click(apply);
  expect(screen.queryByRole('alert')).toBeNull();
  expect(picker).not.toHaveAttribute('aria-invalid', 'true');
  expect(picker).not.toHaveAttribute('aria-describedby');
  expect(change).toHaveBeenCalledTimes(2);
});

it('does not reapply a pending URL to different bytes with the same name', () => {
  const { rerender, change } = edit();
  const part: FilePart = {
    path: '/aasx/files/manual.pdf',
    role: 'file',
    media: 'application/pdf',
    data: 'YQ==',
    size: 1,
    sha256: 'a'.repeat(64),
  };
  const entry = { ...base, value: part.path, contentType: part.media };
  rerender(entry, { ...draft, files: [part] });
  fireEvent.click(screen.getByRole('button', { name: 'Use an external link' }));
  fireEvent.change(screen.getByLabelText('URL'), {
    target: { value: 'https://example.org/b.pdf' },
  });
  rerender(entry, { ...draft, files: [{ ...part, data: 'Yg==', sha256: 'b'.repeat(64) }] });
  expect(screen.queryByLabelText('URL')).toBeNull();
  expect(change).not.toHaveBeenCalled();
});

it('keeps document handling for a similarly named file outside the guide', () => {
  const el = { ...base, idShort: 'AutomationMLData' };
  const change = vi.fn(() => true);
  render(<FileField title="Artwork" el={el} draft={draft} onChange={change} />);
  expect(screen.getByLabelText('Choose file')).toHaveAttribute(
    'accept',
    '.jpg,.jpeg,.svg,.png,.pdf'
  );
  fireEvent.click(screen.getByRole('button', { name: 'Use an external link' }));
  const value = 'https://example.org/drawing.png';
  fireEvent.change(screen.getByLabelText('URL'), { target: { value } });
  fireEvent.change(screen.getByLabelText('Media type if known'), {
    target: { value: 'image/png' },
  });
  fireEvent.click(screen.getByRole('button', { name: 'Apply link' }));
  expect(change).toHaveBeenCalledWith(undefined, { value, media: 'image/png' });
});

it('describes an imported project media mismatch without blaming a valid address', () => {
  const el = {
    modelType: 'File',
    idShort: 'AutomationMLData',
    value: 'https://example.org/station.aml',
    contentType: 'image/png',
  };
  render(
    <FileField
      title="Station"
      draft={draft}
      el={el}
      field={{ element: base, minimum: 1, plantFile: true }}
      onChange={() => false}
    />
  );
  fireEvent.click(screen.getByRole('button', { name: 'Edit link' }));
  const address = screen.getByLabelText('URL');
  const media = screen.getByLabelText('Media type if known');
  expect(address).toHaveAccessibleDescription(/Check the declared media type/);
  expect(address).not.toHaveAttribute('aria-invalid', 'true');
  expect(media).toHaveAttribute('aria-invalid', 'true');
  fireEvent.change(media, { target: { value: 'application/xml' } });
  fireEvent.click(screen.getByRole('button', { name: 'Apply link' }));
  expect(screen.getByRole('button', { name: 'Apply link' })).toHaveAccessibleDescription(
    /could not be saved/
  );
  expect(address).not.toHaveAttribute('aria-invalid', 'true');
  expect(media).not.toHaveAttribute('aria-invalid', 'true');
  expect(screen.getByRole('button', { name: 'Replace' })).toHaveAttribute('aria-invalid', 'true');
});

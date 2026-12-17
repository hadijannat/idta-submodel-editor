import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { draft, quickStarts } from '../../tests/studioFixtures';
import ImportData from './ImportData';
import { Datasheet } from './Datasheet';
import type { Sheet } from './types';

const methods = (['showModal', 'close'] as const).map((name) => ({
  name,
  original: Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, name),
}));

beforeEach(() => {
  for (const { name } of methods) {
    Object.defineProperty(HTMLDialogElement.prototype, name, {
      configurable: true,
      value: function (this: HTMLDialogElement) {
        this.open = name === 'showModal';
      },
    });
  }
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  for (const { name, original } of methods) {
    if (original) Object.defineProperty(HTMLDialogElement.prototype, name, original);
    else Reflect.deleteProperty(HTMLDialogElement.prototype, name);
  }
});

const sheet: Sheet = { columns: ['Product'], rows: [['Pump']], sha256: 'a'.repeat(64) };
const importer = () =>
  render(
    <ImportData
      catalogue={quickStarts}
      drafts={[]}
      prefs={{ locale: 'en', buyers: [], mappings: [] }}
      close={vi.fn()}
      apply={vi.fn()}
    />
  );
const choose = (label: string, ...files: File[]) => {
  fireEvent.change(screen.getByLabelText(label, { selector: 'input' }), { target: { files } });
};
function pending() {
  let finish!: (response: Response) => void;
  const response = new Promise<Response>((resolve) => {
    finish = resolve;
  });
  const send = vi.fn<(url: string, options: RequestInit) => Promise<Response>>(() => response);
  vi.stubGlobal('fetch', send);
  return { send, finish };
}

describe('Supplier Studio file imports', () => {
  it('aborts an older spreadsheet when a replacement is dropped', async () => {
    const { send, finish } = pending();
    const view = importer();
    choose('Choose spreadsheet', new File(['old'], 'old.csv'));
    await waitFor(() => expect(send).toHaveBeenCalledOnce());
    send.mockResolvedValueOnce(Response.json(sheet));
    fireEvent.drop(view.container.querySelector('.drop')!, {
      dataTransfer: { files: [new File(['new'], 'new.csv')] },
    });
    await screen.findByText('new.csv');
    const signal = send.mock.calls[0][1].signal;
    await act(async () => {
      finish(Response.json({ ...sheet, columns: ['Old heading'] }));
    });
    expect(screen.queryByText('Old heading')).toBeNull();
    expect(signal?.aborted).toBe(true);
  });

  it.each(['separator', 'attachment', 'mapping'])(
    'can cancel a pending %s read before changing sheets',
    async (operation) => {
      const { send, finish } = pending();
      send.mockResolvedValueOnce(Response.json(sheet));
      importer();
      choose('Choose spreadsheet', new File(['data'], 'pump.csv'));
      await screen.findByText('pump.csv');
      let finishMapping!: (value: string) => void;
      if (operation === 'mapping') {
        const file = new File(['{}'], 'map.json');
        const text = vi.fn(
          () =>
            new Promise<string>((resolve) => {
              finishMapping = resolve;
            })
        );
        Object.defineProperty(file, 'text', { value: text });
        choose('Load mapping', file);
        await waitFor(() => expect(text).toHaveBeenCalledOnce());
      } else {
        if (operation === 'separator') fireEvent.click(screen.getByText('Semicolon'));
        else choose('Add files', new File(['a'], 'first.pdf'));
        await waitFor(() => expect(send).toHaveBeenCalledTimes(2));
      }
      const clear = screen.getByRole('button', { name: 'Change sheet' });
      expect(clear).toBeDisabled();
      fireEvent.click(clear);
      expect(screen.getByText('pump.csv')).toBeInTheDocument();
      fireEvent.click(screen.getByRole('button', { name: 'Cancel read' }));
      expect(clear).toBeEnabled();
      expect(screen.getByText('pump.csv')).toBeInTheDocument();
      expect(screen.getByText('Semicolon')).toHaveAttribute('aria-pressed', 'false');
      fireEvent.click(clear);
      expect(screen.getByText('Choose spreadsheet')).toBeInTheDocument();
      expect(screen.queryByText('Reading files…')).toBeNull();
      if (operation !== 'mapping') expect(send.mock.calls[1][1].signal?.aborted).toBe(true);
      send.mockResolvedValueOnce(Response.json({ ...sheet, columns: ['New product'] }));
      choose('Choose spreadsheet', new File(['new'], 'new.csv'));
      await screen.findByText('new.csv');
      await act(async () => {
        if (operation === 'mapping') finishMapping('{');
        else
          finish(
            Response.json(operation === 'separator' ? sheet : { path: '/first.pdf', data: 'YQ==' })
          );
      });
      expect(screen.getByText('new.csv')).toBeInTheDocument();
      expect(screen.queryByText('pump.csv')).toBeNull();
      expect(screen.queryByText(/first\.pdf/)).toBeNull();
      expect(screen.queryByText(/does not match the sheet/)).toBeNull();
    }
  );

  it('stops a group of attachments when the dialog unmounts', async () => {
    const { send, finish } = pending();
    send.mockResolvedValueOnce(Response.json(sheet));
    const view = importer();
    choose('Choose spreadsheet', new File(['data'], 'pump.csv'));
    await screen.findByText('pump.csv');
    choose('Add files', new File(['a'], 'first.pdf'), new File(['b'], 'second.pdf'));
    await waitFor(() => expect(send).toHaveBeenCalledTimes(2));
    const signal = send.mock.calls[1][1].signal;
    view.unmount();
    await act(async () => {
      finish(Response.json({ path: '/first.pdf', data: 'YQ==' }));
    });
    expect(signal?.aborted).toBe(true);
    expect(send).toHaveBeenCalledTimes(2);
  });

  it('aborts a pending PDF on close before reading the late response body', async () => {
    const { send, finish } = pending();
    const mutate = vi.fn();
    const view = render(
      <Datasheet d={draft('Pump')} catalogue={quickStarts} close={vi.fn()} mutate={mutate} />
    );
    choose('Choose PDF', new File(['pdf'], 'guide.pdf'));
    await waitFor(() => expect(send).toHaveBeenCalledOnce());
    view.unmount();
    const late = Response.json({ pages: [{ page: 1, text: 'Serial: ABC' }] });
    await act(async () => {
      finish(late);
    });
    expect(send.mock.calls[0][1].signal?.aborted).toBe(true);
    expect(late.bodyUsed).toBe(false);
  });

  it('clears evidence on page change and keeps a refused confirmation available', async () => {
    const { send } = pending();
    send.mockResolvedValueOnce(
      Response.json({
        pages: [
          { page: 1, text: 'Serial: A123' },
          { page: 2, text: 'City: Aachen' },
        ],
        sha256: 'b'.repeat(64),
      })
    );
    const mutate = vi.fn(() => false);
    const close = vi.fn();
    render(<Datasheet d={draft('Pump')} catalogue={quickStarts} close={close} mutate={mutate} />);
    choose('Choose PDF', new File(['pdf'], 'guide.pdf'));
    fireEvent.click(await screen.findByText('Serial: A123'));
    const confirm = screen.getByRole('button', { name: 'Confirm value' });
    expect(confirm).toBeEnabled();
    fireEvent.change(screen.getByLabelText('Source page'), { target: { value: '1' } });
    expect(confirm).toBeDisabled();
    expect(mutate).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText('City: Aachen'));
    fireEvent.click(confirm);
    expect(mutate).toHaveBeenCalledOnce();
    expect(close).not.toHaveBeenCalled();
    expect(screen.getByLabelText('Value to confirm')).toHaveValue('Aachen');
    expect(screen.getByText(/did not accept/)).toBeInTheDocument();
  });
});

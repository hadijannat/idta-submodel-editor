// SPDX-License-Identifier: MPL-2.0
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import StudioWeb from './StudioWeb';
import { signIn } from '../shared/signIn';

vi.mock('../shared/signIn', () => ({ signIn: vi.fn() }));
function Editor() {
  return (
    <label>
      Draft
      <input defaultValue="original" />
    </label>
  );
}

const config = {
  issuer: 'https://login.example.org/realms/site',
  clientId: 'web',
  audience: 'api',
};
const identity = {
  workspace: 'a'.repeat(64),
  roles: ['author'],
  expires: Math.floor(Date.now() / 1000) + 600,
};
const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

beforeEach(() => {
  // jsdom provides the element but omits the native modal methods.
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  vi.mocked(signIn).mockResolvedValue({ token: 'test-session', until: Date.now() + 60_000 });
  vi.stubGlobal('fetch', vi.fn());
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  Reflect.deleteProperty(HTMLDialogElement.prototype, 'showModal');
  Reflect.deleteProperty(HTMLDialogElement.prototype, 'close');
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

async function enter() {
  const button = await screen.findByRole('button', { name: 'Sign in' });
  await waitFor(() => expect(button).toBeEnabled());
  fireEvent.click(button);
}

it('preserves edits when the session expires and configuration is unavailable at re-entry', async () => {
  vi.mocked(fetch)
    .mockResolvedValueOnce(reply(config))
    .mockResolvedValueOnce(reply(identity))
    .mockResolvedValueOnce(reply({}, 503))
    .mockResolvedValueOnce(reply(config))
    .mockResolvedValueOnce(reply(identity));
  render(<StudioWeb Editor={Editor} />);
  const button = await screen.findByRole('button', { name: 'Sign in' });
  await waitFor(() => expect(button).toBeEnabled());
  vi.useFakeTimers();
  await act(async () => {
    fireEvent.click(button);
  });
  const input = screen.getByRole('textbox');
  fireEvent.change(input, { target: { value: 'important changes' } });
  await act(async () => {
    await vi.advanceTimersByTimeAsync(61000);
  });
  vi.useRealTimers();
  expect(input).not.toBeVisible();
  expect(screen.getByRole('heading', { name: 'Workspace locked' })).toBeVisible();
  fireEvent.click(await screen.findByRole('button', { name: 'Try again' }));
  vi.mocked(signIn).mockResolvedValue({ token: 'new-session', until: Date.now() + 60_000 });
  await enter();
  expect(await screen.findByRole('textbox')).toHaveValue('important changes');
});

it('does not render a workspace for a valid identity without a Studio role', async () => {
  vi.mocked(fetch).mockResolvedValueOnce(reply(config)).mockResolvedValueOnce(reply({}, 403));
  render(<StudioWeb Editor={Editor} />);
  await enter();
  expect(await screen.findByRole('alert')).toHaveTextContent('no Studio role');
  expect(screen.queryByRole('textbox')).toBeNull();
});

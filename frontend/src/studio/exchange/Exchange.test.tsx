import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import Exchange, { type Candidate } from './Exchange';
import { findLogin } from './api';
import { signIn, type Session } from '../../shared/signIn';
import { refusal } from './words';
import { useState } from 'react';
import { download } from '../downloads';
import { Language } from '../locale';
import type { Overview, Proposal, Revision, Stage, StageName, StageState } from './types';

vi.mock('../../shared/signIn', () => ({ signIn: vi.fn() }));
vi.mock('../downloads', () => ({ download: vi.fn() }));

const REV = 'a'.repeat(64);
const OLD = 'b'.repeat(64);
const names: StageName[] = [
  'stored',
  'discoverable',
  'offered',
  'negotiated',
  'transferred',
  'verified',
  'withdrawn',
];
const stages = (states: Partial<Record<StageName, StageState>>, more: Partial<Stage> = {}) =>
  names.map((stage) => ({
    stage,
    state: states[stage] ?? 'none',
    ...(states[stage] ? { at: 1_766_000_000 } : {}),
    ...(['confirmed', 'lost', 'replaced'].includes(states[stage] ?? '')
      ? { evidence: { sha256: 'digest-' + stage } }
      : {}),
    ...(states[stage] === 'failed' ? more : {}),
  })) as Stage[];
const revision = (change: Partial<Revision> = {}): Revision => ({
  revision: REV,
  stages: stages({ stored: 'confirmed' }),
  current: true,
  canWithdraw: true,
  until: null,
  ...change,
});
const proposal = (change: Partial<Proposal> = {}): Proposal => ({
  id: 'c'.repeat(64),
  state: 'proposed',
  by: 'ann',
  at: 1_766_000_000,
  revision: REV,
  shell: 'urn:shell',
  replaces: null,
  terms: {
    provider: 'supplier',
    recipient: 'buyer',
    policy: 'recipient-equality/1',
  },
  product: {
    sha256: 'd1',
    size: 2048,
    format: 'aasx-json',
    target: '3.1',
    exceptions: [],
  },
  order: { sha256: 'd2' },
  events: [{ event: 'proposed', by: 'ann', at: 1_766_000_000 }],
  ...change,
});
let state: Overview;
let asked: { path: string; init: RequestInit }[];
let refuse: { status: number; message: string } | null;
const last = () => asked[asked.length - 1].path;
const posts = () => asked.filter((a) => a.init.method === 'POST');

function Page({ candidate, close = () => {} }: { candidate?: Candidate; close?: () => void }) {
  const [session, setSession] = useState<Session | null>({
    token: 'tok',
    until: 0,
  });
  const login = {
    issuer: 'https://id.test',
    clientId: 'studio',
    audience: 'x',
  };
  return <Exchange access={{ login, session, setSession }} candidate={candidate} close={close} />;
}
const button = (name: string | RegExp) => screen.findByRole('button', { name });
/** A server that does not answer until the request is given up. */
const never = (_: unknown, init?: RequestInit) =>
  new Promise<Response>((_resolve, reject) =>
    init!.signal!.addEventListener('abort', () => reject(new DOMException('', 'AbortError')))
  );

beforeEach(() => {
  asked = [];
  refuse = null;
  state = {
    person: 'bob',
    may: { propose: true, approve: true },
    terms: proposal().terms,
    environment: 'lab',
    connected: true,
    proposals: [],
    revisions: [],
    skipped: 0,
    more: 0,
  };
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init: RequestInit) => {
      const path = url.split('/api/exchange')[1];
      asked.push({ path, init });
      if (refuse && init.method === 'POST')
        return new Response(JSON.stringify({ message: refuse.message }), {
          status: refuse.status,
        });
      if (/\/(product|order)$/.test(path)) return new Response('bytes');
      return new Response(JSON.stringify(structuredClone(state)));
    })
  );
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.resetAllMocks();
});

describe('exchange', () => {
  it('labels the lab and shows each stage by itself with its evidence', async () => {
    state.revisions = [
      revision({
        stages: stages({
          stored: 'confirmed',
          discoverable: 'confirmed',
          offered: 'lost',
          negotiated: 'reconciling',
          transferred: 'failed',
        }),
      }),
    ];
    render(<Page />);
    expect(screen.getByText(/participants are fictional/)).toBeInTheDocument();
    const list = await screen.findByRole('list');
    const shown = within(list)
      .getAllByRole('listitem')
      .map((li) => li.textContent);
    expect(shown).toHaveLength(6);
    expect(shown[0]).toMatch(/Stored in the repositoryConfirmed · \d.*digest-stored/);
    expect(shown[2]).toMatch(/Offered.*Remote state lost · was confirmed/);
    expect(shown[3]).toMatch(/Contract agreed.*Pending reconciliation/);
    expect(shown[4]).toMatch(/Transferred.*Failed.*log of the worker/);
    expect(shown[5]).toMatch(/Verified by the recipient.*Not started/);
  });

  it('lets a second person approve exactly the shown terms, with a reason', async () => {
    state.proposals = [proposal()];
    render(<Page />);
    fireEvent.click(await button(/^Approve…/));
    const confirm = await button('Approve this revision');
    expect(confirm).toBeDisabled();
    fireEvent.change(screen.getByLabelText('Reason'), {
      target: { value: ' Checked ' },
    });
    fireEvent.click(confirm);
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0].path).toBe(`/proposals/${proposal().id}/decision`);
    expect(JSON.parse(String(posts()[0].init.body))).toEqual({
      decision: 'approved',
      reason: 'Checked',
      terms: proposal().terms,
    });
    expect(new Headers(posts()[0].init.headers).get('authorization')).toBe('Bearer tok');
  });

  it('gives an approver the exact files', async () => {
    state.proposals = [proposal()];
    render(<Page />);
    fireEvent.click(await button('Buyer request'));
    await waitFor(() => expect(download).toHaveBeenCalled());
    expect(asked.some((a) => a.path.endsWith('/order'))).toBe(true);
    expect(vi.mocked(download).mock.calls[0][0]).toMatch(/request\.json$/);
  });

  it.each([
    ['the author', { person: 'ann' }, /Someone else has to approve/],
    ['a reader', { may: { propose: false, approve: false } }, /may not approve/],
  ])('offers no decision to %s', async (_, change, words) => {
    Object.assign(state, change);
    state.proposals = [proposal()];
    render(<Page />);
    expect(await screen.findByText(words)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Approve/ })).toBeNull();
  });

  it('explains a refusal and keeps it on screen after the state was read again', async () => {
    state.proposals = [proposal()];
    refuse = { status: 409, message: 'Refused: terms changed.' };
    render(<Page />);
    fireEvent.click(await button(/^Approve…/));
    fireEvent.change(screen.getByLabelText('Reason'), {
      target: { value: 'ok' },
    });
    fireEvent.click(await button('Approve this revision'));
    expect(await screen.findByText(/recipient or the policy has changed/)).toBeInTheDocument();
    expect(asked[asked.length - 1].path).toBe('/overview');
  });

  it('hides everything when a permission is removed, and asks for a new sign-in', async () => {
    state.proposals = [proposal()];
    render(<Page />);
    await button(/^Approve…/);
    vi.mocked(fetch).mockImplementation(async () => new Response('{}', { status: 403 }));
    fireEvent.click(await button('Buyer request'));
    expect((await screen.findAllByText(/permission was removed/)).length).toBe(1);
    expect(screen.queryByText('urn:shell')).toBeNull();
    vi.mocked(fetch).mockImplementation(async () => new Response('{}', { status: 401 }));
    fireEvent.click(await button('Try again'));
    expect(await button('Sign in')).toBeEnabled();
  });

  it('signs in from the dialog', async () => {
    vi.mocked(signIn).mockResolvedValue({ token: 'new', until: 0 });
    render(<Page />);
    fireEvent.click(await button('Forget sign-in'));
    fireEvent.click(await button('Sign in'));
    expect(await screen.findByText('Nothing published yet.')).toBeInTheDocument();
    const last = new Headers(asked[asked.length - 1].init.headers);
    expect(last.get('authorization')).toBe('Bearer new');
  });

  it('proposes the checked bytes with the original request', async () => {
    const data = new Uint8Array([1, 2, 3]);
    render(<Page candidate={{ name: 'pump.aasx', sha256: 'digest', data }} />);
    const propose = await button('Propose for approval');
    expect(propose).toBeDisabled();
    const input = document.querySelector<HTMLInputElement>('input[type=file]')!;
    const large = new File([new Uint8Array(65 * 1024)], 'big.json');
    fireEvent.change(input, { target: { files: [large] } });
    expect(await screen.findByText(/at most 64 KB/)).toBeInTheDocument();
    expect(propose).toBeDisabled();
    const request = new File(['{ }'], 'order.json');
    fireEvent.change(input, { target: { files: [request] } });
    fireEvent.click(propose);
    expect(await screen.findByText(/Another person can approve/)).toBeInTheDocument();
    const form = posts()[0].init.body as FormData;
    expect(await (form.get('original') as File).text()).toBe('{ }');
    expect((form.get('file') as File).size).toBe(3);
    // Every rule of the Policy Builder that nobody enforces here stays away.
    expect(JSON.parse(await (form.get('policy') as File).text())).toEqual({
      access_type: 'restricted',
    });
  });

  it('proposes a fixed end of access and shows it in universal time', async () => {
    const data = new Uint8Array([1]);
    render(<Page candidate={{ name: 'pump.aasx', sha256: 'digest', data }} />);
    const propose = await button('Propose for approval');
    const request = new File(['{ }'], 'order.json');
    fireEvent.change(document.querySelector('input[type=file]')!, {
      target: { files: [request] },
    });
    expect(propose).toBeEnabled();
    expect(screen.getByText(/No fixed end/)).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText('Until a fixed time'));
    expect(propose).toBeDisabled(); // no end chosen yet
    fireEvent.change(screen.getByLabelText(/Access ends/), {
      target: { value: '2027-01-31T13:00' },
    });
    const until = new Date('2027-01-31T13:00').toISOString().slice(0, 19) + 'Z';
    expect(screen.getByText(until)).toBeInTheDocument();
    expect(screen.getByText('recipient-until/1')).toBeInTheDocument();
    fireEvent.click(propose);
    await waitFor(() => expect(posts()).toHaveLength(1));
    const form = posts()[0].init.body as FormData;
    expect(JSON.parse(await (form.get('policy') as File).text())).toEqual({
      access_type: 'restricted',
      valid_until: until,
    });
  });

  it('approves the end of access that was shown', async () => {
    const terms = {
      provider: 'supplier',
      recipient: 'buyer',
      policy: 'recipient-until/1',
      until: '2027-01-31T12:00:00Z',
    };
    state.proposals = [proposal({ terms })];
    render(<Page />);
    expect(await screen.findByText(terms.until)).toBeInTheDocument();
    fireEvent.click(await button(/^Approve…/));
    fireEvent.change(screen.getByLabelText('Reason'), {
      target: { value: 'ok' },
    });
    fireEvent.click(await button('Approve this revision'));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(JSON.parse(String(posts()[0].init.body)).terms).toEqual(terms);
  });

  it('says that a third participant was refused only where a real step proved it', async () => {
    const steps = {
      discoverable: 'confirmed',
      offered: 'confirmed',
      withdrawn: 'confirmed',
    } as const;
    const shown = stages(steps);
    shown[1].evidence = { denied: true };
    shown[2].evidence = { offerId: 'o' };
    shown[6].evidence = { offer: 'withdrawn' };
    state.revisions = [revision({ stages: shown })];
    const { unmount } = render(<Page />);
    expect(await screen.findByText(/searched for it and found nothing/)).toBeInTheDocument();
    expect(screen.getByText(/was shown none/)).toBeInTheDocument();
    expect(screen.getByText(/Neither the recipient nor/)).toBeInTheDocument();
    unmount();
    state.revisions = [revision({ stages: stages(steps) })]; // as a simulated worker reports
    render(<Page />);
    await screen.findByRole('list');
    expect(screen.queryByText(/third participant/)).toBeNull();
  });

  const PAST = '2020-01-01T00:00:00Z';
  const FUTURE = '2099-01-01T00:00:00Z';
  /** The text of the only revision with these stages and this end. */
  async function card(made: Partial<Revision>) {
    state.revisions = [revision(made)];
    state.proposals = [proposal({ state: 'carried out' })];
    const { unmount } = render(<Page />);
    const text = (await screen.findByRole('article', { name: /^Revision/ })).textContent!;
    const buttons = screen.queryAllByRole('button').map((b) => b.textContent);
    unmount();
    return { text, buttons };
  }

  it('offers no request after the end, whenever the former one was ended', async () => {
    const retry = 'e'.repeat(64);
    const failed = stages({ stored: 'confirmed', negotiated: 'failed' }, { retry });
    // The connector ended it long before the end, and only now the end has passed.
    failed[3].at = Date.parse(PAST) / 1000 - 60;
    const after = await card({ stages: failed, until: PAST });
    expect(after.text).toMatch(/nobody can ask again/);
    expect(after.buttons).not.toContain('Ask again');
    expect(after.buttons).toContain('Withdraw…');
    const before = await card({ stages: failed, until: FUTURE });
    expect(before.text).toMatch(/An approver can ask again/);
    expect(before.buttons).toContain('Ask again');
  });

  it('does not publish again after the end', async () => {
    const lost = stages({ offered: 'lost' });
    const again = 'Publish approved revision';
    expect((await card({ stages: lost, until: PAST })).buttons).not.toContain(again);
    expect((await card({ stages: lost, until: FUTURE })).buttons).toContain(again);
  });

  it('says what a step after the end means', async () => {
    const at = (made: Partial<Record<StageName, StageState>>) => {
      const got = stages(made);
      got.forEach((s) => s.state === 'failed' && (s.at = Date.parse(PAST) / 1000));
      return got;
    };
    const stored = await card({ stages: at({ stored: 'failed' }), until: PAST });
    expect(stored.text).toMatch(/ended before this step was done/);
    const received = await card({ stages: at({ transferred: 'failed' }), until: PAST });
    expect(received.text).toMatch(/If the transfer had begun, the recipient may have the file/);
  });

  it('claims access and listing only where they exist', async () => {
    const live = stages({ discoverable: 'confirmed', offered: 'confirmed' });
    expect((await card({ stages: live, until: FUTURE })).text).toMatch(/can get the file until/);
    for (const offered of ['none', 'failed', 'lost'] as const) {
      const { text } = await card({ stages: stages({ offered }), until: FUTURE });
      expect(text).toMatch(/Access is approved until/);
      expect(text).not.toMatch(/can get the file/);
    }
    expect((await card({ stages: live, until: PAST })).text).toMatch(
      /ended on .*stays listed.*Publish a new revision/
    );
    const former = stages({ discoverable: 'replaced', offered: 'confirmed' });
    const { text } = await card({ stages: former, until: PAST, current: false });
    expect(text).toMatch(/approved access ended on/);
    expect(text).not.toMatch(/stays listed|Publish a new/);
    const gone = stages({ discoverable: 'ended', offered: 'ended', withdrawn: 'confirmed' });
    expect((await card({ stages: gone, until: PAST })).text).not.toMatch(/approved access ended/);
  });

  it('does not offer to approve or publish what has already ended', async () => {
    const terms = { ...state.terms, policy: 'recipient-until/1', until: PAST };
    state.proposals = [proposal({ terms })];
    const { unmount } = render(<Page />);
    expect(await screen.findByText(/an approver has to reject it first/)).toBeInTheDocument();
    expect(await button('Reject…')).toBeEnabled();
    expect(screen.queryByRole('button', { name: 'Approve…' })).toBeNull();
    unmount();
    state.proposals = [proposal({ terms, state: 'approved' })];
    render(<Page />);
    await screen.findByText(/end of access has passed/);
    expect(screen.getByText('Approval no longer valid')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Publish approved revision' })).toBeNull();
  });

  it('survives every value a date field gives while someone types', async () => {
    const data = new Uint8Array([1]);
    render(<Page candidate={{ name: 'pump.aasx', sha256: 'digest', data }} />);
    const propose = await button('Propose for approval');
    fireEvent.change(document.querySelector('input[type=file]')!, {
      target: { files: [new File(['{ }'], 'order.json')] },
    });
    fireEvent.click(screen.getByLabelText('Until a fixed time'));
    expect(screen.getByText('Choose a time below.')).toBeInTheDocument();
    expect(screen.queryByText(/No fixed end/)).toBeNull();
    const field = screen.getByLabelText(/Access ends/) as HTMLInputElement;
    // jsdom clears such a value, Chromium does not.
    field.type = 'text';
    for (const value of ['20271-01-31T13:00', '202713-01-31T00:00', '0002-01-31T13:00']) {
      fireEvent.change(field, { target: { value } });
      expect(propose).toBeDisabled();
    }
    expect(screen.getByText('Choose a time in the future.')).toBeInTheDocument();
    fireEvent.change(field, { target: { value: '2099-01-31T13:00' } });
    expect(propose).toBeEnabled();
    expect(screen.queryByText('Choose a time in the future.')).toBeNull();
  });

  it('withdraws only after a reason, and says what cannot be recalled', async () => {
    state.revisions = [revision()];
    render(<Page />);
    fireEvent.click(await button('Withdraw…'));
    expect(screen.getByText(/Copies the buyer already has stay/)).toBeInTheDocument();
    expect(posts()).toHaveLength(0);
    fireEvent.change(screen.getByLabelText('Reason'), {
      target: { value: 'Wrong value' },
    });
    fireEvent.click(await button('Withdraw this revision'));
    await waitFor(() => expect(posts()[0]?.path).toBe(`/revisions/${REV}/withdraw`));
  });

  it('asks again for a request that a connector ended', async () => {
    const retry = 'e'.repeat(64);
    state.revisions = [
      revision({
        stages: stages({ stored: 'confirmed', negotiated: 'failed' }, { retry }),
      }),
    ];
    render(<Page />);
    expect(await screen.findByText(/An approver can ask again/)).toBeTruthy();
    fireEvent.click(await button('Ask again'));
    fireEvent.change(screen.getByLabelText('Why ask again?'), {
      target: { value: 'Collision' },
    });
    fireEvent.click(screen.getAllByRole('button', { name: 'Ask again' }).pop()!);
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(JSON.parse(String(posts()[0].init.body))).toEqual({
      reason: 'Collision',
      operation: retry,
    });
  });

  it('publishes again after a restart, but never while an outcome is open', async () => {
    state.proposals = [proposal({ state: 'carried out' })];
    state.revisions = [revision({ stages: stages({ stored: 'confirmed', offered: 'lost' }) })];
    const { unmount } = render(<Page />);
    fireEvent.click(await button('Publish approved revision'));
    await waitFor(() => expect(posts()[0]?.path).toBe(`/proposals/${proposal().id}/publish`));
    unmount();
    state.revisions = [
      revision({ stages: stages({ stored: 'reconciling', offered: 'lost' }) }),
      revision({
        revision: OLD,
        current: false,
        stages: stages({ stored: 'replaced' }),
      }),
    ];
    render(<Page />);
    expect(await screen.findByText('Earlier revision')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Publish approved revision' })).toBeNull();
  });

  it('follows a running step after a reload, then looks for decisions of others', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    state.revisions = [revision({ stages: stages({ transferred: 'waiting' }) })];
    render(<Page />);
    expect(await screen.findByText(/updates by itself/)).toBeInTheDocument();
    state.revisions = [revision({ stages: stages({ transferred: 'confirmed' }) })];
    await act(() => vi.advanceTimersByTimeAsync(5100));
    expect(screen.queryByText(/updates by itself/)).toBeNull();
    const before = asked.length;
    await act(() => vi.advanceTimersByTimeAsync(20_000));
    expect(asked).toHaveLength(before);
    state.proposals = [proposal()];
    await act(() => vi.advanceTimersByTimeAsync(10_000));
    expect(screen.getByRole('button', { name: /^Approve…/ })).toBeInTheDocument();
  });

  it('shows a lost connection and recovers without help', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    state.revisions = [revision({ stages: stages({ transferred: 'waiting' }) })];
    render(<Page />);
    await screen.findByText(/updates by itself/);
    vi.mocked(fetch).mockRejectedValueOnce(new TypeError('offline'));
    await act(() => vi.advanceTimersByTimeAsync(5100));
    expect(screen.getByRole('alert')).toHaveTextContent('unavailable');
    await act(() => vi.advanceTimersByTimeAsync(5100));
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('asks a slow server once, and gives up on it after a minute', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    state.revisions = [revision({ stages: stages({ transferred: 'waiting' }) })];
    render(<Page />);
    await screen.findByText(/updates by itself/);
    const before = vi.mocked(fetch).mock.calls.length;
    vi.mocked(fetch).mockImplementationOnce(never);
    await act(() => vi.advanceTimersByTimeAsync(50_000));
    expect(vi.mocked(fetch).mock.calls).toHaveLength(before + 1);
    await act(() => vi.advanceTimersByTimeAsync(16_000));
    expect(screen.getByRole('alert')).toHaveTextContent('unavailable');
    await act(() => vi.advanceTimersByTimeAsync(5_100));
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('shows nothing of the former person to the next one', async () => {
    state.proposals = [proposal()];
    render(<Page />);
    await button(/^Approve…/);
    let answer: (response: Response) => void = () => {};
    vi.mocked(fetch).mockImplementationOnce(() => new Promise((done) => (answer = done)));
    fireEvent.click(await button('Buyer request')); // still running when they leave
    const former = JSON.stringify(state);
    fireEvent.click(await button('Forget sign-in'));
    vi.mocked(signIn).mockResolvedValue({ token: 'new', until: 0 });
    await act(async () => answer(new Response('bytes')));
    vi.mocked(fetch).mockImplementation(async () => new Response('{}', { status: 503 }));
    fireEvent.click(await button('Sign in'));
    expect(await button('Try again')).toBeInTheDocument();
    expect(former).toContain('urn:shell');
    expect(screen.queryByText('urn:shell')).toBeNull();
    expect(screen.queryByText(/Signed in as/)).toBeNull();
  });

  it('leaves no form, file or message of the former person', async () => {
    state.proposals = [proposal()];
    state.revisions = [revision()];
    state.more = 1;
    vi.mocked(signIn).mockResolvedValue({ token: 'eve', until: 0 });
    render(<Page candidate={{ name: 'p.aasx', sha256: 'x', data: new Uint8Array([1]) }} />);
    await button('Propose for approval');
    const file = new File(['{}'], 'order-of-bob.json');
    fireEvent.change(document.querySelector('input[type=file]')!, {
      target: { files: [file] },
    });
    refuse = { status: 409, message: 'Refused: already proposed.' };
    fireEvent.click(await button('Propose for approval'));
    await screen.findByRole('alert');
    fireEvent.click(await button(/^Older revisions/));
    await waitFor(() => expect(last()).toBe('/overview/1'));
    fireEvent.click(await button(/^Approve…/));
    fireEvent.click(await button('Forget sign-in'));
    expect(screen.queryByRole('alert')).toBeNull();
    fireEvent.click(await button('Sign in'));
    expect(await button('Propose for approval')).toBeDisabled();
    expect(screen.queryByText('order-of-bob.json')).toBeNull();
    expect(screen.queryByLabelText('Reason')).toBeNull();
    expect(last()).toBe('/overview');
  });

  it('frees the next sign-in when someone leaves during an unanswered action', async () => {
    state.proposals = [proposal()];
    render(<Page />);
    fireEvent.click(await button(/^Approve…/));
    fireEvent.change(screen.getByLabelText('Reason'), {
      target: { value: 'ok' },
    });
    vi.mocked(fetch).mockImplementationOnce(never);
    fireEvent.click(await button('Approve this revision'));
    fireEvent.click(await button('Forget sign-in'));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Sign in' })).toBeEnabled());
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('ends an action without an answer and shows what the server recorded', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    state.proposals = [proposal()];
    render(<Page />);
    fireEvent.click(await button(/^Approve…/));
    fireEvent.change(screen.getByLabelText('Reason'), {
      target: { value: 'ok' },
    });
    vi.mocked(fetch).mockImplementationOnce(never);
    fireEvent.click(await button('Approve this revision'));
    state.proposals = [];
    await act(() => vi.advanceTimersByTimeAsync(5 * 60_000 + 100));
    expect(screen.getByRole('alert')).toHaveTextContent('unavailable');
    expect(screen.queryByText('urn:shell')).toBeNull();
  });

  it('keeps the chosen page when an older answer arrives late', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    state.revisions = [revision({ stages: stages({ transferred: 'waiting' }) })];
    state.more = 5;
    render(<Page />);
    await screen.findByText(/updates by itself/);
    const late = JSON.stringify(state);
    let answer: (response: Response) => void = () => {};
    vi.mocked(fetch).mockImplementationOnce(() => new Promise((done) => (answer = done)));
    await act(() => vi.advanceTimersByTimeAsync(5_100));
    state.revisions = [revision({ revision: OLD, current: false })];
    fireEvent.click(await button(/^Older revisions/));
    const older = new RegExp('Revision ' + OLD.slice(0, 12));
    await screen.findByRole('article', { name: older });
    await act(async () => answer(new Response(late)));
    expect(screen.getByRole('article', { name: older })).toBeInTheDocument();
  });

  it('gives the next person no late answer of the former one', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    state.proposals = [proposal()];
    render(<Page />);
    await button(/^Approve…/);
    const late = JSON.stringify(state);
    let answer: (response: Response) => void = () => {};
    vi.mocked(fetch).mockImplementationOnce(() => new Promise((done) => (answer = done)));
    await act(() => vi.advanceTimersByTimeAsync(30_100));
    fireEvent.click(await button('Forget sign-in'));
    await act(async () => answer(new Response(late, { status: 401 })));
    expect(screen.queryByRole('alert')).toBeNull(); // they left, nothing has ended
    vi.mocked(signIn).mockResolvedValue({ token: 'eve', until: 0 });
    vi.mocked(fetch).mockImplementation(never);
    fireEvent.click(await button('Sign in'));
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Sign in' })).toBeNull());
    expect(screen.queryByText('urn:shell')).toBeNull();
  });

  it('lets a person cancel a sign-in whose window was closed', async () => {
    let given: AbortSignal | undefined;
    vi.mocked(signIn).mockImplementation(
      (_login, _t, signal) =>
        new Promise((_, reject) => {
          given = signal;
          signal.addEventListener('abort', () => reject(signal.reason));
        })
    );
    render(<Page />);
    fireEvent.click(await button('Forget sign-in'));
    fireEvent.click(await button('Sign in'));
    fireEvent.click(await button('Cancel'));
    expect(given!.aborted).toBe(true);
    expect(await button('Sign in')).toBeEnabled();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('gives the focus back and announces what has changed', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    state.revisions = [revision({ stages: stages({ offered: 'waiting' }) })];
    render(<Page />);
    fireEvent.click(await button('Withdraw…'));
    expect(screen.getByLabelText('Reason')).toHaveFocus();
    fireEvent.click(await button('Cancel'));
    expect(await button('Withdraw…')).toHaveFocus();
    fireEvent.click(await button('Withdraw…'));
    fireEvent.change(screen.getByLabelText('Reason'), {
      target: { value: 'x' },
    });
    state.revisions = [
      revision({
        canWithdraw: false,
        stages: stages({ offered: 'ended', withdrawn: 'waiting' }),
      }),
    ];
    fireEvent.click(await button('Withdraw this revision'));
    await waitFor(() => expect(screen.getByRole('article')).toHaveFocus());
    expect(
      screen.getAllByRole('status').some((s) => /Offered, Ended by withdrawal/.test(s.textContent!))
    ).toBe(true);
  });

  it('leads to older revisions and back', async () => {
    Object.assign(state, { revisions: [revision()], more: 1 });
    render(<Page />);
    const older = await button('Older revisions: 1');
    Object.assign(state, {
      revisions: [revision({ revision: OLD })],
      skipped: 1,
      more: 0,
    });
    fireEvent.click(older);
    fireEvent.click(await button('Newest revisions'));
    await waitFor(() => expect(asked[asked.length - 1].path).toBe('/overview'));
    expect(asked.some((a) => a.path === '/overview/1')).toBe(true);
  });

  it('explains a refusal in both languages', () => {
    const said = 'Refused: operation still leased.';
    expect(refusal(said, (en) => en)).toMatch(/^The approval is stored/);
    expect(refusal(said, (_, de) => de)).toMatch(/^Die Freigabe ist gespeichert/);
    expect(refusal('Something new.', (en) => en)).toBe('Something new.');
  });

  it('is available in German', async () => {
    state.revisions = [revision()];
    render(
      <Language.Provider value="de">
        <Page />
      </Language.Provider>
    );
    expect(await screen.findByText('Im Repository gespeichert')).toBeInTheDocument();
  });
});

describe('without an exchange', () => {
  it.each([
    ['not configured', async () => new Response('{"configured":false}')],
    ['an older server', async () => new Response('{}', { status: 404 })],
    ['offline', () => Promise.reject(new TypeError('offline'))],
  ])('stays hidden: %s', async (_, answer) => {
    vi.mocked(fetch).mockImplementation(answer);
    expect(await findLogin(new AbortController().signal)).toBeNull();
  });
});

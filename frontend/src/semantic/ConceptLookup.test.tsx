// SPDX-License-Identifier: MPL-2.0
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import ConceptLookup, { type Props } from './ConceptLookup';
import { keep } from './session';
import { signIn, type Session } from '../shared/signIn';

vi.mock('../shared/signIn', () => ({ signIn: vi.fn() }));

const PROPERTY = '0173-1#02-AAO677#004';
const MULTI = '0112/2///61360_7#CBA031#001';
const CANARY = 'CANARY licensed definition';

type Answer = unknown | ((url: URL, init: RequestInit) => unknown);
let routes: Record<string, Answer>;
let calls: { path: string; body: string; init: RequestInit }[];

const entry = (canonicalId: string, more = {}) => ({
  provider: 'x',
  kind: 'property',
  canonicalId,
  preferredName: 'Name of ' + canonicalId,
  definition: CANARY,
  ...more,
});
const release = (provider: string) => ({
  provider,
  releaseId: 'r1',
  version: '15.0-synthetic',
  expiresAt: '2030-01-01T00:00:00Z',
  sourceSha256: 'a'.repeat(64),
  status: 'active',
});
/** An entry as the web service route really sends it: texts in all their languages. */
const online = (more = {}) => ({
  canonicalId: PROPERTY,
  kind: 'property',
  preferredName: { de: 'Leistung', en: 'Power' },
  definition: { de: 'Deutscher Text', en: 'English text' },
  datatypeHint: 'REAL_MEASURE',
  unitId: '0173-1#05-AAA153#003',
  allowedValues: [{ value: '1', id: '0173-1#07-AAA001#001', label: 'one' }],
  ...more,
});
/** A licensed release that holds the given identifiers. */
const licensed =
  (...ids: string[]) =>
  (_: URL, init: RequestInit) => {
    const body = JSON.parse(String(init.body));
    const found = body.op === 'search' ? ids : ids.filter((id) => id === body.identifier);
    if (body.op !== 'search' && !found.length) return new Response('{}', { status: 404 });
    return {
      ...release(body.provider),
      results: found.map((id) => entry(id)),
      total: found.length,
      semantic_details: {},
      preview: body.op === 'preview' ? { semanticId: found[0], warnings: [], notes: [] } : null,
    };
  };

beforeEach(() => {
  calls = [];
  routes = {
    '/api/semantic/providers': [],
    '/api/semantic/private/login': { configured: false },
  };
  vi.stubGlobal('fetch', async (input: string, init: RequestInit = {}) => {
    const url = new URL(input, 'http://localhost');
    calls.push({ path: url.pathname, body: String(init.body ?? ''), init });
    const answer = routes[url.pathname];
    if (answer === undefined) return new Response('{}', { status: 503 });
    const value = await new Promise((resolve, reject) => {
      init.signal?.addEventListener('abort', () => reject(init.signal!.reason));
      // Not resolve(promise): that would settle this one, and an abort would do nothing.
      Promise.resolve(typeof answer === 'function' ? answer(url, init) : answer).then(
        resolve,
        reject
      );
    });
    return value instanceof Response ? value : new Response(JSON.stringify(value));
  });
});
afterEach(() => {
  act(() => keep(null));
  cleanup();
  vi.unstubAllGlobals();
});

function signedIn() {
  routes['/api/semantic/private/login'] = {
    configured: true,
    issuer: 'https://id.test',
    clientId: 'c',
    audience: 'a',
  };
  routes['/api/semantic/private/releases'] = {
    providers: [
      { provider: 'eclass', health: 'ready', active: release('eclass') },
      { provider: 'iec_cdd', health: 'unavailable', reason: 'expired', active: null },
    ],
  };
  act(() => keep({ token: 'secret-token', until: Date.now() + 60_000 }));
}
const show = (props: Props = {}) => render(<ConceptLookup {...props} />);
const type = (text: string) =>
  fireEvent.change(screen.getByRole('searchbox'), { target: { value: text } });
const asked = (path: string) => calls.filter((c) => c.path.endsWith(path)).length;
const wait = (ms: number) => act(() => new Promise<void>((r) => setTimeout(r, ms)));
const press = async (name: string | RegExp) => {
  const button = await screen.findByRole('button', { name });
  button.focus();
  fireEvent.click(button);
};
const hit = () => screen.findByRole('button', { name: /Name of/ });
const never = () => new Promise(() => {});
/** An answer that waits until the test lets it go. */
function later<T>(value: T) {
  let go = () => {};
  const answer = new Promise<T>((resolve) => (go = () => resolve(value)));
  return { answer, go };
}
const sources = () => screen.getByRole('list', { name: 'Sources' }).textContent;

describe('concept lookup', () => {
  it.each([PROPERTY, MULTI])('hands on exactly the identifier %s and nothing else', async (id) => {
    signedIn();
    routes['/api/semantic/private/lookup'] = licensed(id);
    const onApply = vi.fn();
    show({ onApply });
    await screen.findByText(/15\.0-synthetic/);
    type('pump');
    fireEvent.click(await screen.findByRole('button', { name: new RegExp('Name of') }));
    expect(await screen.findByText(CANARY)).toBeTruthy();
    fireEvent.click(await screen.findByRole('button', { name: 'Use this identifier' }));
    expect(onApply.mock.calls).toEqual([[id]]);
    expect(JSON.stringify({ ...localStorage, ...sessionStorage })).not.toContain('CANARY');
    expect(JSON.stringify({ ...localStorage, ...sessionStorage })).not.toContain('secret-token');
  });

  it('replaces the identifier of a template only after a second confirmation', async () => {
    signedIn();
    routes['/api/semantic/private/lookup'] = licensed(PROPERTY);
    const onApply = vi.fn();
    show({ onApply, current: MULTI, given: MULTI });
    await screen.findByText(/15\.0-synthetic/);
    type('pump');
    fireEvent.click(await screen.findByRole('button', { name: new RegExp('Name of') }));
    const use = (await screen.findByRole('button', {
      name: 'Use this identifier',
    })) as HTMLButtonElement;
    expect(use.disabled).toBe(true);
    fireEvent.click(use);
    expect(onApply).not.toHaveBeenCalled();
    const sure = screen.getByRole('checkbox', { name: /Replace the identifier given/ });
    expect(within(sure.closest('label')!).getByText(MULTI)).toBeTruthy();
    fireEvent.click(sure);
    fireEvent.click(use);
    expect(onApply).toHaveBeenCalledWith(PROPERTY);
  });

  it('offers nothing to apply where concepts can only be read', async () => {
    signedIn();
    routes['/api/semantic/private/lookup'] = licensed(PROPERTY);
    show({ current: PROPERTY, given: PROPERTY });
    expect(await screen.findByText(CANARY)).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Use this identifier/ })).toBeNull();
  });

  it('says why a source is not asked, and does not ask it', async () => {
    signedIn();
    routes['/api/semantic/private/lookup'] = licensed();
    show();
    const sources = await screen.findByRole('list', { name: 'Sources' });
    await within(sources).findByText('The licence period of the release has ended');
    type('pump');
    expect(await screen.findByText(/Nothing found in: ECLASS · 15\.0-synthetic$/)).toBeTruthy();
    expect(calls.some((c) => c.body.includes('iec_cdd'))).toBe(false);
  });

  it('never reports a failed source as an empty result', async () => {
    signedIn();
    routes['/api/semantic/private/lookup'] = () => new Response('{}', { status: 503 });
    show();
    await screen.findByText(/15\.0-synthetic/);
    type('pump');
    expect((await screen.findByRole('alert')).textContent).toMatch(/incomplete: ECLASS/);
    expect(screen.queryByText(/Nothing found/)).toBeNull();
  });

  it('does not claim a search without any source', async () => {
    show();
    expect(await screen.findByText('No dictionary can be searched at the moment.')).toBeTruthy();
    type('pump');
    expect(screen.queryByText(/Nothing found/)).toBeNull();
  });

  it('drops a refused sign-in and asks for a new one', async () => {
    signedIn();
    routes['/api/semantic/private/releases'] = () => new Response('{}', { status: 401 });
    show();
    expect(
      await screen.findByRole('button', { name: 'Sign in for licensed dictionaries' })
    ).toBeTruthy();
    expect(screen.getAllByText('Sign in to search it')).toHaveLength(2);
    expect(screen.getByText('Your sign-in has ended. Sign in again.')).toBeTruthy();
  });

  it('never offers another spelling as an exact match', async () => {
    const other = 'https://example.test/other';
    routes['/api/semantic/providers'] = [{ id: 'eclass', label: 'Public', status: 'ready' }];
    routes['/api/semantic/resolve'] = { entry: entry(PROPERTY) };
    show({ current: other });
    expect(await screen.findByText(/No available source has this identifier/)).toBeTruthy();
    expect(asked('/apply-preview')).toBe(0);
  });

  it('asks the web service only after a confirmation, and once', async () => {
    signedIn();
    routes['/api/semantic/private/lookup'] = licensed();
    routes['/api/semantic/providers'] = [
      { id: 'eclass_online', label: 'ECLASS online', status: 'ready' },
    ];
    routes['/api/semantic/private/online/status'] = {
      providers: [{ provider: 'eclass', health: 'ready', release: '15.0', remainingDaily: 5 }],
    };
    routes['/api/semantic/private/online'] = {
      entry: online(),
      release: '15.0',
      cached: false,
    };
    show();
    await screen.findByText(/15\.0-synthetic/);
    type(PROPERTY);
    await screen.findByText(/Nothing found in/);
    const send = (await screen.findByRole('button', { name: 'Send request' })) as HTMLButtonElement;
    expect(send.disabled).toBe(true);
    expect(asked('/private/online')).toBe(0);
    expect(asked('/semantic/search')).toBe(0);
    const sure = screen.getByRole('checkbox', { name: /Ask for exactly/ });
    fireEvent.click(sure);
    // The confirmation counts for this identifier only.
    type(PROPERTY.replace('004', '005'));
    expect(send.disabled).toBe(true);
    type(PROPERTY);
    fireEvent.click(send);
    await waitFor(() => expect(asked('/private/online')).toBe(1));
    const sent = calls.find((c) => c.path.endsWith('/private/online'))!;
    expect(JSON.parse(sent.body)).toEqual({
      provider: 'eclass',
      identifier: PROPERTY,
      release: '15.0',
      confirm: true,
    });
    expect(await screen.findByText(/requested now/)).toBeTruthy();
    expect(send.disabled).toBe(true);
  });

  it('finds the concepts of a product without any dictionary', async () => {
    const concepts = [{ modelType: 'ConceptDescription', id: PROPERTY }];
    routes['/api/semantic/project/lookup'] = (_: URL, init: RequestInit) => {
      const body = JSON.parse(String(init.body));
      expect(body.conceptDescriptions).toEqual(concepts);
      return body.identifier
        ? { entry: entry(PROPERTY), preview: { semanticId: PROPERTY, warnings: [], notes: [] } }
        : { results: [entry(PROPERTY)], total: 1 };
    };
    show({ project: { concepts }, current: PROPERTY, given: PROPERTY });
    expect(await screen.findByText(/not checked against a dictionary/)).toBeTruthy();
  });
});

describe('licensed text and the sign-in', () => {
  const PUBLIC = { id: 'open', label: 'Public', status: 'ready' };

  it('goes at once with the sign-in, also while another source is still asked', async () => {
    signedIn();
    routes['/api/semantic/private/lookup'] = licensed(PROPERTY);
    routes['/api/semantic/providers'] = [PUBLIC];
    routes['/api/semantic/search'] = { results: [], total: 0 };
    routes['/api/semantic/resolve'] = () => new Response('{}', { status: 404 });
    show({ current: PROPERTY });
    await screen.findByText(CANARY);
    type('pump');
    await hit();
    routes['/api/semantic/resolve'] = never;
    routes['/api/semantic/search'] = never;
    fireEvent.click(screen.getByRole('button', { name: 'Forget sign-in' }));
    expect(document.body.textContent).not.toMatch(/CANARY|Name of/);
    expect(screen.getByRole('button', { name: /^Sign in for/ })).toBeTruthy();
    // Nor does it claim that nobody has the identifier before the others answered.
    expect(screen.queryByText(/No available source/)).toBeNull();
    expect(document.body.innerHTML).not.toContain('secret-token');
  });

  it('goes when the sign-in ends by itself', async () => {
    signedIn();
    routes['/api/semantic/private/lookup'] = licensed(PROPERTY);
    act(() => keep({ token: 'short', until: Date.now() + 400 }));
    show({ current: PROPERTY });
    await screen.findByText(CANARY);
    await wait(450);
    expect(screen.queryByText(CANARY)).toBeNull();
    expect(screen.getByRole('button', { name: /^Sign in for/ })).toBeTruthy();
  });

  it('is not shown to the next person', async () => {
    signedIn();
    routes['/api/semantic/private/lookup'] = licensed(PROPERTY);
    show();
    await screen.findByText(/15\.0-synthetic/);
    type('pump');
    fireEvent.click(await hit());
    await screen.findByText(CANARY);
    routes['/api/semantic/private/lookup'] = never;
    act(() => keep({ token: 'other', until: Date.now() + 60_000 }));
    await wait(400);
    expect(sources()).toContain('15.0-synthetic');
    expect(document.body.textContent).not.toMatch(/CANARY|Name of|AAO677/);
  });

  it('does not leave behind which licensed concept was open', async () => {
    signedIn();
    routes['/api/semantic/private/lookup'] = licensed(PROPERTY);
    show();
    await screen.findByText(/15\.0-synthetic/);
    type('pump');
    fireEvent.click(await hit());
    await screen.findByText(CANARY);
    fireEvent.click(screen.getByRole('button', { name: 'Forget sign-in' }));
    await wait(20);
    expect(document.body.textContent).not.toContain(PROPERTY);
    expect(screen.getByRole('searchbox')).toHaveValue('');
    expect(screen.queryByText(/sign-in has ended/)).toBeNull();
  });

  it('shows the next person no release before the server names it', async () => {
    signedIn();
    show();
    await screen.findByText(/15\.0-synthetic/);
    routes['/api/semantic/private/releases'] = never;
    act(() => keep({ token: 'other', until: Date.now() + 60_000 }));
    expect(sources()).not.toContain('synthetic');
  });

  it.each([['search'], ['preview']])('ends if the server refuses it during a %s', async (op) => {
    signedIn();
    const answers = licensed(PROPERTY);
    routes['/api/semantic/private/lookup'] = (url: URL, init: RequestInit) =>
      JSON.parse(String(init.body)).op === op
        ? new Response('{}', { status: 401 })
        : answers(url, init);
    show();
    await screen.findByText(/15\.0-synthetic/);
    type('pump');
    if (op === 'preview') fireEvent.click(await hit());
    expect(await screen.findByRole('button', { name: /^Sign in for/ })).toBeTruthy();
    expect(screen.queryByText(/Did not answer/)).toBeNull();
  });

  it('is not ended by a late refusal of the former person', async () => {
    signedIn();
    const late = later(new Response('{}', { status: 401 }));
    routes['/api/semantic/private/releases'] = () => late.answer;
    show();
    await wait(20);
    routes['/api/semantic/private/releases'] = { providers: [] };
    // The answer is on its way already, so it cannot be cancelled any more.
    vi.spyOn(AbortController.prototype, 'abort').mockImplementation(() => {});
    act(() => keep({ token: 'other', until: Date.now() + 60_000 }));
    late.go();
    await wait(20);
    vi.restoreAllMocks();
    expect(screen.getByRole('button', { name: 'Forget sign-in' })).toBeTruthy();
  });

  it('keeps a sign-in that is valid for longer than a timer can wait', () => {
    vi.useFakeTimers();
    try {
      const timer = vi.spyOn(globalThis, 'setTimeout');
      signedIn();
      const month = 30 * 86_400_000;
      act(() => keep({ token: 'long', until: Date.now() + month }));
      // A browser fires a timer above this value at once.
      for (const [, delay] of timer.mock.calls) expect(delay).toBeLessThan(2 ** 31);
      const { unmount } = show();
      const out = () => screen.queryByRole('button', { name: 'Forget sign-in' });
      expect(out()).toBeTruthy();
      act(() => void vi.advanceTimersByTime(month - 1000));
      expect(out()).toBeTruthy();
      act(() => void vi.advanceTimersByTime(1000));
      expect(out()).toBeNull();
      unmount();
    } finally {
      // In this order: the spy stands in front of the clock of the test.
      vi.restoreAllMocks();
      vi.useRealTimers();
    }
  });

  it('never sends cookies', async () => {
    signedIn();
    routes['/api/semantic/private/lookup'] = licensed(PROPERTY);
    show({ current: PROPERTY });
    await screen.findByText(CANARY);
    expect(calls.length).toBeGreaterThan(3);
    for (const { init } of calls) expect(init.credentials).toBe('omit');
  });
});

describe('what each source says', () => {
  it('names a release that cannot be used, and does not ask it again', async () => {
    signedIn();
    // The list still calls the release active. That must not go round in circles.
    routes['/api/semantic/private/lookup'] = () => new Response('{}', { status: 409 });
    show({ current: PROPERTY });
    expect((await screen.findByRole('alert')).textContent).toMatch(
      /release cannot be used now: ECLASS$/
    );
    expect(sources()).toMatch(/ECLASS · 15\.0-syntheticIts release cannot be used now/);
    expect(document.body.textContent).not.toMatch(/No available source|Did not answer/);
    await wait(400);
    expect(asked('/private/lookup')).toBe(1);
    expect(asked('/private/releases')).toBe(2);
  });

  it('says that only the others lack an identifier, and why the release has ended', async () => {
    signedIn();
    routes['/api/semantic/providers'] = [{ id: 'open', label: 'Public', status: 'ready' }];
    routes['/api/semantic/resolve'] = () => new Response('{}', { status: 404 });
    routes['/api/semantic/private/lookup'] = () => {
      routes['/api/semantic/private/releases'] = {
        providers: [{ provider: 'eclass', health: 'unavailable', reason: 'expired', active: null }],
      };
      return new Response('{}', { status: 409 });
    };
    show({ current: PROPERTY });
    expect(await screen.findByText(/^The other sources do not have/)).toBeTruthy();
    await waitFor(() => expect(sources()).toMatch(/ECLASSThe licence period/));
    expect(screen.getByRole('alert').textContent).toMatch(/cannot be used now: ECLASS$/);
    expect(screen.queryByText(/No available source/)).toBeNull();
  });

  it.each([
    [503, 2],
    [200, 0],
  ])('answers a sign-in route with status %i by %i silent dictionaries', async (status, rows) => {
    routes['/api/semantic/private/login'] = () => new Response('{"configured":false}', { status });
    show();
    await wait(20);
    expect(
      within(screen.getByRole('list', { name: 'Sources' })).queryAllByText('Did not answer')
    ).toHaveLength(rows);
    if (rows) expect(sources()).toMatch(/ECLASSDid not answerIEC CDDDid not answer/);
  });

  it('says that an account may not read a dictionary', async () => {
    signedIn();
    routes['/api/semantic/private/releases'] = () => new Response('{}', { status: 403 });
    show();
    expect(await screen.findAllByText('Your account may not read it')).toHaveLength(2);
  });

  it('does not ask a product without concepts', async () => {
    show({ project: { concepts: [] }, current: PROPERTY });
    expect(await screen.findByText('Nothing available here')).toBeTruthy();
    expect(asked('/project/lookup')).toBe(0);
  });

  it('marks fictional examples in the results', async () => {
    routes['/api/semantic/providers'] = [
      { id: 'demo', label: 'Examples', status: 'ready', demo: true },
    ];
    routes['/api/semantic/search'] = { results: [entry(PROPERTY)], total: 1 };
    show();
    await screen.findByText('Examples');
    type('pump');
    expect((await hit()).textContent).toContain('Examples · fictional');
  });

  it('says that a source failed to open a concept, not that it lacks it', async () => {
    signedIn();
    routes['/api/semantic/private/lookup'] = () => new Response('{}', { status: 503 });
    show({ current: PROPERTY });
    expect((await screen.findByRole('alert')).textContent).toMatch(/^Did not answer: ECLASS/);
  });

  it('lists the classes of a property only from a licensed release', async () => {
    signedIn();
    const answers = licensed(PROPERTY);
    routes['/api/semantic/private/lookup'] = (url: URL, init: RequestInit) =>
      JSON.parse(String(init.body)).op === 'suggest'
        ? { results: [], classSuggestions: ['0173-1#01-AAA001#001'] }
        : answers(url, init);
    routes['/api/semantic/providers'] = [{ id: 'open', label: 'Public', status: 'ready' }];
    routes['/api/semantic/resolve'] = { entry: entry(PROPERTY) };
    routes['/api/semantic/apply-preview'] = { semanticId: PROPERTY, warnings: [], notes: [] };
    show({ current: PROPERTY });
    await waitFor(() => expect(screen.getAllByText(CANARY)).toHaveLength(2));
    const list = screen.getByText('Classes with this property').closest('details')!;
    list.open = true;
    fireEvent(list, new Event('toggle'));
    expect(await within(list).findByText('0173-1#01-AAA001#001')).toBeTruthy();
  });
});

describe('answers and questions', () => {
  it('shows no old results for a new question', async () => {
    signedIn();
    routes['/api/semantic/private/lookup'] = licensed(PROPERTY);
    show();
    await screen.findByText(/15\.0-synthetic/);
    type('pump');
    await hit();
    type('valve');
    expect(screen.queryByRole('button', { name: /Name of/ })).toBeNull();
    expect(screen.getByText('Searching…')).toBeTruthy();
  });

  /** Lets an answer arrive although nobody waits for it any more. */
  const deaf = () =>
    vi.spyOn(AbortSignal.prototype, 'addEventListener').mockImplementation(() => {});

  it('ignores a search answer that comes too late', async () => {
    signedIn();
    const listening = deaf();
    const answers = licensed(PROPERTY);
    const late = later(null);
    routes['/api/semantic/private/lookup'] = async (url: URL, init: RequestInit) => {
      if (String(init.body).includes('"slow"')) await late.answer;
      return answers(url, init);
    };
    show();
    await screen.findByText(/15\.0-synthetic/);
    type('slow');
    await wait(350);
    type('fast');
    await hit();
    late.go();
    await wait(20);
    expect(await hit()).toBeTruthy();
    expect(screen.queryByText('Searching…')).toBeNull();
    listening.mockRestore();
  });

  it('ignores the details in a former language that come too late', async () => {
    signedIn();
    const listening = deaf();
    const late = later(null);
    routes['/api/semantic/private/lookup'] = async (_: URL, init: RequestInit) => {
      const { lang } = JSON.parse(String(init.body));
      if (lang === 'en') await late.answer;
      return {
        ...release('eclass'),
        results: [entry(PROPERTY, { definition: 'Text in ' + lang })],
        semantic_details: {},
        preview: null,
      };
    };
    show({ current: PROPERTY });
    await screen.findByText(/15\.0-synthetic/);
    fireEvent.change(screen.getByLabelText('Language'), { target: { value: 'de' } });
    await screen.findByText('Text in de');
    late.go();
    await wait(20);
    expect(screen.getByText('Text in de')).toBeTruthy();
    listening.mockRestore();
  });

  it('asks for an open concept once, however much is typed', async () => {
    signedIn();
    routes['/api/semantic/private/lookup'] = licensed(PROPERTY);
    show();
    await screen.findByText(/15\.0-synthetic/);
    type('pump');
    fireEvent.click(await hit());
    await screen.findByText(CANARY);
    for (const text of ['pumps', 'pumps f', 'pumps fo']) {
      type(text);
      await wait(5);
    }
    expect(calls.filter((c) => c.body.includes('"preview"'))).toHaveLength(1);
  });
});

describe('what a field will cite', () => {
  const OWN = 'https://example.com/ids/Own-power';
  const IRI = 'https://example.com/iri/Own-power';
  /** A concept of the product, with an identifier in which upper and lower case differ. */
  function own(more = {}) {
    routes['/api/semantic/project/lookup'] = (_: URL, init: RequestInit) => {
      expect(JSON.parse(String(init.body)).identifier).toBe(OWN);
      return { entry: entry(OWN, more), preview: null };
    };
    return { project: { concepts: [{ id: OWN }] }, current: OWN, onApply: vi.fn() };
  }
  const use = () => screen.findByRole<HTMLButtonElement>('button', { name: 'Use this identifier' });

  it('asks a release for, and hands on, exactly what is written', async () => {
    signedIn();
    routes['/api/semantic/private/lookup'] = licensed(OWN);
    const onApply = vi.fn();
    show({ onApply });
    await screen.findByText(/15\.0-synthetic/);
    type('pump');
    fireEvent.click(await hit());
    fireEvent.click(await use());
    expect(onApply.mock.calls).toEqual([[OWN]]);
  });

  it('writes the IRI only if a person chooses it', async () => {
    const props = own({ canonicalIri: IRI });
    show({ ...props, current: OWN, given: OWN });
    expect(await screen.findByRole('button', { name: /already cites this/ })).toBeDisabled();
    fireEvent.click(screen.getByRole('radio', { name: 'IRI' }));
    fireEvent.click(screen.getByRole('checkbox', { name: /given by the template/ }));
    fireEvent.click(await use());
    expect(props.onApply.mock.calls).toEqual([[IRI]]);
  });

  it('goes back to the identifier of the template without a second step', async () => {
    signedIn();
    routes['/api/semantic/private/lookup'] = licensed(PROPERTY);
    const onApply = vi.fn();
    show({ onApply, current: MULTI, given: PROPERTY });
    await screen.findByText(/15\.0-synthetic/);
    type('pump');
    fireEvent.click(await hit());
    fireEvent.click(await use());
    expect(onApply.mock.calls).toEqual([[PROPERTY]]);
  });

  it('does not claim that a template gave what may be the choice of a person', async () => {
    signedIn();
    routes['/api/semantic/private/lookup'] = licensed(PROPERTY);
    show({
      onApply: vi.fn(),
      current: MULTI,
      present: [{ type: 'GlobalReference', value: MULTI }],
    });
    await screen.findByText(/15\.0-synthetic/);
    type('pump');
    fireEvent.click(await hit());
    expect(await use()).toBeDisabled();
    const sure = screen.getByRole('checkbox', {
      name: /Replace the identifier this field has now/,
    });
    expect(sure.closest('label')!.textContent).toContain(MULTI);
    expect(screen.queryByText(/given by the template/)).toBeNull();
    fireEvent.click(sure);
    expect(await use()).toBeEnabled();
  });

  it('shows a reference of several keys whole before it is replaced', async () => {
    const props = own();
    show({
      ...props,
      present: [
        { type: 'GlobalReference', value: OWN },
        { type: 'FragmentReference', value: 'part' },
      ],
    });
    // The first key alone is not what the field cites.
    expect(await use()).toBeDisabled();
    const sure = screen.getByRole('checkbox', { name: /Replace the whole present reference/ });
    expect(sure.closest('label')!.textContent).toContain(
      `(GlobalReference)${OWN}, (FragmentReference)part`
    );
    fireEvent.click(sure);
    fireEvent.click(await use());
    expect(props.onApply.mock.calls).toEqual([[OWN]]);
  });
});

describe('the web service', () => {
  function service(answer: unknown) {
    signedIn();
    routes['/api/semantic/private/lookup'] = licensed();
    routes['/api/semantic/private/online/status'] = {
      providers: [{ provider: 'eclass', health: 'ready', release: '15.0', remainingDaily: 5 }],
    };
    routes['/api/semantic/private/online'] = answer;
  }
  const preview = {
    semanticId: PROPERTY,
    elementType: 'Property',
    valueType: 'xs:double',
    warnings: ['Dictionary datatype suggests valueType xs:double'],
    notes: [],
  };
  const answer = { entry: online(), release: '15.0', cached: false };
  const area = () => screen.findByRole('region', { name: 'Web service' });
  async function request() {
    fireEvent.click(await screen.findByRole('checkbox', { name: /Ask for exactly/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Send request' }));
    await screen.findByText(/requested now/);
  }

  it('is offered for the identifier that was typed, not for the one of the field', async () => {
    service(answer);
    show({ current: PROPERTY.replace('004', '001') });
    expect((await area()).textContent).toContain(PROPERTY.replace('004', '001'));
    type(PROPERTY.slice(0, -1));
    expect((await area()).textContent).toContain(PROPERTY.replace('004', '001'));
    type(PROPERTY);
    await request();
    const sent = calls.find((c) => c.path.endsWith('/private/online'))!;
    expect(JSON.parse(sent.body).identifier).toBe(PROPERTY);
  });

  it('is not offered for a part of an identifier', async () => {
    service(answer);
    show();
    await waitFor(() => expect(asked('/online/status')).toBe(1));
    type(PROPERTY.slice(0, -1));
    await screen.findByText(/Nothing found/);
    expect(screen.queryByRole('region', { name: 'Web service' })).toBeNull();
  });

  it('applies its answer after the same comparison as any other source', async () => {
    const slow = later({ ...answer, preview });
    service(() => slow.answer);
    const onApply = vi.fn();
    show({
      onApply,
      current: MULTI,
      given: MULTI,
      field: { elementType: 'Property', valueType: 'xs:string' },
    });
    await screen.findByText(/15\.0-synthetic/);
    type(PROPERTY);
    fireEvent.click(await screen.findByRole('checkbox', { name: /Ask for exactly/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Send request' }));
    // A request that was sent has been paid for, so nothing here gives up on it.
    await wait(30);
    slow.go();
    await screen.findByText(/requested now/);
    const sent = calls.find((c) => c.path.endsWith('/private/online'))!;
    expect(JSON.parse(sent.body)).toMatchObject({
      identifier: PROPERTY,
      elementType: 'Property',
      valueType: 'xs:string',
    });
    const shown = within(await area());
    expect(shown.getByRole('heading', { name: 'Power' })).toBeTruthy();
    expect(shown.getByText('English text')).toBeTruthy();
    expect(shown.getByText('Leistung (de)')).toBeTruthy();
    expect(shown.getByText('0173-1#05-AAA153#003')).toBeTruthy();
    expect(shown.getByText('Dictionary datatype suggests valueType xs:double')).toBeTruthy();
    const use = shown.getByRole('button', { name: 'Use this identifier' });
    expect(use).toBeDisabled();
    fireEvent.click(shown.getByRole('checkbox', { name: /given by the template/ }));
    fireEvent.click(use);
    expect(onApply.mock.calls).toEqual([[PROPERTY]]);
  });

  it('offers no use of an answer that was not compared', async () => {
    service(answer);
    show({ onApply: vi.fn() });
    await screen.findByText(/15\.0-synthetic/);
    type(PROPERTY);
    await request();
    const shown = within(await area());
    expect(shown.getByText(/did not compare this with the field/)).toBeTruthy();
    expect(shown.queryByRole('button', { name: 'Use this identifier' })).toBeNull();
  });

  it('leaves neither its answer nor a confirmation to the next person', async () => {
    service(answer);
    show({ current: PROPERTY });
    await request();
    fireEvent.click(screen.getByRole('checkbox', { name: /Ask for exactly/ }));
    act(() => keep({ token: 'other', until: Date.now() + 60_000 }));
    expect(await screen.findByRole('checkbox', { name: /Ask for exactly/ })).not.toBeChecked();
    expect(screen.queryByText('English text')).toBeNull();
    expect(asked('/private/online')).toBe(1);
  });

  it('keeps its answer when the service stops, and offers no further request', async () => {
    service(answer);
    show({ current: PROPERTY });
    await area();
    routes['/api/semantic/private/online/status'] = {
      providers: [{ provider: 'eclass', health: 'unavailable' }],
    };
    await request();
    await waitFor(() => expect(asked('/online/status')).toBe(2));
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Send request' })).toBeNull());
    expect(screen.getByText('English text')).toBeTruthy();
  });

  it('never shows or applies the answer for one identifier with another', async () => {
    service({ ...answer, preview });
    show({ onApply: vi.fn() });
    await screen.findByText(/15\.0-synthetic/);
    type(PROPERTY);
    await request();
    expect(await screen.findByText('English text')).toBeTruthy();
    type(PROPERTY.replace('004', '005'));
    expect((await area()).textContent).toContain('#005');
    expect(screen.queryByText('English text')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Use this identifier' })).toBeNull();
  });

  it('only shows its answer where concepts can only be read', async () => {
    service({ ...answer, preview });
    show({ current: PROPERTY });
    await request();
    expect(screen.queryByRole('button', { name: 'Use this identifier' })).toBeNull();
    expect(screen.queryByText(/did not compare/)).toBeNull();
  });
});

describe('keyboard focus', () => {
  const focused = () => document.activeElement;
  const heading = (name: string) => screen.findByRole('heading', { name });
  function administration() {
    signedIn();
    const next = { ...release('eclass'), releaseId: 'r2', version: '14', status: 'readonly' };
    routes['/api/semantic/private/releases'] = {
      maySwitch: true,
      providers: [
        { provider: 'eclass', health: 'ready', active: release('eclass'), history: [next] },
      ],
    };
  }

  it('stays in the lookup when a button vanishes', async () => {
    administration();
    show();
    expect(focused()).toBe(await heading('Search the dictionaries'));
    await press('Releases and mappings');
    await waitFor(async () => expect(focused()).toBe(await heading('Licensed releases')));
    await press('Use 14…');
    await press('Cancel');
    expect(focused()).toBe(screen.getByRole('button', { name: 'Use 14…' }));
    await press('Back to the search');
    expect(focused()).toBe(await heading('Search the dictionaries'));
    (focused() as HTMLElement).blur();
    await press('Forget sign-in');
    expect(focused()).toBe(await heading('Search the dictionaries'));
  });

  it('closes the administration for the next person', async () => {
    administration();
    show();
    await press('Releases and mappings');
    await heading('Licensed releases');
    act(() => keep({ token: 'other', until: Date.now() + 60_000 }));
    expect(await heading('Search the dictionaries')).toBeTruthy();
    expect(screen.queryByRole('heading', { name: 'Licensed releases' })).toBeNull();
  });

  it('goes to the concept that was opened from another one', async () => {
    signedIn();
    const next = PROPERTY.replace('004', '005');
    routes['/api/semantic/private/lookup'] = (_: URL, init: RequestInit) => {
      const { identifier, provider } = JSON.parse(String(init.body));
      return {
        ...release(provider),
        results: [entry(identifier)],
        total: 1,
        semantic_details: { [PROPERTY]: { deprecated: true, replacementId: next } },
      };
    };
    show({ current: PROPERTY });
    await press(/^Open its successor/);
    await screen.findByRole('heading', { name: 'Name of ' + next });
    expect(focused()).toBe(screen.getByRole('region', { name: 'Concept' }));
  });

  it('moves on after a sign-in, and back to the button if it is given up', async () => {
    administration();
    act(() => keep(null));
    show();
    vi.mocked(signIn).mockImplementationOnce(
      (_login, _t, signal) =>
        new Promise((_, reject) => signal.addEventListener('abort', () => reject(signal.reason)))
    );
    await press(/^Sign in for/);
    await press('Cancel');
    await wait(5);
    expect(focused()).toBe(screen.getByRole('button', { name: /^Sign in for/ }));
    const done = later<Session>({ token: 'secret-token', until: Date.now() + 60_000 });
    vi.mocked(signIn).mockReturnValueOnce(done.answer);
    await press(/^Sign in for/);
    done.go();
    await screen.findByRole('button', { name: 'Forget sign-in' });
    expect(focused()).toBe(await heading('Search the dictionaries'));
  });

  it('is left alone while someone types', async () => {
    administration();
    show();
    const box = screen.getByRole('searchbox');
    box.focus();
    act(() => keep(null));
    expect(focused()).toBe(box);
  });
});

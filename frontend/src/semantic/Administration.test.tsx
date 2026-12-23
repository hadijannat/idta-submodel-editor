// SPDX-License-Identifier: MPL-2.0
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Language } from '../shared/locale';
import Administration from './Administration';
import Meaning from './Meaning';
import { keep } from './session';

const FIRST = 'a'.repeat(64);
const SECOND = 'b'.repeat(64);
let answers: Record<string, unknown>;
let sent: { path: string; body: unknown }[];
let asked: string[];

const release = (releaseId: string, version: string) => ({
  provider: 'eclass',
  releaseId,
  version,
  expiresAt: '2030-01-01T00:00:00Z',
  sourceSha256: 'c'.repeat(64),
  status: 'active',
});
const mapping = (more = {}) => ({
  mappingId: 'd'.repeat(64),
  from: 'https://example.com/own',
  to: '0173-1#02-AAO677#004',
  relation: 'exact',
  fromRelease: null,
  toRelease: { provider: 'eclass', releaseId: FIRST },
  justification: 'Data sheet, page 4',
  state: 'proposed',
  proposedBy: 'ann',
  proposedAt: 1_700_000_000,
  approvals: [],
  ...more,
});

beforeEach(() => {
  sent = [];
  asked = [];
  answers = {
    '/providers': [],
    '/private/login': { configured: true, issuer: 'https://id.test', clientId: 'c', audience: 'a' },
    '/private/releases': {
      maySwitch: true,
      providers: [
        {
          provider: 'eclass',
          health: 'ready',
          active: release(FIRST, '14.0-synthetic'),
          selected: FIRST,
          history: [release(SECOND, '15.0-synthetic')],
          changes: [
            { at: 1, by: 'eve', from: null, to: FIRST, reason: 'Start', done: true },
            { unreadable: true },
          ],
        },
        { provider: 'iec_cdd', health: 'unavailable', reason: 'missing', active: null },
      ],
    },
    '/private/mappings': {
      mappings: [mapping()],
      person: 'bob',
      may: { propose: true, review: true },
    },
  };
  vi.stubGlobal('fetch', async (input: string | URL, init: RequestInit = {}) => {
    const path = new URL(input, 'http://localhost').pathname.replace('/api/semantic', '');
    asked.push(path);
    if (init.method === 'POST') sent.push({ path, body: JSON.parse(String(init.body)) });
    const answer = answers[(init.method === 'POST' ? 'POST ' : '') + path];
    if (answer === undefined) return new Response('{}', { status: 404 });
    return answer instanceof Response ? answer.clone() : new Response(JSON.stringify(answer));
  });
});
afterEach(() => {
  act(() => keep(null));
  cleanup();
  vi.unstubAllGlobals();
});
const refused = (status: number, message: string) =>
  new Response(JSON.stringify({ message }), { status });
const button = (name: string | RegExp) => screen.findByRole('button', { name });
const changed = vi.fn();
const show = () => render(<Administration token="t" changed={changed} />);
async function decide(open: RegExp, submit: string, reason: string) {
  fireEvent.click(await button(open));
  const send = await button(submit);
  expect(send).toBeDisabled();
  fireEvent.change(screen.getByLabelText('Reason'), { target: { value: reason } });
  fireEvent.click(send);
}

describe('releases', () => {
  it('switches only with a reason, and names the release it replaces', async () => {
    answers['POST /private/releases/active'] = {};
    show();
    await decide(/Use 15\.0-synthetic…/, 'Use 15.0-synthetic', ' New contract ');
    await screen.findByText('Now in use: 15.0-synthetic');
    expect(sent).toEqual([
      {
        path: '/private/releases/active',
        body: { provider: 'eclass', releaseId: SECOND, expected: FIRST, reason: 'New contract' },
      },
    ]);
    expect(changed).toHaveBeenCalled();
  });

  it('replaces a release that has ended', async () => {
    const found = answers['/private/releases'] as { providers: object[] };
    Object.assign(found.providers[0], { active: null, reason: 'expired' });
    answers['POST /private/releases/active'] = {};
    show();
    expect((await screen.findByRole('alert')).textContent).toMatch(/licence period has ended/);
    await decide(/Use 15/, 'Use 15.0-synthetic', 'Renewed');
    await waitFor(() => expect(sent[0].body).toMatchObject({ expected: FIRST }));
  });

  it('says that someone else was faster and shows the present state', async () => {
    answers['POST /private/releases/active'] = refused(
      409,
      'Another release was activated in the meantime.'
    );
    show();
    await decide(/Use 15/, 'Use 15.0-synthetic', 'x');
    expect((await screen.findByRole('alert')).textContent).toMatch(/decide again/);
  });

  it('offers nothing to people who may not switch', async () => {
    (answers['/private/releases'] as { maySwitch: boolean }).maySwitch = false;
    show();
    await screen.findByText('15.0-synthetic');
    expect(screen.queryByRole('button', { name: /^Use / })).toBeNull();
  });

  it('shows who changed what, and an entry it cannot read', async () => {
    show();
    const changes = (await screen.findByText('Changes (2)')).closest('details')!;
    expect(changes.textContent).toMatch(/eve · – → a{12} · Start/);
    expect(changes.textContent).toMatch(/cannot be read/);
  });

  it('says that a switch did not take effect, and only then', async () => {
    const found = answers['/private/releases'] as { providers: { changes: object[] }[] };
    found.providers[0].changes[1] = { at: 2, by: 'mia', from: FIRST, to: SECOND, done: false };
    show();
    const lines = (await screen.findByText('Changes (2)')).closest('details')!;
    const [done, failed] = within(lines).getAllByRole('listitem', { hidden: true });
    expect(done.textContent).not.toContain('did not take effect');
    expect(failed.textContent).toMatch(/mia · a{12} → b{12} · did not take effect$/);
  });

  it('names a damaged release without offering it, beside the healthy ones', async () => {
    const found = answers['/private/releases'] as { providers: { history: object[] }[] };
    Object.assign(found.providers[0], { active: null, reason: 'invalid' });
    found.providers[0].history.push({
      provider: 'eclass',
      releaseId: 'e'.repeat(64),
      status: 'damaged',
    });
    show();
    const area = within(await screen.findByRole('region', { name: 'ECLASS' }));
    expect(area.getByRole('alert').textContent).toMatch(/chosen release is damaged/);
    expect(area.getByText('e'.repeat(12)).closest('p')!.textContent).toMatch(/^Damaged/);
    expect(area.getAllByRole('button').map((b) => b.textContent)).toEqual(['Use 15.0-synthetic…']);
  });

  it('says that the log of changes cannot be read, not that it is empty', async () => {
    const found = answers['/private/releases'] as { providers: { changes: null }[] };
    found.providers[0].changes = null;
    show();
    expect(await screen.findByText('The log of changes cannot be read.')).toBeInTheDocument();
  });

  it('says that the record of releases has to be repaired', async () => {
    answers['POST /private/releases/active'] = refused(
      409,
      'The record of releases is damaged. An operator has to repair it.'
    );
    show();
    await decide(/Use 15/, 'Use 15.0-synthetic', 'x');
    expect((await screen.findByRole('alert')).textContent).toMatch(/operator has to repair it/);
  });

  it('asks for the present state after a decision, and closes the form', async () => {
    answers['POST /private/releases/active'] = {};
    show();
    await decide(/Use 15\.0-synthetic…/, 'Use 15.0-synthetic', 'x');
    expect(await button('Use 15.0-synthetic…')).toBeInTheDocument();
    expect(asked.filter((path) => path === '/private/releases')).toHaveLength(2);
    expect(document.activeElement).toBe(screen.getByRole('heading', { name: 'Licensed releases' }));
  });
});

describe('mappings', () => {
  it('offers nothing to people who may only read', async () => {
    const found = answers['/private/mappings'] as { may: object; mappings: object[] };
    found.may = { propose: false, review: false };
    found.mappings.push(mapping({ mappingId: 'f'.repeat(64), state: 'approved' }));
    show();
    await screen.findByText('Approved');
    await screen.findByText('15.0-synthetic');
    expect(screen.queryByRole('button', { name: /^(Approve|Reject|Revoke|Propose)/ })).toBeNull();
  });

  it('approves with a reason', async () => {
    answers[`POST /private/mappings/${'d'.repeat(64)}/decision`] = {};
    show();
    await decide(/^Approve…/, 'Approve', 'Same definition');
    await screen.findByText('Your approval is recorded.');
    expect(sent[0].body).toEqual({ decision: 'approved', reason: 'Same definition' });
  });

  it.each([
    ['who proposed it', { proposedBy: 'bob' }],
    ['who approved it before', { approvals: [{ by: 'bob', at: 1, reason: 'ok' }] }],
  ])('does not offer an approval to the person %s', async (_, more) => {
    (answers['/private/mappings'] as { mappings: object[] }).mappings = [mapping(more)];
    show();
    await button(/^Reject…/);
    expect(screen.queryByRole('button', { name: /^Approve…/ })).toBeNull();
  });

  it('proposes exactly what was typed, with the releases in use', async () => {
    answers['POST /private/mappings'] = {};
    show();
    fireEvent.click(await button('Propose a mapping…'));
    for (const [label, value] of [
      ['Identifier in the product', '0112/2///61360_7#CBA031#001'],
      ['Identifier in the dictionary', '0173-1#02-AAO677#004'],
      ['Why, with your source', 'Both cite IEC 61360'],
    ])
      fireEvent.change(screen.getByLabelText(label), { target: { value } });
    fireEvent.click(await button('Propose'));
    await screen.findByText('The mapping waits for two approvals.');
    expect(sent[0].body).toEqual({
      from: '0112/2///61360_7#CBA031#001',
      to: '0173-1#02-AAO677#004',
      relation: 'exact',
      fromRelease: null,
      toRelease: { provider: 'eclass', releaseId: FIRST },
      justification: 'Both cite IEC 61360',
    });
  });

  it('says so if mapping review is not set up', async () => {
    delete answers['/private/mappings'];
    show();
    await screen.findByText('Mapping review is not set up.');
    expect(screen.queryByRole('alert')).toBeNull();
  });
});

describe('meaning of a product', () => {
  const environment = { submodels: [] };
  const report = (more = {}) => ({
    verified: false,
    findings: [],
    unknowns: [],
    stats: { references: 1, resolved: 1, omitted: 0 },
    ...more,
  });
  const keys = (value: string) => ({ keys: [{ value }] });
  const run = async () => fireEvent.click(await button('Check the meaning'));

  it('keeps what it could not decide apart from what is wrong', async () => {
    answers['POST /project/validate'] = report({
      findings: [
        { code: 'SEM-UNIT-MISMATCH', severity: 'warning', path: 'Power', actual: keys('unit-x') },
      ],
      unknowns: [
        { code: 'UNK-CONCEPT-NOT-FOUND', path: 'Mass', semanticId: keys('urn:own') },
        { code: 'UNK-SOMETHING-NEW', path: 'Other' },
      ],
    });
    render(<Meaning environment={environment} />);
    await run();
    await screen.findByText('1 to look at, 2 could not be decided');
    const wrong = screen.getByText('To look at').parentElement!;
    const open = screen.getByText('Could not be decided').parentElement!;
    expect(within(wrong).getByText(/Power/).textContent).toContain('unit-x');
    expect(wrong.textContent).not.toContain('Mass');
    expect(open.textContent).toMatch(/This is no error.*Mass.*urn:own.*Other/);
    expect(sent).toEqual([{ path: '/project/validate', body: { environment } }]);
  });

  it('claims nothing about dictionaries without one', async () => {
    answers['POST /project/validate'] = report();
    render(<Meaning environment={environment} />);
    expect(await screen.findByText(/No dictionary is asked/)).toBeInTheDocument();
    await run();
    await screen.findByText('0 to look at, 0 could not be decided');
    expect(screen.queryByText(/confirm every reference/)).toBeNull();
  });

  it('uses the licensed releases after a sign-in, and drops an older answer', async () => {
    answers['POST /project/validate'] = report();
    answers['POST /private/validate'] = report({
      verified: true,
      releases: [{ provider: 'eclass', releaseId: FIRST, version: '14.0-synthetic' }],
      unavailable: ['iec_cdd'],
    });
    render(<Meaning environment={environment} />);
    await run();
    await screen.findByText(/could not be decided/);
    act(() => keep({ token: 't', until: Date.now() + 60_000 }));
    expect(screen.queryByText(/could not be decided/)).toBeNull();
    await run();
    await screen.findByText('The licensed releases confirm every reference.');
    expect(screen.getByRole('alert').textContent).toContain('IEC CDD');
  });

  it('drops the answer about a former state of the product', async () => {
    answers['POST /project/validate'] = report();
    const { rerender } = render(<Meaning environment={environment} />);
    await run();
    await screen.findByText(/could not be decided/);
    rerender(<Meaning environment={{ submodels: [] }} />);
    expect(screen.queryByText(/could not be decided/)).toBeNull();
  });

  it('says that the sign-in has ended if the server refuses it', async () => {
    answers['POST /private/validate'] = refused(401, 'x');
    act(() => keep({ token: 't', until: Date.now() + 60_000 }));
    render(<Meaning environment={environment} />);
    await run();
    expect((await screen.findByRole('alert')).textContent).toMatch(/sign-in has ended/);
    expect(await button(/^Sign in for/)).toBeInTheDocument();
  });

  it('puts the focus on its heading after a sign-in, and never takes it on its own', async () => {
    render(<Meaning environment={environment} />);
    const enter = await button(/^Sign in for/);
    expect(document.activeElement).toBe(document.body);
    enter.focus();
    act(() => keep({ token: 't', until: Date.now() + 60_000 }));
    const heading = screen.getByRole('heading', { name: 'Meaning of the fields' });
    expect(document.activeElement).toBe(heading);
    heading.blur();
    act(() => keep(null));
    expect(document.activeElement).toBe(document.body);
  });

  it('says that a check failed instead of showing an empty result', async () => {
    answers['POST /project/validate'] = refused(503, 'x');
    render(<Meaning environment={environment} />);
    await run();
    expect((await screen.findByRole('alert')).textContent).toBe('The check could not be made.');
    expect(screen.queryByText(/to look at/)).toBeNull();
  });

  it('is available in German', async () => {
    render(
      <Language.Provider value="de">
        <Meaning environment={environment} />
      </Language.Provider>
    );
    expect(await button('Bedeutung prüfen')).toBeInTheDocument();
  });
});

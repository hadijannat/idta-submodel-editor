// SPDX-License-Identifier: MPL-2.0
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { draft as emptyDraft, quickStarts } from '../../tests/studioFixtures';
import type { Draft, Element, Mutate, Report } from './types';

const NEW = '0173-1#02-AAO677#004';
const OLD = '0112/2///61360_7#CBA031#001';
const NAME = 'CANARY licensed name';
const report = {
  ready: true,
  format: 'json',
  target: '3.1',
  buyer: null,
  engine: 'test reader',
  issues: [],
  parts: [],
  reader: { status: 'not-tested' },
  roundtrip: true,
  sha256: 'test digest',
  data: 'e30=',
  size: 2,
} as unknown as Report;

vi.mock('./api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./api')>()),
  check: vi.fn(async () => report),
}));

const asked: string[] = [];
const modalMethods = (['showModal', 'close'] as const).map((name) => ({
  name,
  original: Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, name),
}));
beforeEach(() => {
  asked.length = 0;
  for (const [name, open] of [
    ['showModal', true],
    ['close', false],
  ] as const)
    Object.defineProperty(HTMLDialogElement.prototype, name, {
      configurable: true,
      value(this: HTMLDialogElement) {
        this.open = open;
      },
    });
  vi.stubGlobal('fetch', async (input: string, init: RequestInit = {}) => {
    asked.push(input);
    const entry = { provider: 'project', kind: 'property', canonicalId: NEW, preferredName: NAME };
    const body = init.body ? JSON.parse(String(init.body)) : {};
    return Response.json(
      input.endsWith('/project/lookup')
        ? body.identifier
          ? { entry: { ...entry, canonicalId: body.identifier }, preview: null }
          : { results: [entry], total: 1 }
        : input.endsWith('/providers')
          ? []
          : { configured: false }
    );
  });
});
afterEach(() => {
  cleanup();
  for (const { name, original } of modalMethods) {
    if (original) Object.defineProperty(HTMLDialogElement.prototype, name, original);
    else Reflect.deleteProperty(HTMLDialogElement.prototype, name);
  }
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  vi.resetModules();
});

const reference = (...values: string[]) => ({
  type: 'ExternalReference',
  keys: values.map((value) => ({ type: 'GlobalReference', value })),
});
const power = (more: Partial<Element> = {}): Element => ({
  modelType: 'Property',
  idShort: 'Power',
  valueType: 'xs:double',
  ...more,
});
const product = (el: Element): Draft => ({
  ...emptyDraft('Pump'),
  environment: {
    submodels: [{ modelType: 'Submodel', id: 'urn:sub', submodelElements: [el] }],
    conceptDescriptions: [{ modelType: 'ConceptDescription', id: NEW }],
  } as unknown as Draft['environment'],
});
const button = (name: string | RegExp) => screen.findByRole('button', { name });
const search = async () => {
  fireEvent.change(await screen.findByLabelText('Name or exact identifier'), {
    target: { value: 'power' },
  });
  fireEvent.click(await button(new RegExp(NAME)));
};

describe('the concept of a field', () => {
  /** Opens the field guide of the product's one field, and keeps what it changes. */
  async function edit(el: Element) {
    const { AllFields } = await import('./Fields');
    const draft = product(el);
    const changes: { el: Element; reason?: string }[] = [];
    const mutate = ((change: (d: Draft) => void, reason?: string) => {
      const next = structuredClone(draft);
      change(next);
      changes.push({ el: next.environment.submodels![0].submodelElements![0], reason });
    }) as unknown as Mutate;
    render(<AllFields draft={draft} catalogue={quickStarts} index={0} mutate={mutate} />);
    fireEvent.click(await button('About Power'));
    return changes;
  }

  it('becomes exactly the chosen identifier, without a word of the dictionary', async () => {
    const changes = await edit(power());
    const find = await button('Find a concept');
    find.focus();
    fireEvent.click(find);
    const heading = await screen.findByRole('heading', { name: 'Search the dictionaries' });
    await waitFor(() => expect(document.activeElement).toBe(heading));
    await search();
    fireEvent.click(await button('Use this identifier'));
    // The history of the draft gets the reason, so it names the field and nothing else.
    expect(changes).toEqual([
      { el: power({ semanticId: reference(NEW) }), reason: 'Changed the concept of Power' },
    ]);
    expect(JSON.stringify(changes)).not.toContain('CANARY');
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('replaces the whole reference it has only after a second step', async () => {
    const changes = await edit(power({ semanticId: reference(OLD, 'urn:part') }));
    fireEvent.click(await button('Look up this concept'));
    await search();
    const use = await button('Use this identifier');
    expect(use).toBeDisabled();
    const sure = screen.getByRole('checkbox', { name: /Replace the whole present reference/ });
    expect(sure.closest('label')!.textContent).toContain(
      `(GlobalReference)${OLD}, (GlobalReference)urn:part`
    );
    expect(screen.queryByText(/given by the template or file/)).toBeNull();
    fireEvent.click(sure);
    fireEvent.click(use);
    expect(changes[0].el.semanticId).toEqual(reference(NEW));
  });

  it('can be read but not changed where the template sets it', async () => {
    const { Help } = await import('./Fields');
    const set = power({ semanticId: reference(OLD) });
    const onConcept = vi.fn();
    render(
      <Help
        el={set}
        template={set}
        concepts={[{ id: NEW }]}
        onConcept={onConcept}
        close={() => {}}
      />
    );
    fireEvent.click(await button('Look up this concept'));
    expect(await screen.findByText(/The template sets the concept/)).toBeInTheDocument();
    expect(await screen.findByRole('heading', { name: NAME })).toBeInTheDocument();
    await search();
    await waitFor(() => expect(screen.getAllByText(NEW).length).toBeGreaterThan(1));
    expect(screen.queryByRole('button', { name: /Use this identifier|already cites/ })).toBeNull();
    expect(onConcept).not.toHaveBeenCalled();
  });
});

describe.each([
  ['the browser', '0', 1],
  ['the desktop app', '1', 0],
])('in %s', (_, standalone, count) => {
  beforeEach(() => {
    vi.resetModules();
    vi.stubEnv('VITE_STUDIO_STANDALONE', standalone);
  });

  it.each([
    ['Find a concept', power()],
    ['Look up this concept', power({ semanticId: reference(OLD) })],
  ])(`offers "%s" ${count} times`, async (name, el) => {
    const { Help } = await import('./Fields');
    render(<Help el={el} close={() => {}} />);
    expect(await button('Close')).toBeInTheDocument();
    expect(screen.queryAllByRole('button', { name })).toHaveLength(count);
  });

  it(`offers the check of the meaning ${count} times`, async () => {
    const { default: Review } = await import('./Review');
    const draft = product(power());
    const nothing = () => {};
    render(
      <Review
        draft={draft}
        drafts={[draft]}
        verifyCatalogue={async () => {}}
        close={nothing}
        fix={nothing}
        buyer={nothing}
        definitions={nothing}
        mutate={nothing as unknown as Mutate}
      />
    );
    await button('Save report');
    // This part loads late, so its absence only counts after the same wait as its presence.
    const found = await button('Check the meaning').catch(() => null);
    expect(found ? 1 : 0).toBe(count);
    if (!count) expect(asked.filter((url) => url.includes('/semantic/'))).toEqual([]);
  });
});

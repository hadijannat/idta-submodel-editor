// SPDX-License-Identifier: MPL-2.0
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import clientRelease from './clientRelease.json';
import { pea } from './releaseSearch';
import type { Library, Release } from './libraryIndex';
import type { Catalogue, Locale, Template } from './types';
import { quickStarts } from '../../tests/studioFixtures';
import { sharedCatalogue, sharedLibrary } from '../../tests/catalogueFixtures';

// The page reads the report compiled into the client. Each case replaces its
// content, and the pins of the real client release decide whether it is used.
const report = vi.hoisted(() => ({ version: '', guides: {} as Record<string, unknown> }));
vi.mock('./buyerFieldSupport.json', () => ({ default: report }));
// Count how often the page builds its index. Every call still reaches the real one.
vi.mock('./libraryIndex', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./libraryIndex')>();
  return { ...actual, indexLibrary: vi.fn(actual.indexLibrary) };
});

import Browse from './TemplateLibrary';
import { indexLibrary } from './libraryIndex';
import { Language } from './locale';

const sha256 = 'f'.repeat(64);
const semanticId = 'urn:hand-over';
const pin: Template = {
  title: 'Handover Documentation',
  number: '02004',
  semanticId,
  version: '2.0.3',
  sha256,
  environment: { submodels: [{ modelType: 'Submodel', id: 'urn:test' }] },
};
const catalogue: Catalogue = { ...quickStarts, '02004': pin };
const release = (version: string): Release => ({
  version,
  path: 'published/Handover Documentation/' + version.split('.').join('/'),
  primary: 'form.json',
  pdf: null,
  files: [{ name: 'form.json', sha256, bytes: 10, opens: true, sample: false }],
  checks: {
    schema: true,
    idShort: 'HandoverDocumentation',
    semanticId: version === '2.0.3' ? semanticId : 'urn:later',
    preserved: true,
    exported: true,
    reopened: true,
    reader: true,
    instance: true,
    model: true,
    transfer: 'ineligible',
    blockers: [],
  },
});
const library: Library = {
  commit: 'a'.repeat(40),
  entries: [
    {
      number: '02004',
      name: pin.title,
      title: pin.title,
      status: 'published',
      releases: [release('2.0.4'), release('2.0.3')],
    },
  ],
};

function publish(entry: Record<string, unknown>, version = clientRelease.version) {
  report.version = version;
  report.guides = {
    '02004': { release: '2.0.3', fieldsSha256: clientRelease.buyerFields['02004'], ...entry },
  };
}
const limits = {
  fields: 5,
  usable: 3,
  operators: { present: 3, equals: 1 },
  excluded: [
    { field: 'Document.Part', reason: 'conflictingType' },
    { field: 'Document.Later', reason: 'toString' },
  ],
};
const complete = { fields: 4, usable: 4, operators: { present: 4, https: 1 }, excluded: [] };

function open(locale: Locale = 'en', releases = library, guides = catalogue) {
  render(
    <Language.Provider value={locale}>
      <Browse
        library={releases}
        catalogue={guides}
        choices={['02004']}
        initialQuery=""
        onBack={() => {}}
        onChoose={() => {}}
      />
    </Language.Provider>
  );
}
const coverage = (name: string) =>
  fireEvent.change(screen.getByRole('combobox', { name }), { target: { value: 'limits' } });
const figures = (group: HTMLElement) =>
  Array.from(group.querySelectorAll('dl.libraryChecks > div')).map((row) => row.textContent);
// Each statement under the figures, as its term together with its own description.
const statements = (section: HTMLElement) =>
  Array.from(section.querySelectorAll('dl.libraryMeaning dt'), (term) => [
    term.textContent,
    term.nextElementSibling?.textContent,
  ]);

function publishPair(primary: Record<string, unknown>, companion: Record<string, unknown>) {
  report.version = clientRelease.version;
  report.guides = {};
  for (const [code, entry] of [
    [pea.primary, primary],
    [pea.key, companion],
  ] as const)
    report.guides[code] = {
      release: '1.0.3',
      fieldsSha256: clientRelease.buyerFields[code],
      ...entry,
    };
}
const oneExcluded = {
  fields: 2,
  usable: 1,
  operators: { present: 1 },
  excluded: [{ field: 'Example.Part', reason: 'conflictingType' }],
};

let fetched: ReturnType<typeof vi.fn>;
beforeEach(() => {
  fetched = vi.fn(() => Promise.reject(new Error('The catalogue page must not ask the server.')));
  vi.stubGlobal('fetch', fetched);
});
afterEach(() => {
  expect(fetched).not.toHaveBeenCalled();
  vi.unstubAllGlobals();
  cleanup();
});

describe('Buyer request fields in the catalogue', () => {
  it('filters for limits and names each position that cannot be required, with its reason', () => {
    publish(limits);
    open();
    expect(screen.getAllByRole('listitem')).toHaveLength(1);
    coverage('Coverage');
    expect(screen.getByRole('status').textContent).toBe('1 release');
    expect(screen.queryByLabelText('Include older patches')).toBeNull();
    const row = screen.getByRole('button', { name: /^IDTA 02004 · v2\.0\.3/ });
    expect(row.textContent).toContain('2 buyer fields unavailable');
    fireEvent.click(row);
    const section = screen.getByRole('region', { name: 'Fields for buyer requests' });
    const group = within(section).getByRole('group', { name: 'Handover Documentation' });
    expect(figures(group)).toEqual([
      'Positions in this release5',
      'Can be required3',
      'Cannot be required2',
    ]);
    const lists = within(group).getAllByRole('list');
    expect(lists).toHaveLength(2);
    expect(
      within(lists[0])
        .getAllByRole('listitem')
        .map((item) => item.textContent)
    ).toEqual(['Has a value · 3 positions', 'Equals · 1 position']);
    expect(
      within(lists[1])
        .getAllByRole('listitem')
        .map((item) => item.textContent)
    ).toEqual([
      'Document.PartThe published template gives this position two conflicting types, so no rule can be written for it.',
      'Document.LaterReason code · toString',
    ]);
    // One guide needs no second heading.
    expect(within(group).queryByText('Handover Documentation')).toBeNull();
    const meaning = Array.from(section.querySelectorAll('dl.libraryMeaning dt')).map(
      (term) => term.textContent
    );
    expect(meaning).toEqual(['Guided', 'Field support', 'Conformance', 'Acceptance by a receiver']);
    expect(section.textContent).toContain('Nothing on this page tests it.');
  });

  it('shows no notice and no list of exclusions when every position can be required', () => {
    publish(complete);
    open();
    coverage('Coverage');
    expect(screen.queryAllByRole('listitem')).toHaveLength(0);
    expect(screen.getByText('No matching templates')).toBeTruthy();
    fireEvent.change(screen.getByRole('combobox', { name: 'Coverage' }), {
      target: { value: 'guided' },
    });
    const row = screen.getByRole('button', { name: /^IDTA 02004 · v2\.0\.3/ });
    expect(row.textContent).not.toMatch(/buyer field/i);
    fireEvent.click(row);
    const group = within(screen.getByRole('region')).getByRole('group');
    expect(figures(group)).toEqual([
      'Positions in this release4',
      'Can be required4',
      'Cannot be required0',
    ]);
    expect(within(group).getAllByRole('list')).toHaveLength(1);
    expect(group.querySelector('.needsCheck')).toBeNull();
  });

  it.each([
    ['another client release', () => publish(limits, 'v0')],
    ['an incomplete presence count', () => publish({ ...complete, operators: { present: 1 } })],
    ['another field catalogue', () => publish({ ...limits, fieldsSha256: 'e'.repeat(64) })],
    ['another guide release', () => publish({ ...limits, release: '2.0.4' })],
    ['totals that do not add up', () => publish({ ...limits, fields: 6 })],
    ['a missing entry', () => ((report.version = clientRelease.version), (report.guides = {}))],
  ])('shows no figures for %s and says so', (_, arrange) => {
    arrange();
    open();
    coverage('Coverage');
    const row = screen.getByRole('button', { name: /^IDTA 02004 · v2\.0\.3/ });
    expect(row.textContent).toContain('Buyer field figures unavailable');
    fireEvent.click(row);
    const section = screen.getByRole('region', { name: 'Fields for buyer requests' });
    expect(section.querySelector('dl.libraryChecks')).toBeNull();
    expect(within(section).queryAllByRole('list')).toHaveLength(0);
    expect(
      within(section).getByText(/do not match this version of Studio and are not shown/)
    ).toBeTruthy();
    // The guide itself stays usable.
    expect(
      (screen.getByRole('button', { name: 'Use guided template' }) as HTMLButtonElement).disabled
    ).toBe(false);
  });

  it('leaves a release without a guide as it was', () => {
    publish(limits);
    open();
    const row = screen.getByRole('button', { name: /^IDTA 02004 · v2\.0\.4/ });
    expect(row.textContent).not.toMatch(/buyer field/i);
    fireEvent.click(row);
    expect(screen.queryByRole('region')).toBeNull();
    expect(screen.queryByText('Field support')).toBeNull();
  });

  it('says the same in German', () => {
    publish({ ...limits, fields: 4, excluded: [limits.excluded[0]] });
    open('de');
    coverage('Unterstützung');
    expect(screen.getByRole('option', { name: 'Kundenfelder mit Einschränkungen' })).toBeTruthy();
    const row = screen.getByRole('button', { name: /^IDTA 02004 · v2\.0\.3/ });
    expect(row.textContent).toContain('1 Kundenfeld nicht verfügbar');
    fireEvent.click(row);
    const section = screen.getByRole('region', { name: 'Felder für Kundenanfragen' });
    const group = within(section).getByRole('group', { name: 'Übergabedokumentation' });
    expect(figures(group)).toEqual([
      'Positionen in dieser Version4',
      'Können gefordert werden3',
      'Können nicht gefordert werden1',
    ]);
    expect(section.textContent).toContain('Wert vorhanden · 3 Positionen');
    expect(section.textContent).toContain('Ist gleich · 1 Position');
    expect(section.textContent).toContain('zwei widersprüchliche Typen');
    expect(
      Array.from(section.querySelectorAll('dl.libraryMeaning dt')).map((term) => term.textContent)
    ).toEqual(['Geführt', 'Feldunterstützung', 'Konformität', 'Annahme beim Empfänger']);
    cleanup();
    report.guides = {};
    open('de');
    coverage('Unterstützung');
    expect(screen.getByRole('button', { name: /^IDTA 02004/ }).textContent).toContain(
      'Zahlen zu Kundenfeldern nicht verfügbar'
    );
  });

  it('names the limits option and both lists, and gives each statement its own meaning', () => {
    publish(limits);
    open();
    const option = screen.getByRole('option', { name: 'Buyer fields with limits' });
    expect((option as HTMLOptionElement).value).toBe('limits');
    coverage('Coverage');
    fireEvent.click(screen.getByRole('button', { name: /^IDTA 02004 · v2\.0\.3/ }));
    const section = screen.getByRole('region', { name: 'Fields for buyer requests' });
    const group = within(section).getByRole('group', { name: 'Handover Documentation' });
    expect(
      within(group)
        .getAllByRole('heading', { level: 5 })
        .map((h) => h.textContent)
    ).toEqual(['Checks a request can ask for', 'Positions that cannot be required']);
    expect(
      within(group).getByRole('heading', { level: 5, name: 'Checks a request can ask for' })
    ).toBeTruthy();
    expect(
      within(group).getByRole('heading', { level: 5, name: 'Positions that cannot be required' })
    ).toBeTruthy();
    expect(statements(section)).toEqual([
      ['Guided', 'Studio has a form for this exact release.'],
      ['Field support', 'The positions counted above and the checks a buyer request can ask for.'],
      [
        'Conformance',
        'Whether one product meets the template and a request. Studio checks each product, and the check on the server decides.',
      ],
      [
        'Acceptance by a receiver',
        'Whether another system takes the package. Only that system can show it. Nothing on this page tests it.',
      ],
    ]);
  });

  it('says the plural notice, both headings, an unknown reason and each statement in German', () => {
    publish(limits);
    open('de');
    coverage('Unterstützung');
    const row = screen.getByRole('button', { name: /^IDTA 02004 · v2\.0\.3/ });
    expect(row.textContent).toContain('2 Kundenfelder nicht verfügbar');
    fireEvent.click(row);
    const section = screen.getByRole('region', { name: 'Felder für Kundenanfragen' });
    const group = within(section).getByRole('group', { name: 'Übergabedokumentation' });
    expect(
      within(group)
        .getAllByRole('heading', { level: 5 })
        .map((h) => h.textContent)
    ).toEqual([
      'Prüfungen, die eine Anfrage verlangen kann',
      'Positionen, die nicht gefordert werden können',
    ]);
    expect(
      within(group).getByRole('heading', {
        level: 5,
        name: 'Prüfungen, die eine Anfrage verlangen kann',
      })
    ).toBeTruthy();
    expect(
      within(group).getByRole('heading', {
        level: 5,
        name: 'Positionen, die nicht gefordert werden können',
      })
    ).toBeTruthy();
    expect(within(group).getByText('Grund-Code · toString')).toBeTruthy();
    expect(statements(section)).toEqual([
      ['Geführt', 'Studio hat ein Formular für genau diese Version.'],
      [
        'Feldunterstützung',
        'Die oben gezählten Positionen und die Prüfungen, die eine Kundenanfrage verlangen kann.',
      ],
      [
        'Konformität',
        'Ob ein Produkt die Vorlage und eine Anfrage erfüllt. Studio prüft jedes Produkt; maßgeblich ist die Prüfung auf dem Server.',
      ],
      [
        'Annahme beim Empfänger',
        'Ob ein anderes System das Paket annimmt. Das kann nur dieses System zeigen. Diese Seite prüft es nicht.',
      ],
    ]);
  });

  it('explains in German why no figures are shown', () => {
    publish(limits, 'v0');
    open('de');
    coverage('Unterstützung');
    fireEvent.click(screen.getByRole('button', { name: /^IDTA 02004 · v2\.0\.3/ }));
    const section = screen.getByRole('region', { name: 'Felder für Kundenanfragen' });
    expect(
      within(section).getByText(
        'Die Zahlen für diese Version passen nicht zu dieser Studio-Version und werden nicht angezeigt. Die Felder des Servers stehen unter „Anforderungen gestalten“.'
      )
    ).toBeTruthy();
  });

  it('lists the checks of a guide that offers only one kind', () => {
    publish({ fields: 5, usable: 5, operators: { present: 5 }, excluded: [] });
    open();
    fireEvent.change(screen.getByRole('combobox', { name: 'Coverage' }), {
      target: { value: 'guided' },
    });
    fireEvent.click(screen.getByRole('button', { name: /^IDTA 02004 · v2\.0\.3/ }));
    const group = within(screen.getByRole('region')).getByRole('group');
    expect(
      within(group)
        .getAllByRole('heading', { level: 5 })
        .map((h) => h.textContent)
    ).toEqual(['Checks a request can ask for']);
    expect(
      within(group)
        .getAllByRole('listitem')
        .map((item) => item.textContent)
    ).toEqual(['Has a value · 5 positions']);
  });

  it('marks a limited release in every list that shows it, not only under the limits filter', () => {
    publish(limits);
    open();
    // All results show the newest patch. The guided one is earlier and needs the history.
    expect(screen.getAllByRole('listitem')).toHaveLength(1);
    fireEvent.click(screen.getByLabelText('Include older patches'));
    const newest = screen.getByRole('button', { name: /^IDTA 02004 · v2\.0\.4/ });
    expect(newest.textContent).not.toMatch(/buyer field/i);
    const guided = () => screen.getByRole('button', { name: /^IDTA 02004 · v2\.0\.3/ });
    expect(guided().textContent).toContain('2 buyer fields unavailable');
    fireEvent.change(screen.getByRole('combobox', { name: 'Coverage' }), {
      target: { value: 'guided' },
    });
    expect(screen.getAllByRole('listitem')).toHaveLength(1);
    expect(guided().textContent).toContain('2 buyer fields unavailable');
  });

  it('adds up the positions both guides of a shared file cannot use and names each guide', () => {
    publishPair(oneExcluded, {
      fields: 4,
      usable: 2,
      operators: { present: 2 },
      excluded: [
        { field: 'Example.Other', reason: 'conflictingType' },
        { field: 'Example.Third', reason: 'typeMismatch' },
      ],
    });
    open('en', sharedLibrary, sharedCatalogue);
    const row = screen.getByRole('button', { name: /^IDTA 02001 · v1\.0\.3/ });
    expect(row.textContent).toContain('3 buyer fields unavailable');
    fireEvent.click(row);
    const section = screen.getByRole('region', { name: 'Fields for buyer requests' });
    const groups = within(section).getAllByRole('group');
    expect(groups.map((group) => group.getAttribute('aria-label'))).toEqual([
      'Example module',
      'Example assembly',
    ]);
    // A reader who does not use the accessible names sees which guide each block is for.
    expect(within(groups[0]).getByText('Example module')).toBeTruthy();
    expect(within(groups[1]).getByText('Example assembly')).toBeTruthy();
    expect(groups.map(figures)).toEqual([
      ['Positions in this release2', 'Can be required1', 'Cannot be required1'],
      ['Positions in this release4', 'Can be required2', 'Cannot be required2'],
    ]);
  });

  it('keeps a shared release in the limits filter when only its second guide has a limit', () => {
    publishPair(complete, oneExcluded);
    open('en', sharedLibrary, sharedCatalogue);
    coverage('Coverage');
    const row = screen.getByRole('button', { name: /^IDTA 02001 · v1\.0\.3/ });
    expect(row.textContent).toContain('1 buyer field unavailable');
    fireEvent.click(row);
    const section = screen.getByRole('region', { name: 'Fields for buyer requests' });
    const [primary, companion] = within(section).getAllByRole('group');
    expect(within(primary).queryByText('Example.Part')).toBeNull();
    expect(within(companion).getByText('Example.Part')).toBeTruthy();
  });

  it('says the figures are unavailable when one guide of a shared file has none, even if the other has limits', () => {
    publishPair(oneExcluded, { ...oneExcluded, fieldsSha256: 'e'.repeat(64) });
    open('en', sharedLibrary, sharedCatalogue);
    const row = screen.getByRole('button', { name: /^IDTA 02001 · v1\.0\.3/ });
    // The missing figures decide the notice. The one known exclusion is not counted there.
    expect(row.textContent).toContain('Buyer field figures unavailable');
    expect(row.textContent).not.toMatch(/\d buyer fields? unavailable/);
    fireEvent.click(row);
    const section = screen.getByRole('region', { name: 'Fields for buyer requests' });
    const [known, unknown] = within(section).getAllByRole('group');
    expect(figures(known)).toEqual([
      'Positions in this release2',
      'Can be required1',
      'Cannot be required1',
    ]);
    expect(within(known).getByText('Example.Part')).toBeTruthy();
    expect(figures(unknown)).toEqual([]);
    expect(within(unknown).getByText(/do not match this version of Studio/)).toBeTruthy();
  });

  it('shows markup in a path or a reason as text and creates no element from it', () => {
    const markup = [
      '<img src=x onerror=alert(1)>',
      'javascript:alert(1)',
      '<style>body{display:none}</style>',
      '<script>alert(1)</script>',
    ];
    publish({
      fields: 3,
      usable: 1,
      operators: { present: 1 },
      excluded: [
        { field: markup[0], reason: markup[2] },
        { field: markup[1], reason: markup[3] },
      ],
    });
    open();
    coverage('Coverage');
    fireEvent.click(screen.getByRole('button', { name: /^IDTA 02004 · v2\.0\.3/ }));
    const section = screen.getByRole('region', { name: 'Fields for buyer requests' });
    const [, excluded] = within(section).getAllByRole('list');
    expect(
      within(excluded)
        .getAllByRole('listitem')
        .map((item) => item.textContent)
    ).toEqual([markup[0] + 'Reason code · ' + markup[2], markup[1] + 'Reason code · ' + markup[3]]);
    expect(document.querySelectorAll('img, style, script, link')).toHaveLength(0);
    expect(within(section).queryAllByRole('link')).toEqual([]);
  });

  it('saves the listed releases as CSV without asking the server', async () => {
    publish(limits);
    open();
    coverage('Coverage');
    const create = vi.fn((file: Blob) => (file ? 'blob:catalogue' : ''));
    const revoke = vi.fn();
    vi.stubGlobal(
      'URL',
      class extends URL {
        static createObjectURL = create;
        static revokeObjectURL = revoke;
      }
    );
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    vi.useFakeTimers({ toFake: ['setTimeout'] });
    try {
      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: 'Save CSV' }));
      });
      expect(click.mock.instances).toMatchObject([
        { download: 'IDTA-catalogue.csv', href: 'blob:catalogue' },
      ]);
      vi.runOnlyPendingTimers();
      expect(revoke).toHaveBeenCalledWith('blob:catalogue');
    } finally {
      vi.useRealTimers();
      click.mockRestore();
    }
    expect(create).toHaveBeenCalledTimes(1);
    const [file] = create.mock.calls[0];
    expect(file.type).toBe('text/csv;charset=utf-8');
    const lines = (await file.text()).split('\r\n');
    expect(lines).toHaveLength(3);
    expect(lines[1]).toMatch(/^"IDTA 02004","Handover Documentation","published","v2\.0\.3",/);
    expect(
      lines[1].endsWith(
        ',"02004","5","3","present 3, equals 1",' +
          '"Document.Part (conflictingType), Document.Later (toString)"'
      )
    ).toBe(true);
    expect(screen.queryByText('CSV was not saved.')).toBeNull();
  });

  it('builds the index once while the supplier types and filters', () => {
    publish(limits);
    vi.mocked(indexLibrary).mockClear();
    open();
    const search = screen.getByRole('searchbox');
    for (const query of ['H', 'Ha', 'Han', 'Hand', 'Handover 02004'])
      fireEvent.change(search, { target: { value: query } });
    fireEvent.change(screen.getByRole('combobox', { name: 'Coverage' }), {
      target: { value: 'guided' },
    });
    coverage('Coverage');
    expect(screen.getAllByRole('listitem')).toHaveLength(1);
    expect(indexLibrary).toHaveBeenCalledTimes(1);
  });
});

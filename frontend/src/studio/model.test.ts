import { describe, expect, it, vi } from 'vitest';
import { guess, proposeUpdate, toDrafts } from './catalogue';
import { indexIdentities, quickIssues } from './productChecks';
import {
  append,
  assureField,
  attachTemplate,
  changeId,
  children,
  compareDefinitions,
  createDraft,
  currentCitations,
  diff,
  duplicate,
  examples,
  iec61360Id,
  legacyReferences,
  restorableReferences,
  restoreReferences,
  updateReferences,
  identities,
  importDraft,
  instantiate,
  langValues,
  lookup,
  nameplate,
  partPath,
  putFile,
  removeAt,
  setText,
  shellOf,
  snapshot,
  subRef,
  textOf,
} from './model';
import type { Catalogue, Element, FilePart, Submodel, Template } from './types';

const nameplateSemantic = 'https://admin-shell.io/idta/cds/nameplate/4';
const required = [{ type: 'SMT/Cardinality', value: 'One', kind: 'TemplateQualifier' }];
const make = (idShort: string, modelType = 'Property'): Element => ({ idShort, modelType });
function templates(): Catalogue {
  const sub: Submodel = {
    modelType: 'Submodel',
    id: 'template',
    kind: 'Template',
    semanticId: subRef(nameplateSemantic),
    submodelElements: [
      {
        ...make('ManufacturerName', 'MultiLanguageProperty'),
        qualifiers: required,
        value: [{ language: 'en', text: 'Fictional template name' }],
      },
      {
        ...make('AddressInformation', 'SubmodelElementCollection'),
        qualifiers: required,
        value: [make('CityName', 'MultiLanguageProperty'), make('PostalCode'), make('CountryCode')],
      },
      make('TypeNameOfProduct', 'MultiLanguageProperty'),
      make('SerialNumber'),
      make('ArticleNumber'),
      make('UniqueProductIdentifier'),
      make('ProductBatchOrLotId'),
      make('DateOfManufacture'),
      make('CompanyLogo', 'File'),
      {
        ...make('Markings', 'SubmodelElementList'),
        value: [
          {
            ...make('Marking__00__', 'SubmodelElementCollection'),
            qualifiers: required,
            value: [make('MarkingFile', 'File'), make('TypeOfConformityRegulation')],
          },
        ],
      },
    ],
  };
  const definition = {
    id: 'urn:test:cd',
    ...make('Label', 'ConceptDescription'),
    displayName: [{ language: 'en', text: 'X'.repeat(74) }],
  };
  const base: Template = {
    title: 'Digital Nameplate',
    number: '02006',
    version: '4.0',
    semanticId: nameplateSemantic,
    sha256: 'sha',
    environment: { submodels: [sub], conceptDescriptions: [definition] },
  };
  const technical: Template = {
    ...base,
    number: '02003',
    semanticId: 'urn:test:tech',
    environment: {
      submodels: [{ ...sub, semanticId: subRef('urn:test:tech') }],
      conceptDescriptions: [structuredClone(definition)],
    },
  };
  return {
    '02006': base,
    '02003': technical,
    '02004': { ...technical, number: '02004', semanticId: 'urn:test:docs' },
    '02034': { ...technical, number: '02034', semanticId: 'urn:test:materials' },
    '02066': { ...technical, number: '02066', semanticId: 'urn:test:variables' },
  };
}
const file: FilePart = {
  path: '/aasx/files/Prüf Bild.png',
  data: 'AA==',
  size: 1,
  media: 'image/png',
  role: 'file',
  sha256: 'test',
};
const init = () => createDraft(templates()['02006'], 'Unit', 'Instance');
const load = (headers: string[], rows: string[][]) =>
  toDrafts(
    templates(),
    { columns: headers, rows, sha256: 'source' },
    guess(headers),
    [],
    'source.csv',
    null
  );

describe('product identity and preservation', () => {
  it.each([true, false])(
    'uses the pinned path when a spare part repeats a field (first=%s)',
    (first) => {
      const d = init();
      const sm = nameplate(d)!;
      const elements = children(sm);
      const original = lookup(sm, 'SerialNumber')!;
      const spare = { ...make('SerialNumber'), value: 'SPARE-7' };
      const postal = { ...make('PostalCode'), value: '99999' };
      const part = { ...make('SparePart', 'SubmodelElementCollection'), value: [spare, postal] };
      elements.splice(first ? 0 : elements.length, 0, part);
      expect(lookup(sm, 'SerialNumber')).toBe(original);
      d.buyer = examples[0];
      expect(
        quickIssues(d, indexIdentities([d]), templates()).some((i) => i.key === 'SerialNumber')
      ).toBe(true);
      elements.splice(elements.indexOf(original), 1);
      expect(lookup(sm, 'SerialNumber')).toBeUndefined();
      setText(assureField(d, templates(), 'SerialNumber'), 'PRODUCT-1');
      setText(assureField(d, templates(), 'PostalCode'), '52062');
      expect(textOf(lookup(sm, 'SerialNumber'))).toBe('PRODUCT-1');
      expect(textOf(lookup(sm, 'PostalCode'))).toBe('52062');
      expect([spare.value, postal.value]).toEqual(['SPARE-7', '99999']);
    }
  );

  it('drops the coded identifier only when a literal changes or its product is duplicated', () => {
    const original = init();
    const serial = lookup(nameplate(original), 'SerialNumber')!;
    const ref = subRef('urn:coded:serial:5');
    serial.value = '005';
    serial.valueId = ref;
    setText(serial, '005');
    expect(serial.valueId).toBe(ref);
    const copy = duplicate(original, 'Copy', 'Instance');
    expect(lookup(nameplate(copy), 'SerialNumber')?.valueId).toBeUndefined();
    expect(serial.valueId).toBe(ref);
    setText(serial, '006');
    expect(serial.valueId).toBeUndefined();
  });

  it('generates distinct unit IDs, strips template values and retains optional fields unpopulated', () => {
    const a = init(),
      b = init();
    expect(new Set([...identities(a), ...identities(b)]).size).toBe(6);
    expect(nameplate(a)?.kind).toBe('Instance');
    expect(shellOf(a)?.submodels).toEqual([subRef(nameplate(a)!.id)]);
    expect(lookup(nameplate(a), 'ManufacturerName')?.qualifiers).toBeUndefined();
    expect(textOf(lookup(nameplate(a), 'ManufacturerName'))).toBe('');
    expect(lookup(nameplate(a), 'Markings')).toBeUndefined();
    expect(lookup(nameplate(a), 'CompanyLogo')?.contentType).toBeUndefined();
    expect(a.environment.conceptDescriptions![0].displayName![0].text.length).toBe(74);
  });

  it('renames model links without rewriting semantics, concept descriptions or property literals', () => {
    const d = init();
    const sub = nameplate(d)!;
    const previous = sub.id;
    const el = lookup(sub, 'SerialNumber')!;
    el.semanticId = subRef(previous);
    el.value = previous;
    d.environment.conceptDescriptions![0].semanticId = subRef(previous);
    sub.submodelElements!.push({ ...make('Pointer', 'ReferenceElement'), value: subRef(previous) });
    changeId(d, 0, 'urn:changed');
    expect(shellOf(d)?.submodels).toEqual([subRef('urn:changed')]);
    expect(lookup(sub, 'Pointer')?.value).toEqual(subRef('urn:changed'));
    expect(el.semanticId).toEqual(subRef(previous));
    expect(textOf(el)).toEqual(previous);
    expect(d.environment.conceptDescriptions![0].semanticId).toEqual(subRef(previous));
  });

  it('retains the parent shell across template additions and blocks definition conflicts', () => {
    const c = templates(),
      d = init(),
      id = shellOf(d)!.id;
    attachTemplate(d, c['02003']);
    expect(shellOf(d)!.id).toBe(id);
    expect(shellOf(d)!.submodels?.length).toBe(2);
    expect(d.environment.conceptDescriptions).toHaveLength(1);
    expect(() => attachTemplate(d, c['02003'])).toThrow('already present');
    const other = init();
    other.environment.conceptDescriptions![0].idShort = 'LocalChange';
    expect(() => attachTemplate(other, c['02003'])).toThrow('conflicts');
    expect(other.environment.submodels).toHaveLength(1);
    expect(compareDefinitions(other, c).changed).toHaveLength(1);
    other.environment.conceptDescriptions = [];
    expect(compareDefinitions(other, c).missing).toHaveLength(1);
  });

  it('clears unit-specific data and starts a fresh history when duplicating', () => {
    const d = init();
    for (const key of [
      'SerialNumber',
      'UniqueProductIdentifier',
      'DateOfManufacture',
      'ProductBatchOrLotId',
    ])
      setText(lookup(nameplate(d), key)!, 'old');
    setText(lookup(nameplate(d), 'PostalCode')!, '01706');
    d.citations.push({
      key: 'PostalCode.en',
      value: '01706',
      file: 'source',
      text: '01706',
      sha256: 'source',
    });
    const clone = duplicate(d, 'Second', 'Type');
    expect(new Set([...identities(d), ...identities(clone)]).size).toBe(6);
    expect(clone.citations).toHaveLength(0);
    expect(shellOf(clone)!.assetInformation.assetKind).toBe('Type');
    expect(textOf(lookup(nameplate(clone), 'PostalCode'))).toBe('01706');
    for (const key of [
      'SerialNumber',
      'UniqueProductIdentifier',
      'DateOfManufacture',
      'ProductBatchOrLotId',
    ]) {
      expect(textOf(lookup(nameplate(clone), key))).toBe('');
      expect(textOf(lookup(nameplate(d), key))).toBe('old');
    }
  });

  it('reports exactly the changed value when editing an existing product', () => {
    const d = init();
    setText(lookup(nameplate(d), 'PostalCode')!, '01234');
    const opened = importDraft(
      {
        environment: d.environment,
        files: [],
        source: {
          format: 'xml',
          target: '3.0',
          sha256: 'sha',
          size: 1,
          issues: [],
          engine: 'test',
        },
      },
      'existing.xml'
    );
    setText(lookup(nameplate(opened), 'PostalCode')!, '52062');
    const changes = diff(opened.baseline!.fields, snapshot(opened));
    expect(changes).toHaveLength(1);
    expect(changes[0]).toMatchObject({ from: '01234', to: '52062' });
    expect(identities(opened)).toEqual(identities(d));
    expect(opened.format).toBe('xml');
    expect(opened.target).toBe('3.0');
  });
});

describe('file and value handling', () => {
  it('retains shared files and removes bytes when their last group disappears', () => {
    const d = init(),
      sm = nameplate(d)!;
    const logo = lookup(sm, 'CompanyLogo')!;
    const marking = assureField(d, templates(), 'MarkingFile');
    putFile(d, logo, file);
    putFile(d, marking, file);
    expect(d.files).toHaveLength(1);
    expect(logo.value).toBe('/aasx/files/Pr%C3%BCf%20Bild.png');
    expect(partPath(textOf(logo))).toEqual(file.path);
    putFile(d, logo);
    expect(logo.contentType).toBeUndefined();
    expect(d.files).toHaveLength(1);
    removeAt(d, sm, children(sm).indexOf(lookup(sm, 'Markings')!));
    expect(d.files).toHaveLength(0);
  });

  it('allocates distinct paths when different files use one name', () => {
    const d = init(),
      sm = nameplate(d)!;
    putFile(d, lookup(sm, 'CompanyLogo')!, file);
    const mark = assureField(d, templates(), 'MarkingFile');
    putFile(d, mark, { ...file, sha256: 'different' });
    expect(d.files.map((item) => item.path)).toEqual([file.path, '/aasx/files/Prüf Bild-2.png']);
    putFile(d, mark, undefined, { value: 'https://example.com/image', media: '' });
    expect(d.files).toHaveLength(1);
    expect(mark.contentType).toBeUndefined();
  });

  it('creates list members without the template idShort and keeps language values independent', () => {
    const t = templates()['02006'].environment.submodels![0];
    const mark = lookup(t, 'Markings')!;
    const list = instantiate(mark);
    append(list, children(mark)[0]);
    expect(children(list)).toHaveLength(2);
    expect(children(list).every((child) => child.idShort === undefined)).toBe(true);
    const product = make('Name', 'MultiLanguageProperty');
    setText(product, 'Pump');
    setText(product, 'Pumpe', 'de');
    setText(product, '', 'en');
    expect(langValues(product)).toEqual([{ language: 'de', text: 'Pumpe' }]);
    setText(product, 'Motor', 'DE');
    expect(textOf(product, 'de')).toBe('Motor');
  });
});

describe('catalogue and recipient rules', () => {
  it('preserves displayed codes and binds every source row to a draft', () => {
    const rows = load(
      ['Produkt', 'Hersteller', 'PLZ', 'Ort', 'Land', 'Seriennummer'],
      [
        ['P-1', 'Supplier', '00100', 'Bonn', 'DE', '009'],
        ['', '', '', '', '', ''],
      ]
    );
    expect(rows).toHaveLength(2);
    expect(textOf(lookup(nameplate(rows[0]), 'SerialNumber'))).toBe('009');
    expect(textOf(lookup(nameplate(rows[0]), 'PostalCode'))).toBe('00100');
    expect(rows[0].citations.find((c) => c.key === 'PostalCode.en')).toMatchObject({
      row: 2,
      value: '00100',
      sha256: 'source',
    });
    expect(rows[1].sourceRow?.row).toBe(3);
    expect(
      quickIssues(rows[1], indexIdentities(rows), templates()).some((i) => i.group === 'input')
    ).toBe(true);
  });

  it('marks both colliding rows without altering the input IDs', () => {
    const rows = load(
      ['SKU', 'Shell ID', 'submodel_id'],
      [
        ['A', 'urn:same', 'urn:s:1'],
        ['B', 'urn:same', 'urn:s:2'],
      ]
    );
    for (const row of rows) {
      expect(shellOf(row)?.id).toBe('urn:same');
      expect(
        quickIssues(row, indexIdentities(rows), templates())
          .filter((i) => i.group === 'identity')
          .map((i) => i.key)
      ).toEqual(['shell']);
      expect(shellOf(row)?.submodels).toEqual([subRef(nameplate(row)!.id)]);
    }
  });

  it('separates buyer requirements, local template checks and source problems', () => {
    const [d] = load(
      ['Item', 'Product name', 'SerialNumber', 'URL', 'logo', 'assetKind'],
      [['A', 'Motor', '001', 'https://example.com', 'missing.png', 'unexpected']]
    );
    d.buyer = examples[0];
    expect(
      quickIssues(d, indexIdentities([d]), templates()).filter((i) => i.group === 'buyer')
    ).toHaveLength(0);
    d.buyer = examples[1];
    const issues = quickIssues(d, indexIdentities([d]), templates());
    expect(issues.filter((i) => i.group === 'buyer').map((i) => i.key)).toEqual([
      'TypeNameOfProduct.de',
    ]);
    expect(issues.filter((i) => i.group === 'files').map((i) => i.key)).toEqual(['CompanyLogo']);
    expect(issues.filter((i) => i.group === 'input')).toHaveLength(2);
    expect(issues.filter((i) => i.group === 'template')).toHaveLength(4);
  });
});

it('does not retarget an ambiguous model reference when repairing duplicate IDs', () => {
  const d = init();
  attachTemplate(d, templates()['02003']);
  const first = nameplate(d)!.id;
  changeId(d, 1, first);
  changeId(d, 1, 'urn:changed');
  expect(d.environment.submodels?.map((sm) => sm.id)).toEqual([first, 'urn:changed']);
  expect(shellOf(d)?.submodels).toEqual([subRef(first), subRef(first)]);
});

it('keeps originally ambiguous links unresolved when duplicating the whole product', () => {
  const d = init();
  attachTemplate(d, templates()['02003']);
  const old = nameplate(d)!.id;
  changeId(d, 1, old);
  nameplate(d)!.submodelElements!.push({
    modelType: 'ReferenceElement',
    idShort: 'UnitLink',
    value: subRef(old),
  });
  const original = structuredClone(d);
  const copy = duplicate(d, 'Review links', 'Instance');
  expect(lookup(nameplate(copy), 'UnitLink')!.value).toEqual(subRef(old));
  expect(shellOf(copy)?.submodels).toEqual([subRef(old), subRef(old)]);
  expect(new Set(identities(copy)).size).toBe(4);
  expect(identities(copy)).not.toContain(old);
  expect(
    quickIssues(copy, indexIdentities([copy]), templates()).some((issue) => issue.key === 'shell')
  ).toBe(true);
  expect(d).toEqual(original);
});

it('remaps unique local model roots together and preserves key tails and metadata', () => {
  const d = init();
  attachTemplate(d, templates()['02003']);
  const old = d.environment.submodels![1].id;
  const root = shellOf(d)!.id;
  const tail = { type: 'Property', value: old };
  nameplate(d)!.submodelElements!.push(
    {
      modelType: 'ReferenceElement',
      idShort: 'UnitLink',
      semanticId: subRef(old),
      value: { type: 'ModelReference', keys: [...subRef(old).keys, tail] },
    },
    {
      modelType: 'ReferenceElement',
      idShort: 'ShellLink',
      value: { type: 'ModelReference', keys: [{ type: 'AssetAdministrationShell', value: root }] },
    },
    {
      modelType: 'ReferenceElement',
      idShort: 'PublicLink',
      value: { type: 'ExternalReference', keys: [{ type: 'GlobalReference', value: old }] },
    }
  );
  const copy = duplicate(d, 'Review links', 'Instance');
  const next = copy.environment.submodels![1].id;
  expect(next).not.toBe(old);
  expect(shellOf(copy)?.submodels).toEqual(copy.environment.submodels!.map((sm) => subRef(sm.id)));
  const link = lookup(nameplate(copy), 'UnitLink')!;
  expect(link.semanticId).toEqual(subRef(old));
  expect(link.value).toEqual({ type: 'ModelReference', keys: [...subRef(next).keys, tail] });
  expect(lookup(nameplate(copy), 'ShellLink')!.value).toEqual({
    type: 'ModelReference',
    keys: [{ type: 'AssetAdministrationShell', value: shellOf(copy)!.id }],
  });
  expect(lookup(nameplate(copy), 'PublicLink')!.value).toEqual({
    type: 'ExternalReference',
    keys: [{ type: 'GlobalReference', value: old }],
  });
});

it('leaves an external reference alone even when its first key names a local submodel', () => {
  const d = init();
  const old = nameplate(d)!.id;
  const outside = { type: 'ExternalReference', keys: [{ type: 'Submodel', value: old }] };
  nameplate(d)!.submodelElements!.push({
    modelType: 'ReferenceElement',
    idShort: 'PublicLink',
    value: structuredClone(outside),
  });
  const copy = duplicate(d, 'Review links', 'Instance');
  expect(nameplate(copy)!.id).not.toBe(old);
  expect(lookup(nameplate(copy), 'PublicLink')!.value).toEqual(outside);
  changeId(d, 0, 'urn:changed');
  expect(shellOf(d)?.submodels).toEqual([subRef('urn:changed')]);
  expect(lookup(nameplate(d), 'PublicLink')!.value).toEqual(outside);
});

it('does not retarget links to a shell ID that two shells share', () => {
  const d = init();
  const old = shellOf(d)!.id;
  const link = { type: 'ModelReference', keys: [{ type: 'AssetAdministrationShell', value: old }] };
  d.environment.assetAdministrationShells!.push(structuredClone(shellOf(d)!));
  nameplate(d)!.submodelElements!.push({
    modelType: 'ReferenceElement',
    idShort: 'ShellLink',
    value: structuredClone(link),
  });
  changeId(d, 'shell', 'urn:changed');
  expect(d.environment.assetAdministrationShells!.map((shell) => shell.id)).toEqual([
    'urn:changed',
    old,
  ]);
  expect(lookup(nameplate(d), 'ShellLink')!.value).toEqual(link);
  const copy = duplicate(d, 'Review links', 'Instance');
  expect(shellOf(copy)!.id).not.toBe('urn:changed');
  expect(lookup(nameplate(copy), 'ShellLink')!.value).toEqual(link);
});

it('remaps every link of a product with 77 submodels and leaves none dangling', () => {
  const d = init();
  const first = nameplate(d)!;
  const ids = Array.from({ length: 77 }, (_, i) => (i ? 'urn:unit:part:' + i : first.id));
  d.environment.submodels = ids.map((id, i) => ({
    ...(i ? { modelType: 'Submodel' } : first),
    id,
    // Each submodel points at its successor, so one missed ID leaves a stale link.
    submodelElements: [
      ...(i ? [] : (first.submodelElements ?? [])),
      { modelType: 'ReferenceElement', idShort: 'Next', value: subRef(ids[(i + 1) % 77]) },
    ],
  }));
  shellOf(d)!.submodels = ids.map(subRef);
  let nodes = 0;
  JSON.stringify(d.environment, (_, value: unknown) => {
    if (value && typeof value === 'object') nodes++;
    return value;
  });
  // One pass reads each node once. A pass per submodel would read them 78 times.
  const entries = vi.spyOn(Object, 'entries');
  const copy = duplicate(d, 'Large copy', 'Instance');
  const reads = entries.mock.calls.length;
  entries.mockRestore();
  expect(reads).toBeGreaterThan(77);
  expect(reads).toBeLessThanOrEqual(nodes);
  const next = copy.environment.submodels!.map((sm) => sm.id);
  expect(new Set([...ids, ...next]).size).toBe(154);
  expect(shellOf(copy)?.submodels).toEqual(next.map(subRef));
  expect(copy.environment.submodels!.map((sm) => sm.submodelElements!.slice(-1)[0].value)).toEqual(
    next.map((_, i) => subRef(next[(i + 1) % 77]))
  );
});

it('withdraws source citations when an advanced edit changes the original value', () => {
  const [d] = load(['manufacturer_en', 'city_en'], [['Example', 'Kiel']]);
  expect(currentCitations(d)).toHaveLength(2);
  const city = lookup(nameplate(d), 'CityName')!;
  setText(city, 'Frankfurt', 'de');
  expect(currentCitations(d)).toHaveLength(2);
  setText(city, 'Berlin', 'en');
  expect(currentCitations(d).map((c) => c.key)).toEqual(['ManufacturerName.en']);
});

it('does not replace an imported field of another model type via the guided form', () => {
  const d = init();
  const item = lookup(nameplate(d), 'CompanyLogo')!;
  item.modelType = 'Property';
  item.value = 'Original';
  expect(() => assureField(d, templates(), 'CompanyLogo')).toThrow('differs');
  expect(item.value).toBe('Original');
});

describe('order updates', () => {
  const headers = ['unit', 'shell_id', 'global_asset_id', 'submodel_id', 'postal_code', 'city_en'];
  const mapping = guess(headers);
  const [previous] = load(headers, [
    ['Motor A', 'urn:shell', 'urn:asset', 'urn:sub', '10115', 'Berlin'],
  ]);
  const [incoming] = load(headers, [['', 'urn:shell', 'urn:asset', '', '10117', '']]);
  it('keeps identifiers, alternate languages, supplementary files and unmapped submodels', () => {
    const base = structuredClone(previous);
    base.buyer = examples[1];
    attachTemplate(base, templates()['02003']);
    setText(lookup(nameplate(base), 'CityName')!, 'Berlin', 'de');
    putFile(base, lookup(nameplate(base), 'CompanyLogo')!, file);
    const next = proposeUpdate(
      templates(),
      incoming,
      indexIdentities([base]),
      indexIdentities([incoming]),
      mapping
    )!;
    expect(identities(next)).toEqual(identities(base));
    expect(next.id).toBe(base.id);
    expect(next.label).toBe('Motor A');
    expect(textOf(lookup(nameplate(next), 'PostalCode'))).toBe('10117');
    expect(textOf(lookup(nameplate(base), 'PostalCode'))).toBe('10115');
    expect(textOf(lookup(nameplate(next), 'CityName'), 'de')).toBe('Berlin');
    expect(next.files).toEqual(base.files);
    expect(next.buyer).toEqual(base.buyer);
    expect(next.environment.submodels?.[1]).toEqual(base.environment.submodels?.[1]);
  });
  it('refuses cross-role collisions and rechecks edits against the saved catalogue', () => {
    const peer = init();
    changeId(peer, 0, 'urn:asset');
    const index = indexIdentities([previous, peer]);
    expect(
      proposeUpdate(templates(), incoming, index, indexIdentities([incoming]), mapping)
    ).toBeUndefined();
    const conflicts = (draft: typeof peer) =>
      quickIssues(draft, index, templates())
        .filter((i) => i.group === 'identity')
        .map((i) => i.key);
    expect(conflicts(previous)).toEqual(['asset']);
    expect(conflicts(peer)).toEqual(['submodels[0].id']);
    const edited = structuredClone(previous);
    changeId(edited, 'asset', 'urn:fixed');
    expect(conflicts(edited)).toEqual([]);
    changeId(edited, 'asset', 'urn:shell');
    expect(conflicts(edited)).toEqual(['shell', 'asset']);
  });
  it('offers no update on partial, conflicting, ambiguous, or example identities', () => {
    for (const [shell, asset, sub] of [
      ['urn:shell', '', ''],
      ['', 'urn:asset', ''],
      ['urn:shell', 'urn:other', ''],
      ['urn:shell', 'urn:asset', 'urn:other'],
    ]) {
      const [item] = load(headers, [['Unit', shell, asset, sub, '10117', '']]);
      expect(
        proposeUpdate(
          templates(),
          item,
          indexIdentities([previous]),
          indexIdentities([item]),
          mapping
        )
      ).toBeUndefined();
    }
    for (const [old, rows] of [
      [[previous, previous], [incoming]],
      [[previous], [incoming, incoming]],
      [[{ ...previous, example: true }], [incoming]],
    ]) {
      expect(
        proposeUpdate(templates(), incoming, indexIdentities(old), indexIdentities(rows), mapping)
      ).toBeUndefined();
    }
  });
});

it('flags the second marking when only the first has been filled', () => {
  const d = init();
  setText(assureField(d, templates(), 'TypeOfConformityRegulation'), 'Test');
  putFile(d, assureField(d, templates(), 'MarkingFile'), file);
  const group = lookup(nameplate(d), 'Markings')!;
  const spec = lookup(templates()['02006'].environment.submodels![0], 'Markings')!;
  append(group, children(spec)[0]);
  const keys = quickIssues(d, indexIdentities([d]), templates()).map((item) => item.key);
  expect(keys).toContain('Markings[1].MarkingFile');
  expect(keys).toContain('Markings[1].TypeOfConformityRegulation');

  const missing = lookup(children(group)[1], 'MarkingFile')!;
  setText(missing, '/files/missing.svg');
  const issue = quickIssues(d, indexIdentities([d]), templates()).find(
    (item) => item.group === 'files'
  );
  const listIndex = children(nameplate(d)!).indexOf(group);
  expect(issue?.key).toBe(`submodels[0].submodelElements[${listIndex}].value[1].value[0]`);
});

describe('IEC 61360 template references', () => {
  function withEntry() {
    const catalogue = templates();
    const cd = catalogue['02006'].environment.conceptDescriptions![0];
    cd.embeddedDataSpecifications = [
      {
        dataSpecification: {
          type: 'ExternalReference',
          keys: [{ type: 'GlobalReference', value: iec61360Id + '/0' }],
        },
        dataSpecificationContent: {
          modelType: 'DataSpecificationIec61360',
          definition: iec61360Id + '/0',
        },
      },
    ];
    const product = createDraft(catalogue['02006'], 'Example', 'Instance');
    return { catalogue, product };
  }
  it('updates and reverses the template reference alone without changing previous revisions or the catalogue', () => {
    const { catalogue, product } = withEntry();
    const before = snapshot(product);
    const original = product.environment.conceptDescriptions;
    expect(legacyReferences(product)).toHaveLength(1);
    updateReferences(product);
    const changes = diff(before, snapshot(product));
    expect(changes).toHaveLength(1);
    expect(changes[0]).toMatchObject({ from: iec61360Id + '/0', to: iec61360Id });
    expect(changes[0].key).toContain('.dataSpecification.keys[0].value');
    expect(original).toEqual(catalogue['02006'].environment.conceptDescriptions);
    expect(restorableReferences(product, catalogue)).toHaveLength(1);
    restoreReferences(product, catalogue);
    expect(snapshot(product)).toEqual(before);
    updateReferences(product);
    product.environment.conceptDescriptions![0].idShort = 'LocalChange';
    expect(restorableReferences(product, catalogue)).toEqual([]);
    restoreReferences(product, catalogue);
    expect(product.environment.conceptDescriptions![0].idShort).toBe('LocalChange');
  });
  it('preserves original-definition buyer rules, other references, version 3.0 and unlisted variants', () => {
    const { product } = withEntry();
    const before = snapshot(product);
    product.buyer = { ...examples[0], require: ['definitions'] };
    expect(() => updateReferences(product)).toThrow('original concept descriptions');
    product.buyer = null;
    product.target = '3.0';
    updateReferences(product);
    expect(snapshot(product)).toEqual(before);
    product.target = '3.1';
    const ref =
      product.environment.conceptDescriptions![0].embeddedDataSpecifications![0].dataSpecification;
    ref.keys[0].value = iec61360Id + '/0/extra';
    expect(legacyReferences(product)).toHaveLength(0);
    ref.keys[0].value = iec61360Id + '/0';
    ref.keys.push({ type: 'FragmentReference', value: 'fragment' });
    expect(legacyReferences(product)).toHaveLength(0);
  });
});

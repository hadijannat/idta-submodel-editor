// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { ensureSlot, guideTree, outsideBounds } from '../src/studio/guideTree';
import { sameTarget, schemeOptions, selectedScheme } from '../src/studio/guideBindings';
import { children, instanceOf, lookup } from '../src/studio/model';
import { guide } from './publishedFixtures';

it('binds by reference type and every ordered key while retaining optional annotations', () => {
  const submodel = { type: 'Submodel', value: 'urn:demo:plant' };
  const property = { type: 'Property', value: 'Rate' };
  const target = { type: 'ModelReference', keys: [submodel, property] };
  const annotated = {
    ...structuredClone(target),
    referredSemanticId: {
      type: 'ExternalReference',
      keys: [{ type: 'GlobalReference', value: 'urn:demo:flow' }],
    },
  };
  expect(sameTarget(target, annotated)).toBe(true);
  expect(annotated.referredSemanticId.keys[0].value).toBe('urn:demo:flow');
  for (const other of [
    { ...target, type: 'ExternalReference' },
    { ...target, keys: [submodel] },
    { ...target, keys: [property, submodel] },
    { ...target, keys: [submodel, { ...property, type: 'File' }] },
    { ...target, keys: [submodel, { ...property, value: 'Speed' }] },
  ]) {
    expect(sameTarget(target, other)).toBe(false);
  }
  const empty = { ...target, keys: [] };
  expect(sameTarget(empty, empty)).toBe(false);
  expect(sameTarget()).toBe(false);
});

describe('IDTA 02017 asset interfaces', () => {
  it.each(['1.0.1', '1.1.2', '1.2.2'])('keeps interface schemes local for %s', (version) => {
    const g = guide('02017@' + version);
    const sm = instanceOf(g);
    const inspect = () => guideTree(g.plan.root, sm, 0);
    expect(children(sm)).toHaveLength(0);
    expect(inspect().top.choiceIssue).toBe('missing');
    const scheme = inspect().all.find((s) => s.field.element.idShort === 'nosec_sc');
    if (!scheme) throw new Error('Missing sample scheme');
    const definition = ensureSlot(sm, scheme);
    definition.idShort = 'Public';
    const row = inspect().all.find((s) => s.item && s.field.schemeReference);
    if (!row?.item) throw new Error('No security reference');
    const options = schemeOptions(row);
    expect([...options.keys()]).toEqual(['Public']);
    row.item.value = options.get('Public');
    expect(selectedScheme(row, options)).toBe('Public');
    expect(inspect().top.choiceIssue).toBeUndefined();
    const copied = structuredClone(children(sm)[0]);
    copied.idShort = 'DataService';
    sm.submodelElements?.push(copied);
    const other = inspect().all.find(
      (s) =>
        s.field.schemeReference && s.item && s.path.startsWith('submodels[0].submodelElements[1]')
    );
    expect(other?.choiceIssue).toBe('mismatch');
    const protocol = inspect().top.slots.find(
      (s) => s.field.element.idShort === 'InterfaceTemplateForMQTT'
    );
    if (!protocol?.field.element.supplementalSemanticIds) throw new Error('Missing binding');
    copied.supplementalSemanticIds?.push(protocol.field.element.supplementalSemanticIds[0]);
    expect(inspect().missing.find((s) => s.item === copied)?.protocolIssue).toBe(true);
    // Unknown protocols and vendor metadata are preserved, not reinterpreted
    // as one of the guided bindings just because the Interface IRI matches.
    copied.supplementalSemanticIds = [
      {
        type: 'ExternalReference',
        keys: [{ type: 'GlobalReference', value: 'urn:vendor:interface' }],
      },
    ];
    const custom = inspect();
    expect(custom.extra.map(({ item }) => item)).toContain(copied);
    expect(custom.top.choiceIssue).toBeUndefined();
    row.item.value = 'invalid';
    expect(selectedScheme(row, options)).toBe('');
  });

  it.each(['1.0.1', '1.1.2', '1.2.2'])(
    'keeps definition names independent of scheme types in %s',
    (version) => {
      const g = guide('02017@' + version);
      for (const name of ['basic_sc', 'basic_sc_01']) {
        const sm = instanceOf(g);
        const inspect = () => guideTree(g.plan.root, sm, 0);
        const builtin = inspect().all.find((s) => s.field.element.idShort === 'nosec_sc')!;
        const definition = ensureSlot(sm, builtin);
        definition.idShort = name;
        const mechanism = lookup(definition, 'scheme')!;
        mechanism.value = 'nosec';
        const tree = inspect();
        const entry = tree.all.find((s) => s.item === definition)!;
        expect(entry.field.element.idShort).toBe('nosec_sc');
        expect(tree.missing.some((s) => s.item === mechanism)).toBe(false);
        const ref = tree.all.find((s) => s.item && s.field.schemeReference)!;
        ref.item!.value = schemeOptions(ref).get(name);
        expect(selectedScheme(ref, schemeOptions(ref))).toBe(name);
        const basic = tree.all.find((s) => s.field.element.idShort === 'basic_sc')!;
        const other = ensureSlot(sm, basic);
        expect(other.idShort).not.toBe(name);
        expect(definition.idShort).toBe(name);
        mechanism.value = 'basic';
        expect(inspect().missing.some((s) => s.item === mechanism)).toBe(true);
      }
    }
  );

  it.each(['1.0.1', '1.1.2', '1.2.2'])(
    'resolves a renamed interface by protocol URI in %s',
    (version) => {
      const g = guide('02017@' + version);
      for (const name of ['InterfaceTemplateForMQTT', 'InterfaceTemplateForMQTT_01']) {
        const sm = instanceOf(g);
        const inspect = () => guideTree(g.plan.root, sm, 0);
        const builtin = inspect().all.find((s) => s.field.element.idShort === 'nosec_sc')!;
        ensureSlot(sm, builtin);
        const http = children(sm)[0];
        http.idShort = name;
        const tree = inspect();
        const match = tree.top.slots.find((s) => s.item === http)!;
        expect(match.field.element.idShort).toBe('InterfaceTemplateForHTTP');
        expect(match.protocolIssue).toBeUndefined();
        const ref = tree.all.find((s) => s.item && s.field.schemeReference)!;
        const target = schemeOptions(ref).get('nosec_sc')!;
        expect(target.keys[1].value).toBe(name);
        ref.item!.value = target;
        const mqtt = tree.top.slots.find(
          (s) => s.field.element.idShort === 'InterfaceTemplateForMQTT'
        )!;
        const other = ensureSlot(sm, mqtt);
        expect(other.idShort).not.toBe(name);
        expect(http.idShort).toBe(name);
        expect(inspect().top.slots.find((s) => s.item === other)?.field.element.idShort).toBe(
          'InterfaceTemplateForMQTT'
        );
        const extra = {
          referredSemanticId: {
            type: 'ExternalReference',
            keys: [{ type: 'GlobalReference', value: 'urn:example:expected-type' }],
          },
        };
        Object.assign(http.semanticId!, extra);
        Object.assign(http.supplementalSemanticIds![0], extra);
        expect(inspect().top.slots.find((s) => s.item === http)?.field.element.idShort).toBe(
          'InterfaceTemplateForHTTP'
        );
        http.supplementalSemanticIds!.push({ ...other.supplementalSemanticIds![0], ...extra });
        expect(inspect().missing.find((s) => s.item === http)?.protocolIssue).toBe(true);
        http.supplementalSemanticIds!.pop();
        const protocol = http.supplementalSemanticIds!.shift()!;
        Object.assign(http.supplementalSemanticIds![0], extra);
        expect(inspect().top.choiceIssue).toBe('unknown');
        http.supplementalSemanticIds!.push(protocol);
        expect(inspect().top.choiceIssue).toBeUndefined();
        delete http.semanticId;
        expect(inspect().top.choiceIssue).toBe('unknown');
      }
    }
  );

  it.each(['1.0.1', '1.1.2', '1.2.2'])('checks application-specific schemes in %s', (version) => {
    const g = guide('02017@' + version);
    const sm = instanceOf(g);
    const inspect = () => guideTree(g.plan.root, sm, 0);
    const builtin = inspect().all.find((s) => s.field.element.idShort === 'nosec_sc')!;
    const custom = ensureSlot(sm, builtin);
    const customName =
      version === '1.0.1' ? 'basic_sc' : version === '1.1.2' ? 'basic_sc_01' : 'WorkshopAccess';
    custom.idShort = customName;
    custom.semanticId!.keys[0].value = 'urn:example:workshop:scheme';
    const mechanism = lookup(custom, 'scheme')!;
    mechanism.value = 'workshop';
    const reference = () => inspect().all.find((s) => s.item && s.field.schemeReference)!;
    const definitions = () => inspect().all.find((s) => s.item && s.field.schemes)!;
    expect(definitions().choiceIssue).toBeUndefined();
    const ref = reference();
    ref.item!.value = schemeOptions(ref).get(customName);
    expect(selectedScheme(reference(), schemeOptions(reference()))).toBe(customName);
    const standard = ensureSlot(
      sm,
      inspect().all.find((s) => s.field.element.idShort === 'nosec_sc')!
    );
    lookup(standard, 'scheme')!.value = 'nosec';
    for (const invalid of [undefined, ' \ufeff', 'nosec']) {
      mechanism.value = invalid;
      expect(definitions().choiceIssue).toBe('unknown');
      expect(schemeOptions(reference()).has(customName)).toBe(false);
      expect(reference().choiceIssue).toBe('mismatch');
    }
    mechanism.value = 'workshop';
    expect(definitions().choiceIssue).toBeUndefined();
    delete mechanism.semanticId;
    expect(definitions().choiceIssue).toBe('unknown');
  });

  it('distinguishes the OPC UA and BACnet templates from MQTT in 02017 1.1.2', () => {
    const g = guide('02017@1.1.2');
    const bindings = new Map(
      g.plan.root.children?.map(({ element: e }) => [
        e.idShort,
        e.supplementalSemanticIds?.[0].keys[0].value,
      ])
    );
    expect(bindings.get('InterfaceTemplateForOPCUA')).toBe(
      'http://opcfoundation.org/UA/WoT-Binding/'
    );
    expect(bindings.get('InterfaceTemplateForBacnet')).toBe('http://www.w3.org/2022/bacnet');
    expect(bindings.get('InterfaceTemplateForMQTT')).toBe('http://www.w3.org/2011/mqtt');
  });

  it('checks CAN identifiers, pairs and the inclusive bounds', () => {
    const g = guide('02017@1.2.2');
    const sm = instanceOf(g);
    const check = () => guideTree(g.plan.root, sm, 0);
    const form = check().all.find((s) => s.field.canForm);
    if (!form) throw new Error('Missing CAN form');
    const href = form.slots.find((s) => s.field.canIdentifier);
    if (!href) throw new Error('Missing CAN identifier');
    const item = ensureSlot(sm, href);
    for (const value of ['0x0', 'can://0x1FFFFFFF', '0x00000000'])
      expect(outsideBounds(href.field, { ...item, value })).toBe(false);
    for (const value of ['0x20000000', '0xg', '0x100000000', '-1', '1.0'])
      expect(outsideBounds(href.field, { ...item, value })).toBe(true);
    function add(name: string) {
      const slot = check().all.find(
        (s) => s.parent?.field.canForm && s.field.element.idShort === name
      );
      if (!slot) throw new Error(name);
      return ensureSlot(sm, slot);
    }
    const issue = () => check().all.find((s) => s.field.canForm)?.choiceIssue;
    add('canv_offset').value = '0';
    expect(issue()).toBe('mismatch');
    const length = add('canv_length');
    expect(issue()).toBe('mismatch');
    length.value = '1.5';
    expect(check().missing.some((s) => s.item === length)).toBe(true);
    length.value = '64';
    expect(issue()).toBeUndefined();
    length.value = '65';
    expect(check().missing.some((s) => s.item === length)).toBe(true);
    add('canv_payloadMapping');
    expect(issue()).toBe('mismatch');
  });
});

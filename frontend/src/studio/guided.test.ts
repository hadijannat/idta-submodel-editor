import { describe, expect, it } from 'vitest';
import {
  addVariable,
  fieldTarget,
  materialValues,
  quantityUnit,
  quantityUnits,
  setQuantityUnit,
  variableIssue,
} from './guided';
import { titles } from './language';
import { quickSearch } from './libraryIndex';
import { children, lookup, setText, textOf } from './model';
import type { Catalogue, Element, Submodel } from './types';

const property = (idShort: string, valueType = 'xs:string', value?: string): Element => ({
  modelType: 'Property',
  idShort,
  valueType,
  value,
});
const spec: Element = {
  idShort: 'ProducedQuantity',
  modelType: 'SubmodelElementCollection',
  value: [
    property('key', 'xs:string', 'PQ'),
    property('currentValue', 'xs:decimal', '500'),
    {
      idShort: 'comment',
      modelType: 'MultiLanguageProperty',
      value: [{ language: 'en', text: 'Example only' }],
    },
  ],
};
const duration: Element = {
  ...spec,
  idShort: 'ActualProductionTime',
  value: [
    property('key', 'xs:string', 'APT'),
    property('currentValue', 'xs:duration'),
    children(spec)[2],
  ],
};
function empty(): Submodel {
  return { id: 'urn:test', modelType: 'Submodel' };
}

describe('Process values and material records', () => {
  it('creates only the chosen group with its real key and no sample values', () => {
    const sm = empty();
    addVariable(sm, spec);
    const group = children(sm)[0];
    expect(children(group).map((e) => textOf(e))).toEqual(['PQ', '', '']);
    expect(() => addVariable(sm, spec)).toThrow('already included');
    expect(children(sm)).toHaveLength(1);
    expect(textOf(children(spec)[1])).toBe('500');
    expect(variableIssue(group, spec, 'comment')).toBe('missing');
    setText(lookup(group, 'comment')!, 'Schicht 1', 'de');
    expect(variableIssue(group, spec, 'comment')).toBeUndefined();
    setText(lookup(group, 'key')!, 'GQ');
    expect(variableIssue(group, spec, 'key')).toBe('key');
  });
  it('routes both verifier and template paths to the correct repeated field', () => {
    const sm = empty();
    addVariable(sm, duration);
    addVariable(sm, spec);
    for (const path of [
      'submodels[1].ProducedQuantity.comment',
      'submodels[1].submodel_elements[1].value[2].value[0].text',
      'submodels[1].submodelElements[1].value[2]',
      'environment.submodels[1].submodelElements[1].value[2].value[0].text',
    ]) {
      expect(fieldTarget(sm, 1, path)).toBe('element-1-1-2');
    }
    expect(fieldTarget(sm, 1, 'submodels[1].ActualProductionTime.comment')).toBe('element-1-0-2');
    expect(fieldTarget(sm, 1, 'submodels[1].missing.comment')).toBe('');
  });
  it.each([
    [spec, '0', undefined],
    [spec, '-.5', undefined],
    [spec, '1.', undefined],
    [spec, '-004.', undefined],
    [spec, '.', 'decimal'],
    [spec, '+.', 'decimal'],
    [spec, '12,00', 'decimal'],
    [spec, '1e4', 'decimal'],
    [duration, 'PT0S', undefined],
    [duration, 'P0D', undefined],
    [duration, 'PT0.123456789012S', undefined],
    [duration, 'PT0.1234567890123S', 'duration'],
    [duration, 'PT0.S', 'duration'],
    [duration, 'P1DT2H30M0.25S', undefined],
    [duration, 'T3H', 'duration'],
    [duration, 'PT', 'duration'],
    [duration, 'P1DT', 'duration'],
    [duration, '', 'missing'],
  ] as const)('checks a typed value of %s %s', (variable, value, expected) => {
    const actual = structuredClone(variable);
    setText(lookup(actual, 'currentValue')!, value);
    expect(variableIssue(actual, variable, 'currentValue')).toBe(expected);
  });
  it('preserves imported references and never converts a quantity', () => {
    const field = structuredClone(children(spec)[1]);
    expect(quantityUnit(field)).toBe('');
    for (const [unit] of quantityUnits) {
      setQuantityUnit(field, unit);
      expect(quantityUnit(field)).toBe(unit);
      expect(field.supplementalSemanticIds?.[0].keys[0].value).toBe(
        'http://qudt.org/vocab/unit/' + unit
      );
      expect(field.value).toBe('500');
    }
    setQuantityUnit(field, '');
    expect(field).not.toHaveProperty('supplementalSemanticIds');
    expect(() => setQuantityUnit(field, 'other')).toThrow();
    expect(() => setQuantityUnit(children(duration)[1], 'L')).toThrow();
    field.supplementalSemanticIds = [
      {
        type: 'ExternalReference',
        keys: [{ type: 'GlobalReference', value: 'urn:customer:unit' }],
      },
    ];
    const original = structuredClone(field);
    expect(quantityUnit(field)).toBeNull();
    expect(() => setQuantityUnit(field, 'KiloGM')).toThrow();
    expect(field).toEqual(original);
    field.supplementalSemanticIds!.unshift({
      type: 'ExternalReference',
      keys: [{ type: 'GlobalReference', value: 'http://qudt.org/vocab/unit/L' }],
    });
    expect(quantityUnit(field)).toBeNull();
  });
  it('counts only values in the material master and indexes multilingual terms and variable keys', () => {
    const group: Element = {
      idShort: 'MaterialSystemProperties',
      modelType: 'SubmodelElementCollection',
      value: [
        property('MaterialNumber'),
        { idShort: 'ProductName', modelType: 'MultiLanguageProperty' },
      ],
    };
    const material = { ...empty(), submodelElements: [group] };
    const sm = {
      ...empty(),
      submodelElements: [
        property('MaterialNumber', 'xs:string', 'outside'),
        structuredClone(group),
      ],
    };
    expect(materialValues(sm, material)).toBe(0);
    setText(children(children(sm)[1])[0], '000010');
    setText(children(children(sm)[1])[1], 'Pumpe', 'de');
    expect(materialValues(sm, material)).toBe(2);
    const guides = {
      '02034': { number: '02034', version: '1.0.1', environment: { submodels: [material] } },
      '02066': {
        number: '02066',
        version: '1.0.1',
        environment: { submodels: [{ ...empty(), submodelElements: [duration, spec] }] },
      },
    } as Catalogue;
    const names = titles(guides['02034']);
    expect(quickSearch(guides, '02034', 'MaterialNumber')).toBe(true);
    expect(names).toHaveLength(2);
    expect(quickSearch(guides, '02034', 'Produktname')).toBe(true);
    expect(quickSearch(guides, '02066', 'APT')).toBe(true);
    expect(quickSearch(guides, '02066', 'ProducedQuantity')).toBe(true);
  });
});

import { describe, expect, it } from 'vitest';
import type { SubmodelUISchema, UIElementSchema } from '../../types/ui-schema';
import type { SubmodelFormData } from '../../types/aas-elements';
import { computeCompletion, hasValue } from '../completion';

const baseElement = (overrides: Partial<UIElementSchema>): UIElementSchema => ({
  idShort: 'base',
  modelType: 'Property',
  semanticId: null,
  semanticLabel: null,
  description: null,
  qualifiers: [],
  cardinality: '[1]',
  category: null,
  valueType: 'xs:string',
  ...overrides,
});

const baseSchema = (elements: UIElementSchema[]): SubmodelUISchema => ({
  templateName: null,
  templatePath: null,
  submodelId: 'urn:example',
  idShort: 'Example',
  semanticId: null,
  description: null,
  administration: null,
  elements,
  supplementaryFiles: [],
});

describe('completion helpers', () => {
  it('detects when values are present', () => {
    expect(hasValue('')).toBe(false);
    expect(hasValue('value')).toBe(true);
    expect(hasValue(0)).toBe(true);
    expect(hasValue(false)).toBe(true);
    expect(hasValue([])).toBe(false);
    expect(hasValue(['x'])).toBe(true);
  });

  it('counts a declared capability without inventing a scalar value', () => {
    const schema = baseSchema([baseElement({ modelType: 'Capability' })]);
    expect(computeCompletion(schema, { elements: {} })).toEqual({ required: 1, completed: 0 });
    expect(computeCompletion(schema, { elements: { base: {} } })).toEqual({
      required: 1, completed: 1,
    });
  });

  it('checks required event attributes and keeps an incompatible interval incomplete', () => {
    const event = baseElement({
      modelType: 'BasicEventElement', observed: 'Meter', direction: 'output', state: 'on',
      maxInterval: 'PT1M',
    });
    const check = (patch: Record<string, string>, shape = event) =>
      computeCompletion(baseSchema([shape]), { elements: { base: { event: patch } } });
    expect(check({})).toEqual({ required: 1, completed: 1 });
    expect(check({ direction: 'input' }).completed).toBe(0);
    expect(check({ direction: 'input', maxInterval: '' }).completed).toBe(1);
    expect(check({}, { ...event, observed: null }).completed).toBe(0);
    expect(check({}, { ...event, cardinality: '[0..1]' })).toEqual({ required: 0, completed: 0 });
  });

  it('counts required completion for simple properties', () => {
    const schema = baseSchema([
      baseElement({ idShort: 'required', cardinality: '[1]' }),
      baseElement({ idShort: 'optional', cardinality: '[0..1]' }),
    ]);
    const values: SubmodelFormData = {
      elements: {
        required: { value: 'ok' },
        optional: { value: '' },
      },
    };

    expect(computeCompletion(schema, values)).toEqual({ required: 1, completed: 1 });
  });

  it('counts nested collection requirements', () => {
    const schema = baseSchema([
      baseElement({
        idShort: 'group',
        modelType: 'SubmodelElementCollection',
        elements: [baseElement({ idShort: 'child', cardinality: '[1]' })],
      }),
    ]);
    const values: SubmodelFormData = {
      elements: {
        group: {
          elements: {
            child: { value: 'filled' },
          },
        },
      },
    };

    expect(computeCompletion(schema, values)).toEqual({ required: 1, completed: 1 });
  });

  it('marks required lists incomplete when empty', () => {
    const schema = baseSchema([
      baseElement({
        idShort: 'items',
        modelType: 'SubmodelElementList',
        cardinality: '[1..*]',
        itemTemplate: baseElement({ idShort: 'item', cardinality: '[1]' }),
      }),
    ]);
    const values: SubmodelFormData = {
      elements: {
        items: {
          items: [],
        },
      },
    };

    expect(computeCompletion(schema, values)).toEqual({ required: 1, completed: 0 });
  });
});

import { describe, expect, it } from 'vitest';
import type { UIElementSchema } from '../../types/ui-schema';
import { extractPreviewEntries, flattenTargets } from './mapperUtils';

function field(
  idShort: string,
  modelType: UIElementSchema['modelType'] = 'Property',
  extra: Partial<UIElementSchema> = {}
): UIElementSchema {
  return {
    idShort,
    modelType,
    semanticId: null,
    semanticLabel: null,
    description: null,
    qualifiers: [],
    cardinality: '[1]',
    category: null,
    ...extra,
  };
}

describe('Smart Mapper list fields', () => {
  it('uses the same paths as submitted rows with no template name wrapper', () => {
    const list = field('Markings', 'SubmodelElementList', {
      itemTemplate: field('Marking__00__', 'SubmodelElementCollection', {
        elements: [
          field('Regulation'),
          field('FileInfo', 'SubmodelElementCollection', {
            elements: [field('Document', 'File')],
          }),
        ],
      }),
    });
    const output = flattenTargets([list]);
    expect(output.map((item) => item.idShortPath)).toEqual([
      'Markings[].Regulation',
      'Markings[].FileInfo.Document',
    ]);
  });

  it('keeps the name of a scalar list item as the label', () => {
    const list = field('Codes', 'SubmodelElementList', { items: [field('Code__00__')] });
    expect(flattenTargets([list])).toMatchObject([
      { idShortPath: 'Codes[].value', label: 'Code__00__', required: true },
    ]);
  });

  it('previews numbered items, including false and zero', () => {
    const entries = extractPreviewEntries({
      elements: {
        Machines: {
          items: [
            { elements: { Title: { value: { de: 'Pumpe', en: 'Pump' } } } },
            { elements: { Enabled: { value: false }, Parts: { items: [{ value: 0 }] } } },
          ],
        },
      },
    });
    expect(entries).toEqual([
      { path: 'Machines[0].Title', value: 'de: Pumpe, en: Pump', type: 'MLP' },
      { path: 'Machines[1].Enabled', value: 'false', type: 'Property' },
      { path: 'Machines[1].Parts[0]', value: '0', type: 'Property' },
    ]);
  });

  it('previews both range endpoints when they are the only mapped values', () => {
    const interval = { min: 0, max: '0.123456789012345678901' };
    expect(extractPreviewEntries({ elements: { Interval: interval } })).toEqual([
      { path: 'Interval.min', value: '0', type: 'Range' },
      { path: 'Interval.max', value: '0.123456789012345678901', type: 'Range' },
    ]);
  });

  it('keeps one-sided ranges and the positions of nested items next to properties', () => {
    const entries = extractPreviewEntries({
      elements: {
        Label: { value: 'A' },
        Samples: {
          items: [
            { elements: { Limits: { min: null, max: '' } } },
            { elements: { Limits: { min: -4.25 } } },
            { elements: { Limits: { max: 0 } } },
          ],
        },
      },
    });
    expect(entries).toEqual([
      { path: 'Label', value: 'A', type: 'Property' },
      { path: 'Samples[1].Limits.min', value: '-4.25', type: 'Range' },
      { path: 'Samples[2].Limits.max', value: '0', type: 'Range' },
    ]);
  });

  it('treats a child named min or max as a field when it contains an element', () => {
    const values = { min: { value: 1 }, max: { value: 2 } };
    expect(extractPreviewEntries({ elements: { Stats: values } })).toEqual([
      { path: 'Stats.min', value: '1', type: 'Property' },
      { path: 'Stats.max', value: '2', type: 'Property' },
    ]);
  });

  it('hides the internal elements wrapper in a collection', () => {
    expect(
      extractPreviewEntries({ elements: { Address: { elements: { City: { value: 'Bonn' } } } } })
    ).toEqual([{ path: 'Address.City', value: 'Bonn', type: 'Property' }]);
  });

  it('retains the original row numbers when an optional value is blank', () => {
    expect(
      extractPreviewEntries({ elements: { Codes: { items: [{ value: null }, { value: 'Y' }] } } })
    ).toEqual([{ path: 'Codes[1]', value: 'Y', type: 'Property' }]);
  });

  it('renders no items for an empty list or a missing preview', () => {
    expect(extractPreviewEntries(null)).toEqual([]);
    expect(extractPreviewEntries({ elements: { Codes: { items: [] } } })).toEqual([]);
    expect(flattenTargets([field('Codes', 'SubmodelElementList', { items: [] })])).toEqual([]);
  });
});

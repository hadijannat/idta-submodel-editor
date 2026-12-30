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

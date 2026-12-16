import { describe, expect, it } from 'vitest';
import { destination, fieldLocation, reviewTarget } from './issueTarget';
import { subRef } from './model';
import type { Catalogue, Draft, Element, Issue, Submodel } from './types';

const plate = 'https://admin-shell.io/idta/cds/nameplate/4';
const guide = '02029-1@1.0.2';
const catalogue = {
  '02006': { number: '02006', semanticId: plate },
  '02034': { number: '02034', semanticId: 'urn:materials' },
  '02066': { number: '02066', semanticId: 'urn:kpi' },
  [guide]: { key: guide, number: '02029-1', semanticId: 'urn:published' },
} as unknown as Catalogue;
const model = (id: string, submodelElements: Element[] = []): Submodel => ({
  id,
  modelType: 'Submodel',
  semanticId: subRef(id),
  submodelElements,
});
const marking = (): Element => ({
  modelType: 'SubmodelElementCollection',
  value: [{ modelType: 'File', idShort: 'MarkingFile' }],
});
const draft = {
  environment: {
    submodels: [
      model('urn:published'),
      model(plate, [
        { modelType: 'SubmodelElementList', idShort: 'Markings', value: [marking(), marking()] },
        { modelType: 'Property', idShort: 'CountryOfOrigin' },
      ]),
      model('urn:kpi', [
        {
          modelType: 'SubmodelElementCollection',
          idShort: 'Rate',
          value: [{ modelType: 'Property', idShort: 'currentValue' }],
        },
      ]),
    ],
  },
} as Draft;
const fix = (path: string, group: Issue['group'] = 'template') =>
  reviewTarget(draft, catalogue, { path, group, severity: 'error', message: 'Check the value.' });
const jump = (key: string) => fieldLocation(draft, catalogue, key);

describe('Issue navigation', () => {
  it.each([
    ['TypeNameOfProduct.de', 'product'],
    ['CityName', 'maker'],
    ['CountryOfOrigin', 'product'],
    ['CompanyLogo', 'files'],
  ])('opens %s at the same nameplate field from both views', (key, screen) => {
    expect(jump(key)).toEqual({ index: 1, screen, key });
    expect(fix(key, 'buyer')).toEqual(jump(key));
  });

  it('resolves an indexed property and never sends the second marking to the first file picker', () => {
    const row = 'submodels[1].submodelElements[0].value';
    expect(fix('submodels[1].submodelElements[1]')).toEqual(jump('CountryOfOrigin'));
    expect(fix(row + '[0].value[0]', 'files')).toEqual(jump('MarkingFile'));
    expect(fix(row + '[1].value[0]', 'files')).toEqual({
      index: 1,
      screen: 'fields',
      key: 'element-1-0-1-0',
    });
  });

  it('opens the same control for a named marking path from quick checks and package review', () => {
    const target = { index: 1, screen: 'fields', key: 'element-1-0-1-0' };
    expect(fix('Markings[1].MarkingFile', 'files')).toEqual(target);
    expect(fix('submodels[1].Markings[1].MarkingFile')).toEqual(target);
    expect(jump('Markings[1].MarkingFile')).toEqual(target);
    expect(jump('Markings[1]')).toEqual({ ...target, key: 'element-1-0-1' });
    expect(fix('submodels[1].Markings[0].MarkingFile')).toEqual(jump('MarkingFile'));
    expect(fix('submodels[1].Markings[1].MissingFile')).toEqual({
      ...target,
      key: 'element-1-0-1',
    });
    expect(fix('submodels[1].Markings[8].MarkingFile')).toEqual({ ...target, key: 'element-1-0' });
  });

  it('keeps published paths intact, even if a field shares a name with the nameplate', () => {
    const key = 'submodels[0].SerialNumber';
    expect(destination(key)).toBe('fields');
    expect(fix(key)).toEqual({ index: 0, screen: 'fields', key });
    expect(jump(key)).toEqual(fix(key));
    expect(destination('submodels[0].id')).toBe('identity');
    expect(fix('submodels[0].id', 'identity')).toEqual(jump('submodels[0].id'));
  });

  it('resolves the same KPI field from names, model indices and validator paths', () => {
    const expected = { index: 2, screen: 'fields', key: 'element-2-0-0' };
    expect(jump('submodels[2].Rate.currentValue')).toEqual(expected);
    expect(fix('submodels[2].submodelElements[0].value[0]')).toEqual(expected);
    expect(fix('environment.submodels[2].submodel_elements[0].value[0]')).toEqual(expected);
  });

  it('opens the appropriate dialog for missing requirements and non-editable paths', () => {
    expect(fix('02034', 'buyer')).toEqual({ dialog: 'add', code: '02034' });
    expect(fix('definitions', 'buyer')).toEqual({ dialog: 'definitions' });
    expect(fix('', 'buyer')).toEqual({ dialog: 'buyer' });
    expect(fix('SerialNumber', 'reader')).toEqual({ dialog: 'inspect' });
    for (const path of ['submodels[99]', 'submodels[1].administration.templateId', '$.x', '/x'])
      expect(fix(path)).toEqual({ dialog: 'inspect' });
  });
});

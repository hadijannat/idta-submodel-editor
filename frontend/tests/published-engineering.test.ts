// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { ensureSlot, guideTree } from '../src/studio/guideTree';
import { addField, children, instanceOf, lookup } from '../src/studio/model';
import { attributeList, linkPlant, plantLinks } from '../src/studio/plant';
import { guide } from './publishedFixtures';

describe('calendar and AutomationML data', () => {
  it('preserves an unknown AutomationML media type as absent and flags a conflicting type', () => {
    const g = guide('02075@1.0.2');
    const sm = instanceOf(g);
    const file = lookup(sm, 'AutomationMLData')!;
    file.value = 'https://example.org/station.aml';
    const invalid = () => guideTree(g.plan.root, sm, 0).missing.some((s) => s.item === file);
    expect(file.contentType).toBeUndefined();
    expect(invalid()).toBe(false);
    file.contentType = 'image/png';
    expect(invalid()).toBe(true);
    file.contentType = 'application/xml; charset=utf-8';
    expect(invalid()).toBe(false);
  });

  it('starts three blank calendar variables and accepts a custom fourth', () => {
    const g = guide('02067@1.0.2');
    const sm = instanceOf(g);
    const check = () => guideTree(g.plan.root, sm, 0);
    const names = check().all.filter((s) => s.field.element.idShort === 'variableName');
    const group = () => check().top.slots.find((s) => s.field.requiredNames);
    expect(names.map((s) => s.item?.value)).toEqual([undefined, undefined, undefined]);
    expect(group()?.missingNames).toEqual(['X_BREAK', 'X_PRODUCTION_DAY', 'X_MAINTENANCE']);
    ['X_MAINTENANCE', 'X_BREAK', 'X_PRODUCTION_DAY'].forEach((value, i) => {
      ensureSlot(sm, names[i]).value = value;
    });
    expect(group()?.choiceIssue).toBeUndefined();
    const list = group();
    if (!list?.item) throw new Error('Missing variable list');
    const next = addField(list.item, list.slots[0].field);
    const label = lookup(next, 'variableName');
    if (!label) throw new Error('Missing variable name');
    label.value = 'X_BREAK';
    expect(group()?.choiceIssue).toBe('duplicate');
    label.value = 'X_EVENING';
    expect(group()?.choiceIssue).toBeUndefined();
  });

  it('links only empty AutomationML relationships using current list indices', () => {
    const g = guide('02075@1.0.2');
    const sm = instanceOf(g);
    const group = lookup(sm, attributeList);
    if (!group) throw new Error('Missing attribute list');
    const rows = children(group);
    expect(rows).toHaveLength(21);
    rows.reverse();
    const host = '1a4c73db-b404-40d1-a142-897769c22d0d';
    const owner = {
      id: '2f4c73db-b404-40d1-a142-897769c22d0d',
      label: 'Connector',
      attributes: ['onOff', 'ArticleNumber', 'NominalVoltage'],
    };
    const changes = plantLinks(sm, host, owner, '2');
    expect(changes?.matches.map((m) => m.name)).toEqual([
      'NominalVoltage',
      'ArticleNumber',
      'onOff',
    ]);
    const item = changes?.matches[0].rel;
    if (!item) throw new Error('Expected three matches');
    const preserved = {
      type: 'ExternalReference',
      keys: [{ type: 'GlobalReference', value: 'urn:test:owner' }],
    };
    item.first = preserved;
    linkPlant(sm, host, owner, '2');
    expect(item.first).toEqual(preserved);
    expect(item.second).toBeUndefined();
    const article = lookup(rows[19], 'RelationBetweenPropertyAndAttribute');
    expect(article?.first?.keys[2].value).toBe('AML/' + owner.id + '.ArticleNumber');
    expect(article?.second?.keys.slice(-2)).toEqual([
      { type: 'SubmodelElementCollection', value: '19' },
      { type: 'Property', value: 'ArticleNumber' },
    ]);
    expect(plantLinks(sm, host, owner, '2')?.matches).toHaveLength(0);
    expect(plantLinks(sm, owner.id, owner, '2')).toBeUndefined();
    expect(plantLinks(sm, host, owner, '1')).toBeUndefined();
    const tree = guideTree(g.plan.root, sm, 0);
    expect(tree.extra).toEqual([]);
    expect(tree.all.find((s) => s.field.memberKey === 'onOff')?.item).toBe(rows[20]);
    rows[20].value = [...children(rows[20]), children(rows[0])[0]];
    expect(guideTree(g.plan.root, sm, 0).extra.some((s) => s.item === rows[20])).toBe(true);
  });
});

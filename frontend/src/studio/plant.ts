import { children, lookup, textOf } from './model';
import type { Element, Reference, Submodel } from './types';

type ProjectElement = { id: string; label: string; attributes: string[] };
export type Project = { version: string; elements: ProjectElement[] };
export const attributeList = 'AutomationMLAttributeAndInterfaceList';

export function validProjectMedia(media?: string) {
  // AAS 3.1 permits omission. Preserve legacy project declarations unchanged.
  return (
    !media ||
    ['model/vnd.automationml+xml', 'application/xml', 'text/xml', 'text/plain'].includes(
      media.split(';', 1)[0].trim().toLowerCase()
    )
  );
}

function projectRef(id: string, name: string): Reference {
  return {
    type: 'ModelReference',
    keys: [
      { type: 'Submodel', value: id },
      { type: 'File', value: 'AutomationMLData' },
      { type: 'FragmentReference', value: 'AML/' + name },
    ],
  };
}

// The receiver can use a different fragment for each property. Only suggest
// direct, exact-case names on the owner chosen by the supplier.
export function plantLinks(sm: Submodel, element: string, owner: ProjectElement, version: string) {
  const marker = lookup(sm, 'AutomationMLElementReference');
  const current = lookup(sm, 'AutomationMLVersion');
  const list = lookup(sm, attributeList);
  if (
    !element ||
    marker?.modelType !== 'ReferenceElement' ||
    current?.modelType !== 'Property' ||
    list?.modelType !== 'SubmodelElementList' ||
    (textOf(current) && textOf(current) !== version)
  )
    return;
  const ref = projectRef(sm.id, element);
  if (marker.value) {
    const saved = marker.value;
    if (
      typeof saved !== 'object' ||
      Array.isArray(saved) ||
      saved.type !== ref.type ||
      saved.keys.length !== ref.keys.length ||
      saved.keys.some((k, i) => k.type !== ref.keys[i].type || k.value !== ref.keys[i].value)
    )
      return;
  }
  const matches: { rel: Element; index: number; name: string }[] = [];
  children(list).forEach((group, index) => {
    if (group.modelType !== 'SubmodelElementCollection') return;
    const rel = lookup(group, 'RelationBetweenPropertyAndAttribute');
    if (rel?.modelType !== 'RelationshipElement' || rel.first || rel.second) return;
    const candidates = children(group).filter(
      (child) =>
        child.modelType === 'Property' && child.idShort && owner.attributes.includes(child.idShort)
    );
    const name = candidates[0]?.idShort;
    if (name && candidates.length === 1) matches.push({ rel, index, name });
  });
  return { marker, current, ref, matches };
}

export function linkPlant(sm: Submodel, element: string, owner: ProjectElement, version: string) {
  const change = plantLinks(sm, element, owner, version);
  if (!change || !change.matches.length)
    throw new Error('Review the AutomationML selection and existing links.');
  change.marker.value ??= change.ref;
  if (!textOf(change.current)) change.current.value = version;
  for (const { rel, index, name } of change.matches) {
    rel.first = projectRef(sm.id, owner.id + '.' + name);
    rel.second = {
      type: 'ModelReference',
      keys: [
        { type: 'Submodel', value: sm.id },
        { type: 'SubmodelElementList', value: attributeList },
        { type: 'SubmodelElementCollection', value: String(index) },
        { type: 'Property', value: name },
      ],
    };
  }
}

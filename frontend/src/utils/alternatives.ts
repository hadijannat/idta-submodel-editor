// SPDX-License-Identifier: MPL-2.0
import type { ElementFormData } from '../types/aas-elements';
import type { UIElementSchema } from '../types/ui-schema';

export const hasValue = (value: unknown): boolean => {
  if (value === null || value === undefined) return false;
  if (typeof value === 'string') return value.trim().length > 0;
  if (typeof value === 'number') return true;
  if (typeof value === 'boolean') return true;
  if (Array.isArray(value)) return value.length > 0;
  if (typeof value === 'object') {
    return Object.values(value).some(hasValue);
  }
  return true;
};

/** Scope SMT/EitherOr to siblings. A single qualifier has no sibling to exclude. */
export function alternativeGroups(siblings: UIElementSchema[]) {
  const groups = new Map<string, UIElementSchema[]>();
  for (const item of siblings) {
    if (!item.eitherOr) continue;
    const members = groups.get(item.eitherOr) ?? [];
    members.push(item);
    groups.set(item.eitherOr, members);
  }
  for (const [key, members] of groups) {
    if (members.length < 2) groups.delete(key);
  }
  return groups;
}

/** Ignore default semantic references and empty controls, including nested ones. */
export function entered(schema: UIElementSchema, data?: ElementFormData): boolean {
  if (!data) return false;
  if (data.occurrences?.length) return true;
  switch (schema.modelType) {
    case 'SubmodelElementCollection':
      return !!schema.elements?.some(item => entered(item, data.elements?.[item.idShort]));
    case 'Entity':
      return hasValue(data.globalAssetId) ||
        !!schema.statements?.some(item => entered(item, data.statements?.[item.idShort]));
    case 'SubmodelElementList':
      return !!data.items?.length;
    case 'Range':
      return hasValue(data.min) || hasValue(data.max);
    case 'RelationshipElement':
    case 'AnnotatedRelationshipElement':
      return hasValue(data.first) || hasValue(data.second);
    case 'Capability':
    case 'BasicEventElement':
      return !!Object.keys(data.capability ?? {}).length || !!Object.keys(data.event ?? {}).length;
    default:
      return hasValue(data.value);
  }
}

export function selection(members: UIElementSchema[], data?: Record<string, ElementFormData>) {
  const active = members.filter(item => entered(item, data?.[item.idShort]));
  const valid = active.length === 1 && !data?.[active[0].idShort]?.occurrences?.length;
  return { active, valid };
}

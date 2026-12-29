import type { SubmodelUISchema, UIElementSchema } from '../types/ui-schema';
import type { ElementFormData, SubmodelFormData } from '../types/aas-elements';
import { listDefinition } from './listItems';
import { alternativeGroups, hasValue, selection } from './alternatives';
import { getListItemBounds, getMinItems, isRequired } from '../types/aas-elements';

export { hasValue } from './alternatives';

export type CompletionMetrics = {
  required: number;
  completed: number;
};

function countSiblings(
  siblings: UIElementSchema[], data?: Record<string, ElementFormData>
): CompletionMetrics {
  const groups = alternativeGroups(siblings);
  const counts = { required: 0, completed: 0 };
  const include = (item: UIElementSchema) => {
    const child = countElementCompletion(item, data?.[item.idShort]);
    counts.required += child.required;
    counts.completed += child.completed;
  };
  for (const item of siblings) {
    if (!item.eitherOr || !groups.has(item.eitherOr)) include(item);
  }
  for (const members of groups.values()) {
    // Resolve the group first. Only the chosen branch needs its children.
    const { active, valid } = selection(members, data);
    counts.required += 1;
    if (valid) {
      counts.completed += 1;
      include(active[0]);
    }
  }
  return counts;
}

export const countElementCompletion = (
  element: UIElementSchema,
  data?: ElementFormData
): CompletionMetrics => {
  const counts = countOne(element, data);
  if (element.repeatable) {
    const more = data?.occurrences ?? [];
    for (const occurrence of more) {
      const row = countOne(element, occurrence);
      counts.required += row.required;
      counts.completed += row.completed;
    }
    counts.required += Math.max(0, getMinItems(element.cardinality) - 1 - more.length);
  }
  return counts;
};

function countOne(element: UIElementSchema, data?: ElementFormData): CompletionMetrics {
  const required = isRequired(element.cardinality);

  switch (element.modelType) {
    case 'SubmodelElementCollection':
      return countSiblings(element.elements ?? [], data?.elements);

    case 'Entity':
      return countSiblings(element.statements ?? [], data?.statements);

    case 'SubmodelElementList': {
      const items = data?.items ?? [];
      if (items.length === 0) {
        return required ? { required: 1, completed: 0 } : { required: 0, completed: 0 };
      }

      if (element.itemTemplate) {
        const { min, max } = getListItemBounds(element, true);
        const invalid = items.length < min || (max !== undefined && items.length > max);
        return items.reduce<CompletionMetrics>(
          (acc, item, index) => {
            const definition = listDefinition(element, item, index);
            if (!definition) return { ...acc, required: acc.required + 1 };
            const counts = countElementCompletion(definition, item);
            acc.required += counts.required;
            acc.completed += counts.completed;
            return acc;
          },
          { required: invalid ? 1 : 0, completed: 0 }
        );
      }

      return required ? { required: 1, completed: 1 } : { required: 0, completed: 0 };
    }

    case 'Capability':
      // The declaration itself is the required element. It has no scalar value.
      if (!required) return { required: 0, completed: 0 };
      return { required: 1, completed: data ? 1 : 0 };

    case 'BasicEventElement': {
      if (!required) return { required: 0, completed: 0 };
      const direction = data?.event?.direction ?? element.direction;
      const state = data?.event?.state ?? element.state;
      const maximum = data?.event?.maxInterval ?? element.maxInterval;
      const complete =
        data &&
        hasValue(element.observed) &&
        (state === 'on' || state === 'off') &&
        (direction === 'output' || (direction === 'input' && !maximum));
      return { required: 1, completed: complete ? 1 : 0 };
    }

    case 'RelationshipElement':
    case 'AnnotatedRelationshipElement':
      if (!required) return { required: 0, completed: 0 };
      return { required: 1, completed: hasValue(data?.first) && hasValue(data?.second) ? 1 : 0 };

    case 'Range': {
      if (!required) return { required: 0, completed: 0 };
      const filled = hasValue(data?.min) && hasValue(data?.max);
      return { required: 1, completed: filled ? 1 : 0 };
    }

    case 'MultiLanguageProperty': {
      if (!required) return { required: 0, completed: 0 };
      const filled = hasValue(data?.value);
      return { required: 1, completed: filled ? 1 : 0 };
    }

    default: {
      if (!required) return { required: 0, completed: 0 };
      const filled = hasValue(data?.value);
      return { required: 1, completed: filled ? 1 : 0 };
    }
  }
}

export const computeCompletion = (
  schema: SubmodelUISchema | null,
  values?: SubmodelFormData
): CompletionMetrics => {
  if (!schema) return { required: 0, completed: 0 };

  return countSiblings(schema.elements, values?.elements);
};

import type { ElementFormData } from '../types/aas-elements';
import type { UIElementSchema } from '../types/ui-schema';

/** Older drafts have positional rows. A new copy always uses the template. */
export function sourceOf(
  item: Pick<ElementFormData, 'sourceItem'>,
  index: number,
  count: number
): number | 'new' {
  return item.sourceItem ?? (index < count ? index : 'new');
}

export function listDefinition(
  schema: UIElementSchema,
  item: Pick<ElementFormData, 'sourceItem'>,
  index: number
) {
  const source = sourceOf(item, index, schema.items?.length ?? 0);
  return source === 'new' ? schema.itemTemplate : schema.items?.[source];
}

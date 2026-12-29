// SPDX-License-Identifier: MPL-2.0
/** An omitted list inherits its original rows. An explicit [] removes them. */
import type { ElementFormData, SubmodelFormData } from '../types/aas-elements';
import type { UIElementSchema } from '../types/ui-schema';
import { sourceOf } from './listItems';

type Fields = SubmodelFormData['elements'];
type Defaults = (element: UIElementSchema) => ElementFormData;

/** Populate only omitted source lists, before useFieldArray registers an empty array. */
export function inheritDraftLists(
  definitions: UIElementSchema[],
  fields: Fields,
  defaults: Defaults
): Fields {
  let output = fields;
  for (const element of definitions) {
    const name = element.idShort;
    const saved = Object.prototype.hasOwnProperty.call(fields, name) ? fields[name] : undefined;
    const merged = inheritElement(element, saved, defaults);
    if (merged !== undefined && saved !== merged) {
      if (output === fields) output = { ...fields };
      output[name] = merged;
    }
  }
  return output;
}

function inheritElement(
  schema: UIElementSchema,
  saved: ElementFormData | undefined,
  defaults: Defaults
): ElementFormData | undefined {
  // Additional occurrences and new list rows start blank in the server model.
  // Never look up their nested examples by current display position.
  if (schema.modelType === 'SubmodelElementList' && schema.items?.length) {
    if (!saved || !Object.prototype.hasOwnProperty.call(saved, 'items')) {
      return { ...saved, items: defaults(schema).items };
    }
    const original = schema.items;
    if (!Array.isArray(saved.items)) return saved;
    const items = saved.items.map((row, index) => {
      const source = sourceOf(row, index, original.length);
      if (source === 'new' || !original[source]) return row;
      return inheritElement(original[source], row, defaults) ?? row;
    });
    return { ...saved, items };
  }
  if (schema.modelType === 'SubmodelElementCollection' || schema.modelType === 'Entity') {
    const key = schema.modelType === 'Entity' ? 'statements' : 'elements';
    const children = saved?.[key] ?? {};
    const merged = inheritDraftLists(schema[key] ?? [], children, defaults);
    if (merged !== children) return { ...saved, [key]: merged };
  }
  return saved;
}

import type { ConceptChoice, UIElementSchema } from '../types/ui-schema';

export interface ConceptReference {
  path: string;
  role: string;
}

/** Locations in the original form schema, independent of user input and decisions. */
export function conceptReferences(choices: ConceptChoice[], elements: UIElementSchema[]) {
  const found = new Map<string, ConceptReference[]>();
  for (const { id } of choices) found.set(id, []);
  if (!found.size) return found;

  function visit(item: UIElementSchema, path: string) {
    function add(id: string | null | undefined, role: string) {
      if (id) found.get(id)?.push({ path, role });
    }
    add(item.semanticId, 'Semantic ID');
    add(item.semanticIdListElement, 'List element semantic ID');
    add(item.valueId, 'Value ID');
    for (const id of item.supplementalSemanticIds ?? []) add(id, 'Supplemental semantic ID');
    for (const option of item.allowedValues ?? []) {
      add(option.valueId, `Allowed value “${option.value}”`);
    }

    function children(fields: UIElementSchema[] | undefined, prefix = path) {
      for (const child of fields ?? []) visit(child, `${prefix} / ${child.idShort}`);
    }
    children(item.elements);
    children(item.statements);
    children(item.annotations);
    children(item.inputVariables, `${path} / Input`);
    children(item.outputVariables, `${path} / Output`);
    children(item.inoutputVariables, `${path} / Input and output`);
    // For a nonempty list the parser uses its first item as the template too.
    if (item.items?.length) {
      item.items.forEach((entry, i) => visit(entry, `${path} / Item ${i + 1}`));
    } else if (item.itemTemplate) {
      visit(item.itemTemplate, `${path} / Item template`);
    }
  }

  for (const element of elements) visit(element, element.idShort);
  return found;
}

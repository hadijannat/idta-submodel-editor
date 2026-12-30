import { children, lookup, semantic, textOf } from './model';
import type { Element, GuideField, Reference } from './types';

const pcnManufacturer: Reference = {
  type: 'ExternalReference',
  keys: [{ type: 'GlobalReference', value: '0173-1#02-ABI295#003/0173-1#01-AHE584#003' }],
};

export type Slot = {
  field: GuideField;
  item?: Element;
  parent?: Slot;
  key: string;
  // Actual AAS indices are separate from the stable form address. Optional
  // members don't exist in an instance until the author supplies them.
  index: number;
  path: string;
  ordinal: number;
  slots: Slot[];
  required: boolean;
  alternative?: Slot;
  choiceIssue?: 'missing' | 'mismatch' | 'duplicate' | 'unknown';
  missingNames?: string[];
  protocolIssue?: boolean;
  schemeIndex?: ReadonlyMap<string, Reference>;
  canAdd: boolean;
  canRemove: boolean;
  total: number;
  done: number;
  filled: number;
};

export function ancestors(slot: Slot) {
  const parts: Slot[] = [];
  for (let cur: Slot | undefined = slot; cur; cur = cur.parent) parts.unshift(cur);
  return parts;
}

// Match the binding target, as in guide_bindings.same_target. Optional
// referredSemanticId describes the target and stays on the imported object.
export function sameTarget(first?: Reference, second?: Reference) {
  return (
    !!first &&
    !!second &&
    first.type === second.type &&
    first.keys.length > 0 &&
    first.keys.length === second.keys.length &&
    first.keys.every(
      ({ type, value }, i) => type === second.keys[i].type && value === second.keys[i].value
    )
  );
}

export function matchesProtocol(field: GuideField, item: Element) {
  const binding = field.element.supplementalSemanticIds?.[0];
  return !!item.supplementalSemanticIds?.some((ref) => sameTarget(ref, binding));
}

// Check only unmatched 02017 rows. Preserve vendor bindings as extensions.
// The WoT term shared by all examples cannot identify a protocol on its own.
export function incompleteProtocol(plan: GuideField, item: Element) {
  const fields = plan.children ?? [];
  if (fields.some((field) => matchesProtocol(field, item))) return true;
  const example = fields[0]?.element;
  if (!sameTarget(item.semanticId, example?.semanticId)) return false;
  const common = example.supplementalSemanticIds?.slice(1) ?? [];
  return (
    item.modelType !== 'SubmodelElementCollection' ||
    !item.supplementalSemanticIds?.some(
      (ref) =>
        ref.keys.length &&
        ref.keys.every((k) => k.value.trim()) &&
        !common.some((base) => sameTarget(base, ref))
    )
  );
}

// Classic keeps the first idShort, then appends or increments a two-digit counter.
function classicRepeat(
  id: string,
  names: Map<string | undefined, number>,
  fields: GuideField[]
) {
  if (!id.endsWith('__')) return undefined;
  const match = /^(.+)__(?:0[1-9]|[1-9][0-9]+)__$/.exec(id);
  if (!match || match[1].endsWith('__00__')) return undefined;
  for (const key of [match[1], match[1] + '__00__']) {
    const i = names.get(key);
    if (i !== undefined) {
      const field = fields[i];
      // Classic adds list items without duplicating their container.
      if (
        field.stem !== undefined &&
        !field.numbered &&
        field.maximum !== 1 &&
        field.element.modelType !== 'SubmodelElementList'
      ) return i;
    }
  }
  return undefined;
}

export function bindings(spec: GuideField, item?: Element) {
  const fields = spec.children ?? [];
  const rows = item ? children(item) : [];
  const list = spec.element.modelType === 'SubmodelElementList';
  const indices = fields.map((): number[] => []);
  const unknown: number[] = [];
  if (list && fields.length > 1) {
    // The 21 AutomationML groups are anonymous, with one distinct property per row.
    const keys = new Map(fields.map((f, i) => [f.memberKey, i]));
    rows.forEach((row, i) => {
      const matches = children(row).flatMap((child) => {
        const pos = keys.get(child.idShort);
        return pos === undefined ? [] : [pos];
      });
      if (row.modelType === 'SubmodelElementCollection' && matches.length === 1)
        indices[matches[0]].push(i);
      else unknown.push(i);
    });
  } else if (list) {
    rows.forEach((_, i) => indices[0].push(i));
  } else {
    const names = new Map(fields.map(({ element }, i) => [element.idShort, i]));
    // The 02036 guide shortens two fixed names in the source. Keep imported rows intact.
    if (
      spec.element.idShort === 'Manufacturer' &&
      sameTarget(spec.element.semanticId, pcnManufacturer)
    ) {
      for (const suffix of ['0', '1']) {
        const index = names.get('PhysicalAddress' + suffix);
        const source = 'PhysicalAddress__' + suffix + '__';
        if (index !== undefined && !names.has(source)) names.set(source, index);
      }
    }
    const repeated = fields.flatMap((f, i) => (f.stem === undefined ? [] : [{ stem: f.stem, i }]));
    const concepts = new Map(
      fields.flatMap((f, i) => (f.matchConcepts ?? []).map((iri) => [iri, i] as const))
    );
    const namedByRole = fields.flatMap((f, i) =>
      f.numbered || spec.requireAny?.includes(f.element.idShort ?? '')
        ? [{ ref: f.element.semanticId, i }]
        : []
    );
    rows.forEach((el, i) => {
      const id = el.idShort ?? '';
      // 02017 interface and definition names are arbitrary local identifiers.
      // A prototype name can refer to a different protocol or mechanism.
      const pos =
        spec.protocols || spec.schemes
          ? namedByRole.find(
              ({ ref, i }) =>
                sameTarget(ref, el.semanticId) &&
                (!spec.protocols || matchesProtocol(fields[i], el))
            )?.i
          : (names.get(id) ??
            (el.semanticId?.keys.length === 1 ? concepts.get(semantic(el)) : undefined) ??
            repeated.find(
              ({ stem }) => id.startsWith(stem) && /^[0-9]+$/.test(id.slice(stem.length))
            )?.i ??
            classicRepeat(id, names, fields) ??
            namedByRole.find(({ ref }) => sameTarget(ref, el.semanticId))?.i);
      if (pos === undefined) unknown.push(i);
      else indices[pos].push(i);
    });
  }
  return { indices, unknown, rows };
}

// 02017 permits application-specific mechanisms. They share the mandatory
// scheme Property with the standard definitions but carry a distinct identity.
export function validCustomScheme(entry: Element, definitions: GuideField) {
  const scheme = lookup(entry, 'scheme');
  if (
    !entry.idShort ||
    entry.modelType !== 'SubmodelElementCollection' ||
    !entry.semanticId?.keys.length ||
    !entry.semanticId.keys.every((k) => k.value.trim()) ||
    scheme?.modelType !== 'Property' ||
    scheme.valueType !== 'xs:string' ||
    !textOf(scheme).trim()
  )
    return false;
  const mechanisms = definitions.children?.map((d) =>
    d.children?.find((f) => f.element.idShort === 'scheme')
  );
  return (
    sameTarget(scheme.semanticId, mechanisms?.[0]?.element.semanticId) &&
    mechanisms?.every((f) => !f?.choices?.includes(textOf(scheme)))
  );
}

// One index per interface and tree construction. A repeated form or combination
// must not rescan all definitions for every security reference.
export function interfaceSchemes(slot: Slot): ReadonlyMap<string, Reference> {
  const [root, protocol] = ancestors(slot);
  if (protocol?.schemeIndex) return protocol.schemeIndex;
  const endpoint = lookup(protocol?.item, 'EndpointMetadata');
  const definitions = lookup(endpoint, 'securityDefinitions');
  const result = new Map<string, Reference>();
  if (protocol) protocol.schemeIndex = result;
  const submodelId = root.item?.id;
  if (
    typeof submodelId !== 'string' ||
    !submodelId ||
    !protocol?.item?.idShort ||
    definitions?.modelType !== 'SubmodelElementCollection'
  )
    return result;
  const plan = protocol.field.children
    ?.find((f) => f.element.idShort === 'EndpointMetadata')
    ?.children?.find((f) => f.schemes);
  if (!plan) return result;
  const { rows, unknown } = bindings(plan, definitions);
  const custom = new Set(unknown);
  for (const [i, entry] of rows.entries()) {
    if (
      !entry.idShort ||
      (custom.has(i) && !validCustomScheme(entry, plan)) ||
      !entry.semanticId ||
      entry.modelType !== 'SubmodelElementCollection' ||
      lookup(entry, 'scheme')?.modelType !== 'Property'
    )
      continue;
    result.set(entry.idShort, {
      type: 'ModelReference',
      keys: [
        { type: 'Submodel', value: submodelId },
        ...[protocol.item.idShort, 'EndpointMetadata', 'securityDefinitions', entry.idShort].map(
          (value) => ({ type: 'SubmodelElementCollection', value })
        ),
      ],
    });
  }
  return result;
}

function combinationName(slot: Slot) {
  const owner = slot.parent?.parent;
  return owner?.field.combination ? owner.item?.idShort : undefined;
}

export function schemeOptions(slot: Slot) {
  const options = interfaceSchemes(slot);
  const owner = slot.parent?.parent;
  const excluded = combinationName(slot);
  if (!owner || !excluded) return options;
  // All entries in this combination exclude the same local definition.
  if (owner.schemeIndex) return owner.schemeIndex;
  const available = new Map(options);
  available.delete(excluded);
  owner.schemeIndex = available;
  return available;
}

export function selectedScheme(slot: Slot, options: ReadonlyMap<string, Reference>) {
  const ref = slot.item?.value;
  if (!ref || typeof ref !== 'object' || Array.isArray(ref)) return '';
  const last = ref.keys[ref.keys.length - 1]?.value;
  if (!last || last === combinationName(slot)) return '';
  const expected = options.get(last);
  if (!expected || ref.type !== expected.type || ref.keys.length !== expected.keys.length)
    return '';
  return ref.keys.every(
    (k, i) => k.type === expected.keys[i].type && k.value === expected.keys[i].value
  )
    ? last
    : '';
}

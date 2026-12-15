import { label } from './language';
import { invalidInteger } from './guideIntegers';
import { validProjectMedia } from './plant';
import { addField, children, isGroup, langValues, lookup, semantic, textOf } from './model';
import { searchText } from './libraryIndex';
import type { Element, GuideField, Locale, Reference, Submodel } from './types';
import {
  ancestors,
  bindings,
  incompleteProtocol,
  interfaceSchemes,
  matchesProtocol,
  sameTarget,
  selectedScheme,
  validCustomScheme,
  type Slot,
} from './guideBindings';

export type { Slot } from './guideBindings';

export function caption(slot: Slot, locale: Locale) {
  const { element } = slot.field;
  const name =
    element.displayName?.find((row) => row.language === locale)?.text ||
    label(
      element.idShort ||
        slot.field.memberKey ||
        slot.parent?.field.element.idShort ||
        element.modelType,
      locale
    );
  const title = name.charAt(0).toUpperCase() + name.slice(1);
  return slot.ordinal ? title + ' ' + slot.ordinal : title;
}

export function roleOf(field: GuideField, item: Element) {
  const roles = field.roles ?? [];
  const candidates = (item.qualifiers ?? []).filter((q) =>
    roles.some((r) => r.type === q.type || sameTarget(q.semanticId, r.semanticId))
  );
  const active = candidates.filter((q) => q.value === 'true' || q.value === '1');
  const valid =
    !candidates.length ||
    (active.length === 1 &&
      new Set(candidates.map((q) => q.type)).size === candidates.length &&
      candidates.every(
        (q) =>
          q.kind === 'ValueQualifier' &&
          q.valueType === 'xs:boolean' &&
          ['true', '1', 'false', '0'].includes(q.value ?? '') &&
          roles.some((r) => r.type === q.type && sameTarget(q.semanticId, r.semanticId))
      ));
  return { candidates, selected: valid ? (active[0]?.type ?? '') : 'invalid' };
}

export function previewValue(item?: Element, locale: Locale = 'en'): string {
  if (!item) return '';
  const path = (ref?: Reference) =>
    ref?.keys.length && ref.keys.every((k) => k.value.trim())
      ? ref.keys.map((k) => k.value).join(' → ')
      : '';
  if (item.modelType === 'RelationshipElement') {
    const first = path(item.first),
      second = path(item.second);
    return first && second ? first + ' ↔ ' + second : '';
  }
  if (item.modelType === 'BasicEventElement') {
    const observed = path(item.observed);
    return item.direction && item.state && item.observed?.type === 'ModelReference' && observed
      ? [observed, item.direction, item.state].join(' · ')
      : '';
  }
  if (item.modelType === 'Entity')
    return item.globalAssetId && !item.specificAssetIds
      ? item.globalAssetId.trim()
      : !item.globalAssetId &&
          item.specificAssetIds?.length &&
          item.specificAssetIds.every((id) => id.name.trim() && id.value.trim())
        ? item.specificAssetIds.map((id) => id.name + ' = ' + id.value).join(' · ')
        : '';
  if (item.modelType === 'ReferenceElement') {
    const ref = item.value;
    return ref &&
      typeof ref === 'object' &&
      !Array.isArray(ref) &&
      ref.keys.every((k) => k.value.trim())
      ? ref.keys.map((k) => k.value).join(' → ')
      : '';
  }
  if (item.modelType === 'Blob')
    return textOf(item)
      ? Math.floor((textOf(item).replace(/=+$/, '').length * 3) / 4) + ' bytes'
      : '';
  if (item.modelType === 'Range') return [item.min, item.max].filter(Boolean).join(' – ');
  if (item.modelType === 'MultiLanguageProperty')
    return textOf(item, locale).trim() || langValues(item).find((v) => v.text.trim())?.text || '';
  return textOf(item).trim();
}

// Bounds in the guide are inclusive, non-negative safe integers. Preserve
// fractional precision at the upper edge even for 100.000000000000000001.
export function outsideBounds(field: GuideField, item: Element) {
  const type = field.element.valueType;
  if (item.modelType === 'Range')
    return invalidInteger(type, item.min) || invalidInteger(type, item.max);
  if (item.modelType !== 'Property') return false;
  const value = textOf(item);
  if (item.value !== undefined && invalidInteger(type, value)) return true;
  if (!value) return false;
  if (field.canIdentifier)
    return !/^(?:can:\/\/)?0x(?:[01][0-9a-f]{7}|[0-9a-f]{1,7})$/i.test(value);
  if (field.nonNegative) {
    // Check the mantissa, including values too small to represent as a JS number.
    const parsed = /^([+-]?)(\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.exec(value);
    return !parsed || (parsed[1] === '-' && /[1-9]/.test(parsed[2]));
  }
  if (!field.bounds) return false;
  if (!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/.test(value)) return true;
  const [low, high] = field.bounds;
  const [whole, fraction = ''] = value.replace(/^[+-]/, '').split('.');
  const n = Number(whole);
  const nonzero = /[1-9]/.test(fraction);
  return (
    (value.startsWith('-') && (n !== 0 || nonzero)) ||
    n < low ||
    n > high ||
    (n === high && nonzero)
  );
}

// The guide supports the homogeneous, non-recursive forms of IDTA 02020 Table 12.
export function listMember(modelType: string): GuideField {
  return {
    minimum: 1,
    element: {
      modelType,
      ...(modelType === 'MultiLanguageProperty' ? {} : { valueType: 'xs:string' }),
    },
  };
}
function specialise(spec: GuideField, item?: Element) {
  const kind = item?.typeValueListElement;
  if (!spec.itemTypes || typeof kind !== 'string' || !spec.itemTypes.includes(kind)) return spec;
  return { ...spec, children: [listMember(kind)] };
}

// The tree includes optional groups, even before they exist. Their children
// remain discoverable in search without counting toward the active obligations.
export function guideTree(root: GuideField, sm: Submodel, submodelIndex: number) {
  const all: Slot[] = [];
  const fileFields = new Map<Element, GuideField>();
  const missing: Slot[] = [];
  const extra: { parent: Slot; item: Element; index: number }[] = [];
  function visit(
    field: GuideField,
    item: Element | undefined,
    parent: Slot | undefined,
    key: string,
    index: number,
    ordinal: number,
    path: string,
    required: boolean,
    active: boolean,
    canAdd = false,
    canRemove = false
  ) {
    field = specialise(field, item);
    const slot: Slot = {
      field,
      item,
      parent,
      key,
      index,
      ordinal,
      path,
      required,
      canAdd,
      canRemove,
      slots: [],
      total: 0,
      done: 0,
      filled: 0,
    };
    if (parent) all.push(slot);
    // All fields edits the same elements. Reuse this guide binding, including
    // repeated groups, without guessing the file kind from an imported name.
    if (item?.modelType === 'File' && field.element.modelType === 'File')
      fileFields.set(item, field);
    const group = isGroup(field.element);
    const selfManaged = field.element.entityType === 'SelfManagedEntity';
    const filled =
      item?.modelType === 'Capability' || ((!group || selfManaged) && !!previewValue(item));
    const invalid =
      item &&
      (field.element.modelType !== item.modelType ||
        (field.element.valueType && field.element.valueType !== item.valueType) ||
        (field.element.entityType && field.element.entityType !== item.entityType) ||
        (item.modelType === 'ReferenceElement' && !!item.value && !filled) ||
        (['RelationshipElement', 'BasicEventElement'].includes(item.modelType) && !filled) ||
        field.unavailable ||
        (field.numbered && !/^Policy[0-9]{2,3}$/.test(item.idShort ?? '')) ||
        (field.roles && roleOf(field, item).selected === 'invalid') ||
        (field.itemTypes &&
          (!field.itemTypes.includes(String(item.typeValueListElement)) ||
            item.valueTypeListElement !== field.element.valueTypeListElement)) ||
        (field.element.modelType === 'SubmodelElementList' &&
          (field.element.orderRelevant ?? true) !== (item.orderRelevant ?? true)) ||
        (field.element.semanticId && !sameTarget(field.element.semanticId, item.semanticId)) ||
        (field.element.semanticIdListElement &&
          !sameTarget(field.element.semanticIdListElement, item.semanticIdListElement)) ||
        (field.protocol &&
          (!matchesProtocol(field, item) ||
            parent?.field.children?.some(
              (other) => other !== field && matchesProtocol(other, item)
            ))) ||
        (field.plantFile && filled && !validProjectMedia(item.contentType)) ||
        (field.requiredMedia &&
          filled &&
          item.contentType?.split(';')[0].trim().toLowerCase() !== field.requiredMedia) ||
        outsideBounds(field, item) ||
        (field.choices && item.value !== undefined && !field.choices.includes(textOf(item))));
    if (field.protocol && invalid) slot.protocolIssue = true;
    if (active && (invalid || (selfManaged && item) || (required && (!group || !item)))) {
      slot.total = 1;
      if (filled && !invalid) slot.done = 1;
      else missing.push(slot);
    }
    slot.filled = filled ? 1 : 0;
    if (!group || (item && item.modelType !== field.element.modelType)) return slot;
    const { indices, unknown, rows } = bindings(field, item);
    unknown.forEach((i) => {
      extra.push({ parent: slot, item: rows[i], index: i });
      if (previewValue(rows[i])) slot.filled++;
    });
    const parentKey =
      field.element.modelType === 'Submodel'
        ? 'submodelElements'
        : field.element.modelType === 'Entity'
          ? 'statements'
          : 'value';
    const list = field.element.modelType === 'SubmodelElementList';
    field.children?.forEach((spec, i) => {
      const count = indices[i].length;
      const n = Math.max(count, spec.minimum, 1);
      const repeated = spec.maximum !== 1;
      for (let j = 0; j < n; j++) {
        const pos = indices[i][j] ?? -1;
        const row = visit(
          spec,
          rows[pos],
          slot,
          key + '/' + i + '-' + j,
          pos,
          repeated ? j + 1 : 0,
          path +
            '.' +
            (pos < 0 ? spec.element.idShort || 'list item' : parentKey + '[' + pos + ']'),
          j < spec.minimum ||
            (pos >= 0 &&
              (list ||
                spec.minimum > 0 ||
                !!field.requireAny?.includes(spec.element.idShort ?? ''))),
          active && !!item,
          pos >= 0 && j === n - 1 && (spec.maximum === undefined || count < spec.maximum),
          pos >= 0 && count > spec.minimum
        );
        slot.slots.push(row);
        slot.done += row.done;
        slot.total += row.total;
        slot.filled += row.filled;
      }
    });
    if (active && item && field.canForm) {
      const direct = rows.filter((r) =>
        ['canv_offset', 'canv_length', 'canv_valueOffset', 'canv_enumeratedValues'].includes(
          r.idShort ?? ''
        )
      );
      if (
        direct.length &&
        (lookup(item, 'canv_payloadMapping') ||
          !textOf(lookup(item, 'canv_offset')).trim() ||
          !textOf(lookup(item, 'canv_length')).trim())
      ) {
        slot.choiceIssue = 'mismatch';
        missing.push(slot);
        slot.total++;
      }
    }
    if (active && item && field.requiredNames) {
      const labels = rows
        .map((row) => textOf(lookup(row, 'variableName')))
        .filter((name) => name.trim());
      const assigned = new Set(labels);
      slot.missingNames = field.requiredNames.filter((name) => !assigned.has(name));
      if (labels.length !== assigned.size) slot.choiceIssue = 'duplicate';
      else if (slot.missingNames.length) slot.choiceIssue = 'missing';
      slot.total++;
      if (slot.choiceIssue) missing.push(slot);
      else slot.done++;
    }
    if (active && item && list && (field.children?.length ?? 0) > 1) {
      if (unknown.length) slot.choiceIssue = 'unknown';
      else if (indices.some((positions) => positions.length > 1)) slot.choiceIssue = 'duplicate';
      if (slot.choiceIssue) {
        missing.push(slot);
        slot.total++;
      }
    }
    if (active && item && field.children?.[0]?.schemeReference) {
      // Evaluate all references against the same interface, including imports.
      const options = interfaceSchemes(slot.slots[0]);
      const seen = new Set<string>();
      for (const row of slot.slots) {
        if (!row.item || !row.done) continue;
        const chosen = selectedScheme(row, options);
        if (!chosen || seen.has(chosen)) {
          row.choiceIssue = chosen ? 'duplicate' : 'mismatch';
          row.done--;
          slot.done--;
          missing.push(row);
        }
        seen.add(chosen);
      }
    }
    if (active && item && field.requireAny) {
      const selected = slot.slots.filter(
        (s) => s.item && field.requireAny!.includes(s.field.element.idShort ?? '')
      );
      const tag =
        field.discriminator &&
        slot.slots.find((s) => s.field.element.idShort === field.discriminator);
      if (
        (field.schemes && unknown.some((i) => !validCustomScheme(rows[i], field))) ||
        (field.protocols && unknown.some((i) => incompleteProtocol(field, rows[i])))
      )
        slot.choiceIssue = 'unknown';
      else if (!selected.length && !(field.schemes && unknown.length)) slot.choiceIssue = 'missing';
      else if (
        tag &&
        tag.item &&
        textOf(tag.item) &&
        !selected.some((s) => s.field.element.idShort === textOf(tag.item))
      )
        slot.choiceIssue = 'mismatch';
      slot.total++;
      if (slot.choiceIssue) missing.push(slot);
      else slot.done++;
    }
    // Only siblings share a rule. Keep conflicting imports visible and removable.
    const chosen = new Map<string, Slot>();
    for (const row of slot.slots)
      if (row.field.exclusive && row.item) chosen.set(row.field.exclusive, row);
    if (chosen.size)
      for (const row of slot.slots) {
        const other = row.field.exclusive && chosen.get(row.field.exclusive);
        if (!other || other === row) continue;
        row.alternative = other;
        if (row.item && active) {
          missing.push(row);
          row.total++;
          slot.total++;
        }
      }
    return slot;
  }
  const top = visit(root, sm, undefined, '', 0, 0, 'submodels[' + submodelIndex + ']', true, true);
  return { top, all, missing, extra, fileFields };
}

export type GuideTree = ReturnType<typeof guideTree>;

// Defer indexing until the first search. Most labels are shared by all
// repetitions of a group. Stop at the visible results plus one, even for
// multi-megabyte imports with thousands of runs.
export function fieldSearch(all: Slot[], locale: Locale) {
  const labels = new Map<GuideField, string>();
  const entries = new Map<Slot, string>();
  return (query: string, limit: number) => {
    const term = searchText(query).trim();
    const tokens = term.split(/\s+/);
    const exact: Slot[] = [];
    const results: Slot[] = [];
    for (const slot of all) {
      let text = entries.get(slot);
      if (text === undefined) {
        const { field, item } = slot;
        let title = labels.get(field);
        if (title === undefined) {
          const base = { ...slot, ordinal: 0 };
          title = searchText(
            caption(base, 'en'),
            caption(base, 'de'),
            field.element.idShort,
            semantic(field.element)
          );
          labels.set(field, title);
        }
        text =
          title +
          ' ' +
          searchText(item?.idShort, String(slot.ordinal || ''), previewValue(item, locale));
        entries.set(slot, text);
      }
      if (tokens.every((token) => text.includes(token))) {
        // Prefer a field named Capability to containers that only mention it.
        const matchesId = [slot.field.element.idShort, slot.item?.idShort].some(
          (id) => id && searchText(id) === term
        );
        (matchesId ? exact : results).push(slot);
      }
      if (exact.length + results.length >= limit) break;
    }
    return [...exact, ...results];
  };
}

export function ensureSlot(sm: Submodel, slot: Slot) {
  if (!slot.parent) return sm;
  let current: Element = sm;
  for (const step of ancestors(slot).slice(1)) {
    if (step.alternative && !step.item)
      throw new Error('Remove the other alternative in this group before entering this field.');
    if (step.index >= 0) current = children(current)[step.index];
    else {
      // Creating a missing ancestor can already have inserted its required children.
      const parent = step.parent!.field;
      const { indices, rows } = bindings(parent, current);
      if (
        step.field.exclusive &&
        parent.children!.some(
          (other, i) =>
            other !== step.field &&
            other.exclusive === step.field.exclusive &&
            indices[i].length > 0
        )
      )
        throw new Error('Remove the other alternative in this group before entering this field.');
      // A specialised child is local to this list and reuses its only slot.
      const positions =
        indices[
          parent.element.modelType === 'SubmodelElementList' && !step.field.memberKey
            ? 0
            : parent.children!.indexOf(step.field)
        ];
      current = rows[positions[(step.ordinal || 1) - 1]] ?? addField(current, step.field);
    }
    if (!current || current.modelType !== step.field.element.modelType)
      throw new Error('The imported field has a different type. Check the original model.');
  }
  return current;
}

export function targetSlot(all: Slot[], focus: string) {
  const path = focus
    .replace(/^environment\./, '')
    .replace(/submodel_elements\[/g, 'submodelElements[');
  return (
    all.find((s) => s.path === path) ??
    all
      .filter((s) => path.startsWith(s.path + '.'))
      .sort((a, b) => b.path.length - a.path.length)[0]
  );
}

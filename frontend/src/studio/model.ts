import type {
  BasicBuyer,
  Buyer,
  Catalogue,
  Code,
  Draft,
  Element,
  Environment,
  FilePart,
  LangString,
  Opened,
  Reference,
  Shell,
  Submodel,
  Guide,
  GuideField,
} from './types';

export const examples: BasicBuyer[] = [
  {
    schemaVersion: 1,
    name: 'Buyer A',
    version: '1.0',
    template: '02006-4.0',
    target: '3.1',
    format: 'aasx-json',
    languages: ['en'],
    require: ['serial', 'link'],
  },
  {
    schemaVersion: 1,
    name: 'Buyer B',
    version: '1.0',
    template: '02006-4.0',
    target: '3.1',
    format: 'aasx-json',
    languages: ['en', 'de'],
    require: ['serial', 'link'],
  },
];

export const uuid = () => 'urn:uuid:' + crypto.randomUUID();
export const semantic = (e?: Element) => e?.semanticId?.keys[0]?.value || '';
export const keyFor = (guide: Guide) => ('key' in guide ? guide.key : guide.number);
export function codeOf(catalogue: Catalogue, s?: Submodel): Code | undefined {
  const id = semantic(s);
  if (!id) return;
  const matches = Object.values(catalogue).filter((t) => t.semanticId === id);
  if (matches.length <= 1) return matches[0] && keyFor(matches[0]);
  const declared = s?.administration?.templateId;
  const exact = matches.filter((t) => {
    const source = 'key' in t ? undefined : t.environment.submodels?.[0];
    const reference = 'key' in t ? t.reference : source?.semanticId;
    const templateId = 'key' in t ? t.templateId : source?.administration?.templateId;
    return (
      comparable(reference) === comparable(s?.semanticId) &&
      (declared === undefined || templateId === declared)
    );
  });
  return exact.length === 1 ? keyFor(exact[0]) : undefined;
}
export const nameplate = (draft: Draft) =>
  draft.environment.submodels?.find(
    (s) => semantic(s) === 'https://admin-shell.io/idta/cds/nameplate/4'
  );
export const shellOf = (d: Draft) => d.environment.assetAdministrationShells?.[0];
export const idsOf = (obj: Environment) =>
  [
    ...(obj.assetAdministrationShells ?? []).map((s) => s.id),
    ...(obj.assetAdministrationShells ?? []).map((s) => s.assetInformation.globalAssetId || ''),
    ...(obj.submodels ?? []).map((s) => s.id),
  ].filter(Boolean);
export const identities = (d: Draft) => idsOf(d.environment);
export const children = (e: Element): Element[] =>
  e.modelType === 'Submodel'
    ? ((e as Submodel).submodelElements ?? [])
    : e.modelType === 'Entity'
      ? (e.statements ?? [])
      : e.modelType === 'SubmodelElementList' || e.modelType === 'SubmodelElementCollection'
        ? ((e.value as Element[] | undefined) ?? [])
        : [];
export const isGroup = (e: Element) =>
  ['Submodel', 'SubmodelElementCollection', 'SubmodelElementList', 'Entity'].includes(e.modelType);
export const required = (e?: Element) =>
  !!e?.qualifiers?.some(
    (q) => q.type === 'SMT/Cardinality' && (q.value === 'One' || q.value === 'OneToMany')
  );
export const resolve = (root: Element | undefined, path: number[]) =>
  path.reduce<Element | undefined>((node, index) => node && children(node)[index], root);
export function fields(root?: Element, path: number[] = []): { node: Element; path: number[] }[] {
  return root
    ? children(root).flatMap((node, i) => {
        const next = [...path, i];
        return [{ node, path: next }, ...fields(node, next)];
      })
    : [];
}
const addressFields = new Set(['StreetName', 'StreetNo', 'PostalCode', 'CityName', 'CountryCode']);
const markingFields = new Set([
  'TypeOfConformityRegulation',
  'IdentifierOfCertificate',
  'CertificateSupplement',
  'DateOfIssue',
  'EndOfValidity',
  'MarkingFile',
  'AdditionalMarkingText',
]);

// Guided fields refer to the product, its address and its first marking. A nested
// component may legally reuse the same idShort in a completely different scope.
export function lookup(root: Element | undefined, id: string): Element | undefined {
  if (!root) return;
  let parent = root;
  if (root.modelType === 'Submodel') {
    if (addressFields.has(id)) {
      const address = children(root).find((item) => item.idShort === 'AddressInformation');
      if (address?.modelType !== 'SubmodelElementCollection') return;
      parent = address;
    } else if (markingFields.has(id)) {
      const list = children(root).find((item) => item.idShort === 'Markings');
      if (list?.modelType !== 'SubmodelElementList') return;
      const first = children(list)[0];
      if (first?.modelType !== 'SubmodelElementCollection') return;
      parent = first;
    }
  }
  return children(parent).find((item) => item.idShort === id);
}

export function textOf(e?: Element, language = 'en'): string {
  if (e?.modelType === 'MultiLanguageProperty')
    return (
      (e.value as LangString[] | undefined)?.find(
        (v) => v.language.toLowerCase() === language.toLowerCase()
      )?.text ?? ''
    );
  return typeof e?.value === 'string' ? e.value : '';
}
export const langValues = (e?: Element) =>
  (e?.modelType === 'MultiLanguageProperty' ? (e.value as LangString[] | undefined) : undefined) ??
  [];
export function setText(e: Element, value: string, language = 'en') {
  // A coded value only describes the literal for which it was supplied.
  if (textOf(e, language) !== value) delete e.valueId;
  if (e.modelType === 'MultiLanguageProperty') {
    const items = langValues(e);
    const same = items.find((row) => row.language.toLowerCase() === language.toLowerCase());
    const next = value
      ? same
        ? items.map((row) => (row === same ? { ...row, text: value } : row))
        : [...items, { language, text: value }]
      : items.filter((row) => row !== same);
    if (next.length) e.value = next;
    else delete e.value;
  } else if (value) e.value = value;
  else delete e.value;
}

export function setChildren(e: Element, values: Element[]) {
  if (e.modelType === 'Submodel') {
    if (values.length) (e as Submodel).submodelElements = values;
    else delete (e as Submodel).submodelElements;
  } else if (e.modelType === 'Entity') {
    if (values.length) e.statements = values;
    else delete e.statements;
  } else if (values.length) e.value = values;
  else delete e.value;
}

// Only called on a template copy. Existing products bypass this transformation.
export function instantiate(source: Element, listItem = false): Element {
  const item: Element = structuredClone(source);
  const qualifiers = item.qualifiers?.filter(
    (q) => q.kind !== 'TemplateQualifier' && !q.type.startsWith('SMT/')
  );
  if (qualifiers?.length) item.qualifiers = qualifiers;
  else delete item.qualifiers;
  if (listItem) delete item.idShort;
  if (item.modelType === 'Submodel') {
    (item as Submodel).id = uuid();
    (item as Submodel).kind = 'Instance';
  }
  if (isGroup(item)) {
    const list = item.modelType === 'SubmodelElementList';
    const items = children(source).filter((el) => list || !isGroup(el) || required(el));
    setChildren(
      item,
      items.map((el) => instantiate(el, list))
    );
  } else {
    delete item.value;
    delete item.valueId;
    delete item.min;
    delete item.max;
    if (item.modelType === 'File') delete item.contentType;
  }
  return item;
}

export function append(parent: Element, item: Element) {
  setChildren(parent, [
    ...children(parent),
    instantiate(item, parent.modelType === 'SubmodelElementList'),
  ]);
}
export function removeAt(draft: Draft, parent: Element, index: number) {
  const branch = children(parent)[index];
  if (!branch) return;
  const removed = new Set<string>();
  walk(branch, (node) => {
    if (node.modelType === 'File' && typeof node.value === 'string')
      removed.add(partPath(node.value));
  });
  setChildren(
    parent,
    children(parent).filter((_, i) => i !== index)
  );
  removeUnusedFiles(draft, removed);
}

export function subRef(id: string): Reference {
  return { type: 'ModelReference', keys: [{ type: 'Submodel', value: id }] };
}
export function makeShell(submodels: Submodel[], kind = 'Instance'): Shell {
  return {
    modelType: 'AssetAdministrationShell',
    idShort: 'Product',
    id: uuid(),
    assetInformation: { assetKind: kind, globalAssetId: uuid() },
    submodels: submodels.map((sm) => subRef(sm.id)),
  };
}

// Property order in JSON carries no semantic meaning. Array order still matters.
export function comparable(value: unknown): string {
  return JSON.stringify(value, (_, node) =>
    node && typeof node === 'object' && !Array.isArray(node)
      ? Object.fromEntries(
          Object.keys(node)
            .sort()
            .map((key) => [key, node[key]])
        )
      : node
  );
}

export const iec61360Id =
  'https://admin-shell.io/DataSpecificationTemplates/DataSpecificationIec61360/3';

// IDTA 01003-a v3.1.1 lists four deprecated aliases for the template reference.
// A semantic ID, definition text or matching string elsewhere is never a candidate.
const iec61360Aliases = new Set(
  ['http', 'https'].flatMap((scheme) =>
    ['Iec', 'IEC'].map(
      (part) =>
        scheme +
        '://admin-shell.io/DataSpecificationTemplates/DataSpecification' +
        part +
        '61360/3/0'
    )
  )
);
type Definitions = NonNullable<Environment['conceptDescriptions']>;
function deprecatedKeys(definitions: Definitions) {
  return definitions.flatMap((cd, index) =>
    (cd.embeddedDataSpecifications ?? []).flatMap((spec, position) => {
      const ref = spec.dataSpecification;
      const key = ref.keys[0];
      if (
        spec.dataSpecificationContent.modelType !== 'DataSpecificationIec61360' ||
        ref.type !== 'ExternalReference' ||
        Object.keys(ref).length !== 2 ||
        ref.keys.length !== 1 ||
        key.type !== 'GlobalReference' ||
        !iec61360Aliases.has(key.value)
      )
        return [];
      return [{ index, position, label: cd.idShort || cd.id, from: key.value }];
    })
  );
}

export function legacyReferences(d: Draft) {
  return (d.buyer?.target ?? d.target) === '3.1'
    ? deprecatedKeys(d.environment.conceptDescriptions ?? [])
    : [];
}

// Only offer reversal for a pinned definition that is otherwise exactly the same.
// A custom entry or a changed definition must never be replaced by this action.
export function restorableReferences(d: Draft, catalogue: Catalogue) {
  const { changed } = compareDefinitions(d, catalogue);
  const supplied = d.environment.conceptDescriptions ?? [];
  return changed.flatMap((original) => {
    const references = deprecatedKeys([original]);
    if (!references.length) return [];
    const index = supplied.findIndex((cd) => cd.id === original.id);
    const normalized = structuredClone(original);
    for (const { position } of references) {
      normalized.embeddedDataSpecifications![position].dataSpecification.keys[0].value = iec61360Id;
    }
    return comparable(supplied[index]) === comparable(normalized) ? [{ index, original }] : [];
  });
}

export function restoreReferences(d: Draft, catalogue: Catalogue) {
  const entries = restorableReferences(d, catalogue);
  if (!entries.length) return;
  const definitions = (d.environment.conceptDescriptions ?? []).slice();
  for (const { index, original } of entries) definitions[index] = structuredClone(original);
  d.environment.conceptDescriptions = definitions;
}

export function updateReferences(d: Draft) {
  if (d.buyer?.require.includes('definitions')) {
    throw new Error('This buyer requires the original concept descriptions.');
  }
  const edits = legacyReferences(d);
  if (!edits.length) return;
  // Concept descriptions are ordinarily shared by undo history and the pinned catalogue.
  const definitions = structuredClone(d.environment.conceptDescriptions!);
  for (const { index, position } of edits) {
    definitions[index].embeddedDataSpecifications![position].dataSpecification.keys[0].value =
      iec61360Id;
  }
  d.environment.conceptDescriptions = definitions;
}

export function compareDefinitions(d: Draft, catalogue: Catalogue) {
  const supplied = new Map((d.environment.conceptDescriptions ?? []).map((cd) => [cd.id, cd]));
  const expected = new Map<string, Definitions[number]>();
  const ambiguous = new Set<string>();
  const omitted = new Set<string>();
  for (const sm of d.environment.submodels ?? []) {
    const code = codeOf(catalogue, sm);
    if (!code) continue;
    const guide = catalogue[code];
    if ('key' in guide) guide.omittedDefinitions?.forEach((id) => omitted.add(id));
    for (const cd of definitionsOf(guide)) {
      const earlier = expected.get(cd.id);
      if (earlier && comparable(earlier) !== comparable(cd)) ambiguous.add(cd.id);
      else expected.set(cd.id, cd);
    }
  }
  // There is no single original to restore when two releases disagree.
  const unambiguous = [...expected.values()].filter((cd) => !ambiguous.has(cd.id));
  const missing = unambiguous.filter((cd) => !supplied.has(cd.id));
  const changed = unambiguous.filter(
    (cd) => supplied.has(cd.id) && comparable(supplied.get(cd.id)) !== comparable(cd)
  );
  return { missing, changed, ambiguous: [...ambiguous], omitted: [...omitted] };
}

export function definitionsOf(entry: Guide) {
  if ('key' in entry) {
    if (!entry.plan) throw new Error('Load this guide before editing.');
    return entry.plan.conceptDescriptions;
  }
  return entry.environment.conceptDescriptions ?? [];
}

// New instances contain only the required branches. A list prototype is anonymous.
// Reserve existing names across deletions and imported vendor extensions.
export function addField(parent: Element, field: GuideField) {
  const rows = children(parent);
  if (field.unavailable) throw new Error('This field has conflicting source requirements.');
  const el = structuredClone(field.element);
  if (field.stem !== undefined) {
    const taken = new Set(rows.map((row) => row.idShort));
    let i = 1;
    if (field.numbered || el.idShort?.endsWith('__') || taken.has(el.idShort))
      do {
        if (field.numbered && field.maximum && i > field.maximum)
          throw new Error('All numbered rows are in use.');
        el.idShort = field.stem + String(i++).padStart(field.digits ?? 2, '0');
      } while (taken.has(el.idShort));
  }
  for (const child of field.children ?? []) {
    for (let i = 0; i < child.minimum; i++) addField(el, child);
  }
  setChildren(parent, [...rows, el]);
  return el;
}

export function instanceOf(guide: Guide): Submodel {
  if (!('key' in guide)) return instantiate(guide.environment.submodels![0]) as Submodel;
  if (!guide.plan) throw new Error('Load this guide before editing.');
  const result = structuredClone(guide.plan.root.element) as Submodel;
  result.id = uuid();
  for (const child of guide.plan.root.children ?? []) {
    for (let i = 0; i < child.minimum; i++) addField(result, child);
  }
  return result;
}

export interface DefinitionConflict {
  current: Definitions[number];
  incoming: Definitions[number];
}

export function definitionConflicts(d: Draft, t: Guide): DefinitionConflict[] {
  const existing = new Map((d.environment.conceptDescriptions ?? []).map((cd) => [cd.id, cd]));
  return definitionsOf(t).flatMap((incoming) => {
    const current = existing.get(incoming.id);
    return current && comparable(current) !== comparable(incoming) ? [{ current, incoming }] : [];
  });
}

// A battery-specific guide can share the general guide's semantic ID.
// Only distinct, explicitly declared templates may coexist for the same ID.
export function includesTemplate(submodels: Submodel[] | undefined, t: Guide) {
  const templateId =
    'key' in t ? t.templateId : t.environment.submodels?.[0].administration?.templateId;
  return !!submodels?.some((sm) => {
    if (semantic(sm) !== t.semanticId) return false;
    const existing = sm.administration?.templateId;
    return !existing || !templateId || templateId === existing;
  });
}

export function attachTemplate(d: Draft, t: Guide, keep: DefinitionConflict[] = []) {
  if (includesTemplate(d.environment.submodels, t))
    throw new Error('This submodel is already present.');
  const conflicts = definitionConflicts(d, t);
  // An acknowledgement applies only to the exact pair the supplier saw.
  if (comparable(conflicts) !== comparable(keep))
    throw new Error(
      'This template conflicts with an existing concept description. The original was kept.'
    );
  const sub = instanceOf(t);
  const newCds = definitionsOf(t);
  const existing = d.environment.conceptDescriptions ?? [];
  const ids = new Set(existing.map((cd) => cd.id));
  if (newCds.length)
    d.environment.conceptDescriptions = existing.concat(newCds.filter((cd) => !ids.has(cd.id)));
  d.environment.submodels = [...(d.environment.submodels ?? []), sub];
  const shell = shellOf(d);
  if (!shell) d.environment.assetAdministrationShells = [makeShell(d.environment.submodels)];
  else shell.submodels = [...(shell.submodels ?? []), subRef(sub.id)];
}

function empty(label: string, environment: Environment, buyer: Buyer | null): Draft {
  return {
    id: crypto.randomUUID(),
    rev: 0,
    label,
    updated: Date.now(),
    environment,
    files: [],
    buyer,
    format: 'aasx-json',
    target: '3.1',
    citations: [],
    history: [],
  };
}
export function createDraft(
  template: Guide,
  label: string,
  kind: string,
  buyer: Buyer | null = null
) {
  const d = empty(label, {}, buyer);
  attachTemplate(d, template);
  shellOf(d)!.assetInformation.assetKind = kind;
  return d;
}

export function importDraft(opened: Opened, name: string) {
  const d = empty(name.replace(/\.[^.]+$/, ''), opened.environment, null);
  d.files = opened.files;
  d.origin = { ...opened.source, name };
  d.format = opened.source.format;
  d.target = opened.source.target;
  d.baseline = { name, sha256: opened.source.sha256, fields: snapshot(d), at: Date.now() };
  return d;
}

function walk(value: unknown, visit: (node: Record<string, unknown>) => void, skip?: Set<string>) {
  if (Array.isArray(value)) value.forEach((v) => walk(v, visit, skip));
  else if (value && typeof value === 'object') {
    const node = value as Record<string, unknown>;
    visit(node);
    for (const [k, v] of Object.entries(node)) if (!skip?.has(k)) walk(v, visit, skip);
  }
}

const globalMetadata = new Set([
  'conceptDescriptions',
  'semanticId',
  'semanticIdListElement',
  'supplementalSemanticIds',
  'referredSemanticId',
  'valueId',
  'embeddedDataSpecifications',
  'qualifiers',
]);

// Rewrite model links only. Global semantic keys must never follow local unit IDs.
export function changeId(d: Draft, part: 'asset' | 'shell' | number, value: string) {
  const s = shellOf(d);
  if (part === 'asset') {
    if (s) s.assetInformation.globalAssetId = value;
    return;
  }
  const subject = part === 'shell' ? s : d.environment.submodels?.[part];
  if (!subject) return;
  const old = subject.id;
  const ambiguous =
    part !== 'shell' && d.environment.submodels?.some((sm) => sm !== subject && sm.id === old);
  const kind = part === 'shell' ? 'AssetAdministrationShell' : 'Submodel';
  subject.id = value;
  // When the old ID was ambiguous, there is no safe way to infer the target of an arbitrary model link.
  // Leave them intact until the operator explicitly relinks the shell.
  if (ambiguous) return;
  walk(
    d.environment,
    (node) => {
      if (node.type === 'ModelReference' && Array.isArray(node.keys)) {
        const first = node.keys[0];
        if (first?.type === kind && first.value === old) first.value = value;
      }
    },
    globalMetadata
  );
}

export function duplicate(d: Draft, label: string, kind: string): Draft {
  const copy = structuredClone(d);
  copy.id = crypto.randomUUID();
  copy.rev = 0;
  copy.label = label;
  copy.updated = Date.now();
  copy.history = [];
  copy.citations = [];
  delete copy.baseline;
  delete copy.origin;
  delete copy.restoredFrom;
  delete copy.sourceRow;
  delete copy.importIssues;
  changeId(copy, 'shell', uuid());
  changeId(copy, 'asset', uuid());
  copy.environment.submodels?.forEach((_, i) => changeId(copy, i, uuid()));
  const shell = shellOf(copy);
  if (shell) {
    shell.assetInformation.assetKind = kind;
    // Alternative asset IDs describe the old unit. They must be reassigned explicitly.
    Reflect.deleteProperty(shell.assetInformation, 'specificAssetIds');
  }
  for (const key of [
    'SerialNumber',
    'UniqueProductIdentifier',
    'ProductBatchOrLotId',
    'DateOfManufacture',
  ]) {
    const el = lookup(nameplate(copy), key);
    if (el) {
      delete el.value;
      delete el.valueId;
    }
  }
  return copy;
}

export function partPath(value: string) {
  if (!value || /^[a-z][a-z0-9+.-]*:/i.test(value)) return value;
  try {
    return decodeURIComponent(value.startsWith('/') ? value : '/' + value);
  } catch {
    return value;
  }
}

function removeUnusedFiles(d: Draft, candidates: Set<string>) {
  if (!candidates.size) return;
  walk(d.environment, (obj) => {
    if (obj.modelType === 'File' && typeof obj.value === 'string')
      candidates.delete(partPath(obj.value));
    if (typeof obj.path === 'string') candidates.delete(partPath(obj.path));
  });
  d.files = d.files.filter((part) => part.role !== 'file' || !candidates.has(part.path));
}

export function putFile(
  d: Draft,
  el: Element,
  file?: FilePart,
  external?: { value: string; media: string }
) {
  const old = partPath(textOf(el));
  delete el.value;
  delete el.contentType;
  if (old) removeUnusedFiles(d, new Set([old]));
  if (file) {
    let path = file.path;
    let suffix = 1;
    while (
      d.files.some(
        (part) =>
          part.path.toLowerCase() === path.toLowerCase() &&
          (part.sha256 !== file.sha256 || part.path !== path)
      )
    ) {
      path = file.path.replace(/(\.[^.]+)$/, '-' + ++suffix + '$1');
      if (path === file.path) throw new Error('Choose a file with a filename extension.');
    }
    if (!d.files.some((part) => part.path === path)) {
      if (
        d.files.length >= 128 ||
        d.files.reduce((sum, p) => sum + p.size, 0) + file.size > 20 * 1024 * 1024
      )
        throw new Error('Use up to 128 attachments and 20 MiB in total.');
      d.files.push({ ...file, path });
    }
    el.value = path.split('/').map(encodeURIComponent).join('/');
    el.contentType = file.media;
  } else if (external?.value) {
    el.value = external.value;
    if (external.media) el.contentType = external.media;
  }
}

export function assureField(d: Draft, catalogue: Catalogue, key: string): Element {
  const sm = nameplate(d);
  const template = catalogue['02006'].environment.submodels![0];
  if (!sm) throw new Error('Add Digital Nameplate v4.0 first.');
  const expected = lookup(template, key);
  const entry = fields(template).find((f) => f.node === expected);
  if (!entry) throw new Error('Unknown nameplate field.');
  let parent: Element = sm;
  let source: Element = template;
  for (const index of entry.path) {
    const next = children(source)[index];
    const byId = next.idShort;
    const find = () =>
      source.modelType === 'SubmodelElementList'
        ? children(parent)[0]
        : children(parent).find((el) => el.idShort === byId);
    if (!find()) append(parent, next);
    const current = find();
    if (!current || current.modelType !== next.modelType)
      throw new Error(
        'This field differs from the nameplate template. Inspect its type in All fields.'
      );
    parent = current;
    source = next;
  }
  return parent;
}

export function currentCitations(d: Draft) {
  const sub = nameplate(d);
  return d.citations.filter((note) => {
    const [key, lang] = note.key.split('.');
    const el = lookup(sub, key);
    return !!el && note.value !== '' && textOf(el, lang) === note.value;
  });
}

export function snapshot(d: Draft) {
  const result: Record<string, string> = {};
  function flatten(value: unknown, path: string) {
    if (Array.isArray(value)) {
      value.forEach((v, i) => flatten(v, path + '[' + i + ']'));
      if (!value.length) result[path] = '[]';
    } else if (value && typeof value === 'object') {
      const record = value as Record<string, unknown>;
      const next = typeof record.idShort === 'string' ? path + ' · ' + record.idShort : path;
      for (const [key, val] of Object.entries(record)) flatten(val, next + '.' + key);
    } else result[path] = String(value);
  }
  flatten(d.environment, 'AAS');
  d.files.forEach((file) => {
    result['File · ' + file.path] = file.sha256 + ' · ' + file.media;
  });
  return result;
}

export function diff(a: Record<string, string>, b: Record<string, string>) {
  return [...new Set([...Object.keys(a), ...Object.keys(b)])]
    .filter((k) => a[k] !== b[k])
    .map((key) => ({ key, from: a[key], to: b[key] }));
}

export function titleFor(catalogue: Catalogue, sm?: Submodel) {
  const code = codeOf(catalogue, sm);
  return code ? catalogue[code].title : sm?.idShort || 'Submodel';
}
export function pin(catalogue: Catalogue, code: Code | undefined) {
  const item = code && catalogue[code];
  return item && 'environment' in item ? item.environment.submodels![0] : undefined;
}

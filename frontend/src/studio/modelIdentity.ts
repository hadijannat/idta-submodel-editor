import { walk } from './modelTree';
import type { Draft, Environment, Reference, Shell, Submodel } from './types';

export const uuid = () => 'urn:uuid:' + crypto.randomUUID();
export const shellOf = (d: Draft) => d.environment.assetAdministrationShells?.[0];
export const idsOf = (obj: Environment) =>
  [
    ...(obj.assetAdministrationShells ?? []).map((s) => s.id),
    ...(obj.assetAdministrationShells ?? []).map((s) => s.assetInformation.globalAssetId || ''),
    ...(obj.submodels ?? []).map((s) => s.id),
  ].filter(Boolean);
export const identities = (d: Draft) => idsOf(d.environment);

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

type LocalIds = Map<string, string | null>;

// Only a model reference's root identifies a local model. Later keys name
// elements in that model. Global metadata and external links are independent.
function rewriteLinks(d: Draft, shells: LocalIds, submodels: LocalIds) {
  walk(
    d.environment,
    (node) => {
      if (node.type !== 'ModelReference' || !Array.isArray(node.keys)) return;
      const first = node.keys[0];
      const ids =
        first?.type === 'Submodel'
          ? submodels
          : first?.type === 'AssetAdministrationShell'
            ? shells
            : undefined;
      const next = ids?.get(first.value);
      if (next != null) first.value = next;
    },
    globalMetadata
  );
}

export function changeId(d: Draft, part: 'asset' | 'shell' | number, value: string) {
  const s = shellOf(d);
  if (part === 'asset') {
    if (s) s.assetInformation.globalAssetId = value;
    return;
  }
  const models =
    part === 'shell' ? d.environment.assetAdministrationShells : d.environment.submodels;
  const subject = models?.[part === 'shell' ? 0 : part];
  if (!subject) return;
  const old = subject.id;
  const ambiguous = models?.some((model) => model !== subject && model.id === old);
  subject.id = value;
  // A repeated old ID cannot identify a target. Let the operator relink the shell.
  if (ambiguous) return;
  const changed = new Map([[old, value]]);
  if (part === 'shell') rewriteLinks(d, changed, new Map());
  else rewriteLinks(d, new Map(), changed);
}

// Record ambiguity across the original set. Sequential changes would make the
// last occurrence of a repeated ID look unique and redirect all its links.
export function regenerateIdentities(copy: Draft) {
  const shells: LocalIds = new Map();
  const submodels: LocalIds = new Map();
  const shell = shellOf(copy);
  if (shell) {
    const old = shell.id;
    shell.id = uuid();
    shell.assetInformation.globalAssetId = uuid();
    if (!copy.environment.assetAdministrationShells?.some((s) => s !== shell && s.id === old)) {
      shells.set(old, shell.id);
    }
  }
  for (const sm of copy.environment.submodels ?? []) {
    const old = sm.id;
    sm.id = uuid();
    submodels.set(old, submodels.has(old) ? null : sm.id);
  }
  rewriteLinks(copy, shells, submodels);
}

// Shell references form a multiset. The operator can relink them explicitly,
// and the order of the links need not match the order of the submodels.
export function linksMatch(shell: Shell, subs: Submodel[]) {
  const links = shell.submodels ?? [];
  if (links.length !== subs.length) return false;
  const counts = new Map<string, number>();
  for (const { id } of subs) counts.set(id, (counts.get(id) ?? 0) + 1);
  for (const link of links) {
    // A restored draft can hold an entry that is no reference at all.
    const keys = link?.keys;
    if (keys?.length !== 1 || keys[0]?.type !== 'Submodel') return false;
    const id = keys[0].value;
    const count = counts.get(id);
    if (!count) return false;
    counts.set(id, count - 1);
  }
  return true;
}

// SPDX-License-Identifier: MPL-2.0
import type { SubmodelFormData } from '../types/aas-elements';
import type { SubmodelUISchema } from '../types/ui-schema';

export type DraftMode = 'instance' | 'template';

/** Older servers may not declare a mode. Never infer one from a file name. */
export function draftMode(schema: SubmodelUISchema | null): DraftMode | undefined {
  if (schema?.kind !== 'Template' || typeof schema.instanceIdentity !== 'boolean') return undefined;
  return schema.instanceIdentity ? 'instance' : 'template';
}

/** Keep old, unmarked drafts readable unless the template would hide instance fields. */
export function modeMismatch(
  mode: DraftMode | undefined,
  saved: { exportMode?: DraftMode; data: SubmodelFormData } | null,
): boolean {
  if (!saved) return false;
  if (saved.exportMode !== undefined && saved.exportMode !== mode) return true;
  const metadata = saved.data?.metadata;
  return mode === 'template' && !!metadata && ['aasId', 'globalAssetId', 'assetKind']
    .some(field => Object.prototype.hasOwnProperty.call(metadata, field));
}

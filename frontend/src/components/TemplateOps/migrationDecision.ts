// SPDX-License-Identifier: MPL-2.0
/** The reviewer and decision reference stay in the browser. No action here can apply a draft. */
import type { FormDataMigrationResult } from '../../services/templateOpsApi';

export const outcomes = {
  retain: 'Keep on the current release',
  reenter: 'Re-enter in a separate draft',
  refer: 'Refer to the template owner',
} as const;

export type Outcome = keyof typeof outcomes;
export type DecisionScope = {
  template: string;
  sourceVersion: string;
  sourceStatus: string;
  targetVersion: string;
  targetStatus: string;
};

const sha = (value: unknown): value is string =>
  typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);
export const MAX_DECISION_BYTES = 2 * 1024 * 1024;
export const validReference = (text: unknown): text is string =>
  typeof text === 'string' && /^[A-Za-z0-9][A-Za-z0-9._/-]{2,63}$/.test(text);
const outcome = (value: unknown): value is Outcome =>
  typeof value === 'string' && Object.prototype.hasOwnProperty.call(outcomes, value);

export function heldPreview(scope: DecisionScope, draft: FormDataMigrationResult) {
  const review = draft.review;
  if (
    !scope.sourceVersion ||
    !scope.targetVersion ||
    draft.target_version !== scope.targetVersion ||
    draft.can_apply !== false ||
    draft.migrated_form_data !== null ||
    !sha(draft.source_sha256) ||
    !sha(draft.target_sha256) ||
    !review ||
    !sha(review.sha256) ||
    !review.groups.length ||
    !review.selected_file_sha256s.every(sha) ||
    !draft.warnings.length
  )
    return null;

  const known = new Set(draft.value_migrations.map((item) => item.original_path));
  const held = new Set(
    draft.value_migrations
      .filter((item) => item.migrated_path === null)
      .map((item) => item.original_path)
  );
  const warnings = new Set<number>();
  for (const group of review.groups) {
    if (!group.reason || !group.warning_indexes.length) return null;
    for (const path of group.paths) {
      if (!known.has(path)) return null;
      held.delete(path);
    }
    for (const i of group.warning_indexes) {
      if (!Number.isInteger(i) || i < 0 || i >= draft.warnings.length || warnings.has(i))
        return null;
      warnings.add(i);
    }
  }
  if (held.size || warnings.size !== draft.warnings.length) return null;
  return {
    ...scope,
    sourceSha256: draft.source_sha256,
    targetSha256: draft.target_sha256,
    previewSha256: review.sha256,
    selectedFileSha256s: review.selected_file_sha256s,
    groups: review.groups.map(({ reason, paths, warning_indexes }) => ({
      reason,
      paths,
      warningIndexes: warning_indexes,
    })),
  };
}

export type HeldPreview = NonNullable<ReturnType<typeof heldPreview>>;

function payload(preview: HeldPreview, reference: string, choices: string[], recordedAt: string) {
  if (
    !validReference(reference) ||
    choices.length !== preview.groups.length ||
    !Array.from(choices).every(outcome) ||
    !Number.isFinite(Date.parse(recordedAt)) ||
    new Date(recordedAt).toISOString() !== recordedAt
  )
    throw new Error('Review every group and enter a valid decision reference.');
  return {
    format: 'idta-classic-migration-decision-1',
    state: 'held',
    applied: false,
    recordedAt,
    reference,
    ...preview,
    decisions: choices.map((action, group) => ({ group, action })),
  };
}

async function digest(content: string) {
  if (!globalThis.crypto?.subtle) throw new Error('Open the editor over HTTPS or localhost.');
  const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(content));
  return Array.from(new Uint8Array(bytes), (x) => x.toString(16).padStart(2, '0')).join('');
}

export async function makeDecision(
  preview: HeldPreview,
  reference: string,
  choices: string[],
  recordedAt = new Date().toISOString()
) {
  const data = payload(preview, reference, choices, recordedAt);
  const bytes =
    JSON.stringify({ ...data, recordSha256: await digest(JSON.stringify(data)) }, null, 2) + '\n';
  if (new TextEncoder().encode(bytes).length > MAX_DECISION_BYTES) {
    throw new Error('This review is too large for a local record. Keep the migration report.');
  }
  return bytes;
}

export async function verifyDecision(preview: HeldPreview, text: string) {
  // Rebuild every field from the current preview. Require the exact, unedited
  // document to reject ambiguous duplicate keys and unrecognized fields.
  try {
    const file = JSON.parse(text);
    const choices: Outcome[] = file.decisions.map((item: { action: string }) => item.action);
    if (
      typeof file.recordedAt === 'string' &&
      text === (await makeDecision(preview, file.reference, choices, file.recordedAt))
    ) {
      return { reference: String(file.reference), recordedAt: file.recordedAt, choices };
    }
  } catch {
    // Don't echo untrusted report content.
  }
  throw new Error(
    'This record is damaged or belongs to a different preview. Select the original decision file.'
  );
}

import { download } from './downloads';
import { filename } from './fileData';
import { upload } from './api';
import { currentCitations } from './model';
import { fitsModel } from './modelSize';
import type { Draft, SourceCheck } from './types';

export function draftData(d: Draft) {
  if (!fitsModel(d.environment))
    throw new Error(
      'The model exceeds 6 MiB. Reduce inline data before saving a restorable backup.'
    );
  const {
    label,
    environment,
    files,
    buyer,
    format,
    target,
    example,
    sourceRow,
    citations,
    importIssues,
    history,
  } = d;
  const data = JSON.stringify({
    studioDraft: 1,
    label,
    environment,
    files,
    buyer,
    format,
    target,
    example,
    sourceRow,
    citations,
    importIssues,
    history,
  });
  if (new Blob([data]).size > 35 * 1024 * 1024)
    throw new Error('This draft exceeds 35 MiB. Reduce the attachments before saving a backup.');
  return data;
}

export async function saveDraft(d: Draft) {
  const data = draftData(d);
  return download(filename(d.label) + '.studio.json', data, 'application/json');
}

export async function restoreDraft(file: File, signal?: AbortSignal): Promise<Draft> {
  const { backupSha256, ...fields } = await upload(file, 'draft', undefined, signal);
  const draft: Draft = {
    ...fields,
    id: crypto.randomUUID(),
    rev: 0,
    updated: Date.now(),
    restoredFrom: { name: file.name, sha256: backupSha256 },
  };
  // A restored note is a user-provided record, never new or independently verified evidence.
  draft.citations = currentCitations(draft);
  return draft;
}

export async function matchesReceipt(file: File, source: SourceCheck): Promise<boolean> {
  if (!file.size || file.size > 2 * 1024 * 1024)
    throw new Error('Choose a Supplier Studio check report under 2 MiB.');
  let record;
  try {
    record = JSON.parse(await file.text())?.report;
  } catch {
    record = undefined;
  }
  if (
    record?.ready !== true ||
    record?.roundtrip !== true ||
    typeof record.sha256 !== 'string' ||
    !/^[a-f0-9]{64}$/.test(record.sha256) ||
    !Number.isSafeInteger(record.size) ||
    record.size < 1
  )
    throw new Error('Choose a delivery report saved after a successful review.');
  return record.sha256 === source.sha256 && record.size === source.size;
}

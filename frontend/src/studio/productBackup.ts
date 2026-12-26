// SPDX-License-Identifier: MPL-2.0
/** An account-bound set of ordinary Studio v1 drafts. No saved credentials or permissions. */
import { fitsModel } from './modelSize';
import { bytes } from './fileData';
import { hash } from './integrity';
import { authorizedHeaders, can, storageName } from './webSession';
import type { Draft } from './types';

const limit = 35 * 1024 * 1024;
const maxProducts = 100;
const sha = /^[a-f0-9]{64}$/;
const uuid = /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/;
const utf8 = new TextEncoder();
const digest = (text: string) => hash(utf8.encode(text));
const fingerprint = (nonce: string) =>
  digest(JSON.stringify(['studioProducts', 1, nonce, storageName()]));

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
  if (new Blob([data]).size > limit)
    throw new Error('This draft exceeds 35 MiB. Reduce the attachments before saving a backup.');
  return data;
}

export type BackupIssue = 'size' | 'shape' | 'changed' | 'owner' | 'files' | 'validation' | 'saved';
export class ProductBackupError extends Error {
  constructor(
    readonly issue: BackupIssue,
    readonly row?: number
  ) {
    super('Product backup check failed.');
  }
}
function requireCheck(ok: unknown, issue: BackupIssue, row?: number): asserts ok {
  if (!ok) throw new ProductBackupError(issue, row);
}

export function checkAuthor() {
  requireCheck(can('author'), 'owner');
  // Also checks token expiry in the managed build. These headers are never saved.
  authorizedHeaders();
}

function active(signal: AbortSignal) {
  if (signal.aborted) throw new DOMException('Cancelled', 'AbortError');
  checkAuthor();
}

function exactKeys(value: unknown, keys: string[]): value is Record<string, unknown> {
  return (
    !!value &&
    typeof value === 'object' &&
    !Array.isArray(value) &&
    Object.keys(value).length === keys.length &&
    keys.every((key) => Object.prototype.hasOwnProperty.call(value, key))
  );
}

async function checkFiles(draft: Draft, row: number) {
  for (const part of draft.files) {
    let checked = false;
    try {
      const file = bytes(part.data);
      checked = file.length === part.size && (await hash(file)) === part.sha256;
    } catch {
      // Report only a position. Avoid including private names or file contents.
    }
    requireCheck(checked, 'files', row);
  }
}

export interface ProductSnapshot {
  document: Blob;
  sha256: string;
  count: number;
  files: number;
  activity: number;
}

/** Record the byte count while building the file, before materialising a large string. */
export async function makeSnapshot(drafts: Draft[], signal: AbortSignal): Promise<ProductSnapshot> {
  active(signal);
  requireCheck(drafts.length > 0 && drafts.length <= maxProducts, 'size');
  const nonce = crypto.randomUUID();
  const owner = await fingerprint(nonce);
  const items = [];
  let size = 0;
  let files = 0;
  let activity = 0;
  for (const [index, draft] of drafts.entries()) {
    active(signal);
    const data = draftData(draft);
    const item = { data, sha256: await digest(data) };
    size += new Blob([JSON.stringify(item)]).size;
    requireCheck(size <= limit, 'size');
    await checkFiles(draft, index + 1);
    items.push(item);
    files += draft.files.length;
    activity += draft.history.length;
  }
  const document = new Blob([JSON.stringify({ studioProducts: 1, nonce, owner, items })], {
    type: 'application/json',
  });
  requireCheck(document.size <= limit, 'size');
  const sha256 = await hash(new Uint8Array(await document.arrayBuffer()));
  active(signal);
  return { document, sha256, count: items.length, files, activity };
}

// Preserve the original value types and list order. Object member order can vary between codecs.
function same(left: unknown, right: unknown): boolean {
  if (left === right) return true;
  if (
    !left ||
    !right ||
    typeof left !== 'object' ||
    typeof right !== 'object' ||
    Array.isArray(left) !== Array.isArray(right)
  )
    return false;
  const keys = Object.keys(left);
  return exactKeys(right, keys)
    ? keys.every((key) => same((left as Record<string, unknown>)[key], right[key]))
    : Array.isArray(left) &&
        Array.isArray(right) &&
        left.length === right.length &&
        left.every((item, index) => same(item, right[index]));
}

function readSet(bytes: Uint8Array<ArrayBuffer>) {
  try {
    const source = new TextDecoder('utf-8', { fatal: true }).decode(bytes);
    const set = JSON.parse(source);
    // Exactly the framing written above. Reject duplicate keys and unknown formats.
    requireCheck(
      JSON.stringify(set) === source &&
        exactKeys(set, ['studioProducts', 'nonce', 'owner', 'items']) &&
        set.studioProducts === 1 &&
        typeof set.nonce === 'string' &&
        uuid.test(set.nonce) &&
        typeof set.owner === 'string' &&
        sha.test(set.owner) &&
        Array.isArray(set.items) &&
        set.items.length > 0 &&
        set.items.length <= maxProducts,
      'shape'
    );
    return { nonce: set.nonce, owner: set.owner, items: set.items as unknown[] };
  } catch {
    throw new ProductBackupError('shape');
  }
}

function verifiedDraft(source: string, restored: Draft) {
  const submitted = JSON.parse(source);
  const returned = JSON.parse(draftData(restored));
  // These are the only intentional changes on v1 restore. Source notes come
  // from the file and cannot be mistaken for fresh evidence.
  submitted.example ??= false;
  returned.example ??= false;
  for (const citation of submitted.citations) citation.restored = true;
  return same(submitted, returned);
}

export async function checkSnapshot(
  selected: File,
  expected: string,
  signal: AbortSignal,
  progress: (done: number, total: number) => void,
  restoreDraft: (file: File, signal: AbortSignal) => Promise<Draft>
): Promise<Draft[]> {
  active(signal);
  requireCheck(selected.size > 0 && selected.size <= limit, 'size');
  requireCheck(sha.test(expected), 'changed');
  const content = new Uint8Array(await selected.arrayBuffer());
  requireCheck(content.length === selected.size && (await hash(content)) === expected, 'changed');
  const set = readSet(content);
  requireCheck(set.owner === (await fingerprint(set.nonce)), 'owner');

  // Do not upload even the first draft if any item is damaged or belongs to
  // a different workspace. The service receives standard one-product files.
  const entries = [];
  for (const [index, item] of set.items.entries()) {
    active(signal);
    requireCheck(
      exactKeys(item, ['data', 'sha256']) &&
        typeof item.data === 'string' &&
        typeof item.sha256 === 'string' &&
        sha.test(item.sha256) &&
        item.sha256 === (await digest(item.data)),
      'changed',
      index + 1
    );
    entries.push({ data: item.data, sha256: item.sha256 });
  }
  const products: Draft[] = [];
  const time = Date.now();
  progress(0, entries.length);
  for (const [index, item] of entries.entries()) {
    active(signal);
    const row = index + 1;
    const file = new File([item.data], 'product-' + row + '.studio.json', {
      type: 'application/json',
    });
    try {
      const product = await restoreDraft(file, signal);
      active(signal);
      requireCheck(product.restoredFrom?.sha256 === item.sha256, 'changed', row);
      requireCheck(verifiedDraft(item.data, product), 'validation', row);
      await checkFiles(product, row);
      // A fresh revision sequence for each local record. Retain every existing
      // activity entry, including the oldest entry in a full 150-item history.
      products.push({ ...product, rev: 1, updated: time - index });
    } catch (error) {
      if (signal.aborted || error instanceof ProductBackupError) throw error;
      throw new ProductBackupError('validation', row);
    }
    progress(row, entries.length);
  }
  active(signal);
  return products;
}

// SPDX-License-Identifier: MPL-2.0
/** Hold file handles outside the form, browser drafts, revisions and integration payloads. */
import { createContext, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { UseFormReturn } from 'react-hook-form';
import type { SubmodelFormData } from '../types/aas-elements';
import type { SubmodelUISchema } from '../types/ui-schema';
import type { CheckedAttachment } from '../services/templateOpsApi';
import { newInstanceId } from '../utils/instance-id';
import { useFileReferenceReview, type FileSource } from './useFileReferenceReview';

export const MTP_PART = '/aasx/mtp/package.mtp';

const MIB = 1024 * 1024;
const types: Record<string, string[]> = {
  png: ['image/png'],
  jpg: ['image/jpeg'],
  jpeg: ['image/jpeg'],
  pdf: ['application/pdf'],
  txt: ['text/plain'],
  csv: ['text/csv', 'text/plain'],
  json: ['application/json'],
  xml: ['application/xml', 'text/xml'],
  aml: ['model/vnd.automationml+xml', 'application/xml', 'text/xml', 'text/plain'],
};
export const attachmentTypes = Object.keys(types).map(ext => '.' + ext).join(',');

interface Selection {
  file: File;
  path: string;
  contentType: string;
  source: boolean;
}

interface Target {
  path?: string;
  contentType?: string;
  /** A missing source part, possibly outside the submodel being edited. */
  source?: boolean;
}

function extension(name: string) {
  return /\.([a-z0-9]+)$/i.exec(name)?.[1].toLowerCase() ?? '';
}

function allowedTypes(ext: string) {
  return Object.prototype.hasOwnProperty.call(types, ext) ? types[ext] : undefined;
}

function safePath(path: string) {
  return path.length <= 512 && path.startsWith('/') &&
    path.slice(1).split('/').every(part =>
      /^[a-z0-9_~-][a-z0-9_.~-]{0,159}$/i.test(part) &&
      !part.endsWith('.') && part.toLowerCase() !== '_rels'
    ) && !/^\/aasx\/data\.(json|xml)$/i.test(path);
}

type FileIssue = NonNullable<SubmodelUISchema['fileIssues']>[number];

/** Respect the server's checks, including aliases. A saved schema may predate them. */
export function sourceFileChoice(issue: FileIssue, existing: string[]):
  | { block: NonNullable<FileIssue['uploadBlock']> }
  | { accept: string } {
  const { path, expectedTypes, uploadBlock } = issue;
  if (uploadBlock) return { block: uploadBlock };
  if (!safePath(path)) return { block: 'path' };
  if (existing.some(p => p.toLowerCase() === path.toLowerCase())) return { block: 'alias' };
  if (expectedTypes.length > 1) return { block: 'conflict' };
  if (path === MTP_PART && issue.referenceCount === 2 && expectedTypes[0] === 'application/mtp') {
    return { accept: '.mtp' };
  }
  const ext = extension(path);
  const supported = allowedTypes(ext);
  if (!supported) return { block: 'extension' };
  if (expectedTypes.length && !supported.includes(expectedTypes[0])) return { block: 'media' };
  return { accept: ext === 'jpg' || ext === 'jpeg' ? '.jpg,.jpeg' : '.' + ext };
}

export function selectPart(file: File, target: Target, existing: string[]): Selection {
  if (!file.size || file.size > 8 * MIB) throw new Error('Choose a non-empty file up to 8 MiB.');
  const ext = extension(file.name);
  const embedded = ext === 'mtp' && target.source && target.path === MTP_PART
    && target.contentType === 'application/mtp';
  const supported = embedded ? ['application/mtp'] : allowedTypes(ext);
  if (!embedded && target.path === MTP_PART && target.contentType === 'application/mtp') {
    throw new Error('Select the reviewed .mtp through Check current references.');
  }
  if (!supported) throw new Error('Choose a PNG, JPEG, PDF, TXT, CSV, JSON, XML or AML file.');
  const contentType = target.contentType && supported.includes(target.contentType)
    ? target.contentType : supported[0];
  const sameFormat = (suffix: string) => suffix === ext
    || (['jpg', 'jpeg'].includes(ext) && ['jpg', 'jpeg'].includes(suffix));
  const reuse = target.path && safePath(target.path) && sameFormat(extension(target.path)) &&
    (!target.contentType || target.contentType === contentType) &&
    !existing.some(p => p.toLowerCase() === target.path?.toLowerCase());
  if (target.source && !reuse) {
    throw new Error('Choose a file matching this path and type, or correct the source reference.');
  }
  // No local file name goes into the draft, a shared form or a generated path.
  const path = reuse && target.path ? target.path
    : '/aasx/files/attachment-' + newInstanceId().slice(9) + '.' + ext;
  return { file, path, contentType, source: !!target.source };
}

async function fingerprint({ file, path, contentType }: Selection) {
  if (!globalThis.crypto?.subtle) {
    throw new Error('Use HTTPS or localhost to check attachment digests.');
  }
  const bytes = new Uint8Array(await file.arrayBuffer());
  if (bytes.length !== file.size || bytes.length > 8 * MIB) {
    throw new Error('The selected file changed. Select it again.');
  }
  const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
  const sha256 = Array.from(hash, byte => byte.toString(16).padStart(2, '0')).join('');
  return { path, contentType, sha256, bytes };
}

async function encode(item: Selection) {
  const { path, contentType, sha256, bytes } = await fingerprint(item);
  // Chunks divisible by three have no intermediate base64 padding.
  const blocks = [];
  for (let n = 0; n < bytes.length; n += 24576) {
    blocks.push(btoa(String.fromCharCode(...bytes.subarray(n, n + 24576))));
  }
  return { path, contentType, sha256, dataBase64: blocks.join('') };
}

/** A deleted occurrence must release its file. A reorder keeps the reference. */
/** Treat another occurrence as occupied, including an alias added in this draft. */
function hasOtherUse(path: string, values: unknown, issues: FileIssue[]) {
  const lower = path.toLowerCase();
  if (issues.some(issue => issue.path.toLowerCase() === lower && (
    issue.path !== path || !issue.fromEditedSubmodel || issue.referenceCount !== 1 || issue.uploadBlock
  ))) return true;
  let found = false;
  function visit(item: unknown): boolean {
    if (!item || typeof item !== 'object') return false;
    for (const [key, value] of Object.entries(item)) {
      if (key === 'value' && typeof value === 'string' && value.toLowerCase() === lower) {
        if (found || value !== path) return true;
        found = true;
      } else if (typeof value === 'object' && visit(value)) return true;
    }
    return false;
  }
  return visit(values);
}

function referencedPaths(data: unknown, found = new Set<string>()) {
  if (data && typeof data === 'object') {
    for (const [key, value] of Object.entries(data)) {
      if (key === 'value' && typeof value === 'string') found.add(value);
      else if (typeof value === 'object') referencedPaths(value, found);
    }
  }
  return found;
}

export function usePackageFiles(
  form: UseFormReturn<SubmodelFormData>,
  schema: SubmodelUISchema | null,
  source: FileSource & { draftActivation?: number } = {},
  onSelectionChange?: () => void
) {
  const review = useFileReferenceReview(form, schema, source);
  const [files, setFiles] = useState<Selection[]>([]);
  const active = useRef<Selection[]>([]);
  // Carry handles across exactly one verified, explicit release switch.
  const transfer = useRef<{ target: SubmodelUISchema; files: Selection[] } | null>(null);
  const update = useCallback((next: Selection[]) => {
    active.current = next;
    // A prepared download can finish before React renders the new selection.
    onSelectionChange?.();
    setFiles(next);
  }, [onSelectionChange]);
  const clear = useCallback(() => {
    if (active.current.length) update([]);
  }, [update]);
  const remove = useCallback((path: string) => {
    update(active.current.filter(item => item.path !== path));
  }, [update]);
  const propose = useCallback((file: File, target: Target) => {
    const existing = schema?.supplementaryFiles ?? [];
    const occupied = !target.source && target.path && safePath(target.path)
      && hasOtherUse(target.path, form.getValues('elements'), schema?.fileIssues ?? [])
      ? [...existing, target.path] : existing;
    const next = selectPart(file, target, occupied);
    const previous = active.current;
    if (previous.some(item => item.path.toLowerCase() === next.path.toLowerCase())) {
      throw new Error('This path already has a file. Remove it before selecting a replacement.');
    }
    const size = previous.reduce((total, item) => total + item.file.size, file.size);
    if (size > 20 * MIB || previous.length >= 256) {
      throw new Error('Keep selected files within 20 MiB and 256 items.');
    }
    // The reviewed name can be generated. Preserve that exact path until commit.
    // A changed selection invalidates the capacity and collision checks above.
    return {
      path: next.path,
      contentType: next.contentType,
      attach() {
        if (previous !== active.current) {
          throw new Error('The selected files changed. Choose the file again.');
        }
        update([...previous, next]);
        return next;
      },
    };
  }, [schema, form, update]);
  const stage = useCallback((file: File, target: Target) => (
    propose(file, target).attach()
  ), [propose]);

  useEffect(() => {
    const pending = transfer.current;
    transfer.current = null;
    if (!pending || pending.target !== schema || pending.files !== active.current) clear();
    const subscription = form.watch(values => {
      if (!active.current.length) return;
      const used = referencedPaths(values.elements);
      const next = active.current.filter(item => item.source || used.has(item.path));
      if (next.length !== active.current.length) update(next);
    });
    return () => subscription.unsubscribe();
  }, [form, schema, source.draftActivation, clear, update]);

  const selectedParts = useCallback(async () => {
    const snapshot = active.current;
    const attachments = [];
    for (const item of snapshot) {
      attachments.push(await encode(item));
      if (active.current !== snapshot) throw new Error('Attachments changed. Check the package again.');
    }
    return attachments;
  }, []);
  const prepare = useCallback(async (data: SubmodelFormData) => {
    const attachments = await selectedParts();
    return attachments.length ? { ...data, attachments } : data;
  }, [selectedParts]);

  const verifyTransfer = useCallback(async (expected: CheckedAttachment[]) => {
    const snapshot = active.current;
    function changed(): never {
      throw new Error('Attachments changed. Compute a new migration preview.');
    }
    if (expected.length !== snapshot.length) changed();
    for (const [index, item] of snapshot.entries()) {
      const match = expected[index];
      const { path, contentType, sha256 } = await fingerprint(item);
      if (path !== match.path || contentType !== match.contentType || sha256 !== match.sha256) changed();
    }
    // Guard every asynchronous step including the last local revision save.
    return (target?: SubmodelUISchema) => {
      if (active.current !== snapshot) changed();
      if (target && snapshot.length) transfer.current = { target, files: snapshot };
    };
  }, []);
  return useMemo(() => ({ files, clear, remove, propose, stage, prepare, selectedParts, verifyTransfer, review }),
    [files, clear, remove, propose, stage, prepare, selectedParts, verifyTransfer, review]);
}

export type PackageFiles = ReturnType<typeof usePackageFiles>;
export const PackageFilesContext = createContext<PackageFiles | null>(null);

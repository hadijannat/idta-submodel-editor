// SPDX-License-Identifier: MPL-2.0
/** Hold file handles outside the form, browser drafts, revisions and integration payloads. */
import { createContext, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { UseFormReturn } from 'react-hook-form';
import type { SubmodelFormData } from '../types/aas-elements';
import type { SubmodelUISchema } from '../types/ui-schema';
import type { CheckedAttachment } from '../services/templateOpsApi';
import { newInstanceId } from '../utils/instance-id';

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

function pathMatches(path: string, media: string) {
  return path.length <= 512 && path.startsWith('/') &&
    path.slice(1).split('/').every(part =>
      /^[a-z0-9_~-][a-z0-9_.~-]{0,159}$/i.test(part) &&
      !part.endsWith('.') && part.toLowerCase() !== '_rels'
    ) && !/^\/aasx\/data\.(json|xml)$/i.test(path) &&
    types[extension(path)]?.includes(media);
}

export function selectPart(file: File, target: Target, existing: string[]): Selection {
  if (!file.size || file.size > 8 * MIB) throw new Error('Choose a non-empty file up to 8 MiB.');
  const ext = extension(file.name);
  const supported = Object.prototype.hasOwnProperty.call(types, ext) ? types[ext] : undefined;
  if (!supported) throw new Error('Choose a PNG, JPEG, PDF, TXT, CSV, JSON, XML or AML file.');
  const contentType = target.contentType && supported.includes(target.contentType)
    ? target.contentType : supported[0];
  const reuse = target.path && pathMatches(target.path, contentType) &&
    !existing.some(p => p.toLowerCase() === target.path?.toLowerCase());
  if (target.source && (!reuse || (target.contentType && target.contentType !== contentType))) {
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
function referencedPaths(data: unknown, found = new Set<string>()) {
  if (data && typeof data === 'object') {
    for (const [key, value] of Object.entries(data)) {
      if (key === 'value' && typeof value === 'string') found.add(value);
      else if (typeof value === 'object') referencedPaths(value, found);
    }
  }
  return found;
}

export function usePackageFiles(form: UseFormReturn<SubmodelFormData>, schema: SubmodelUISchema | null) {
  const [files, setFiles] = useState<Selection[]>([]);
  const active = useRef<Selection[]>([]);
  // Carry handles across exactly one verified, explicit release switch.
  const transfer = useRef<{ target: SubmodelUISchema; files: Selection[] } | null>(null);
  const update = useCallback((next: Selection[]) => {
    active.current = next;
    setFiles(next);
  }, []);
  const clear = useCallback(() => {
    if (active.current.length) update([]);
  }, [update]);
  const remove = useCallback((path: string) => {
    update(active.current.filter(item => item.path !== path));
  }, [update]);
  const stage = useCallback((file: File, target: Target) => {
    const next = selectPart(file, target, schema?.supplementaryFiles ?? []);
    const previous = active.current;
    if (previous.some(item => item.path.toLowerCase() === next.path.toLowerCase())) {
      throw new Error('This path already has a file. Remove it before selecting a replacement.');
    }
    const size = previous.reduce((total, item) => total + item.file.size, file.size);
    if (size > 20 * MIB || previous.length >= 256) {
      throw new Error('Keep selected files within 20 MiB and 256 items.');
    }
    update([...previous, next]);
    return next;
  }, [schema, update]);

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
  }, [form, schema, clear, update]);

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
  return useMemo(() => ({ files, clear, remove, stage, prepare, selectedParts, verifyTransfer }),
    [files, clear, remove, stage, prepare, selectedParts, verifyTransfer]);
}

export type PackageFiles = ReturnType<typeof usePackageFiles>;
export const PackageFilesContext = createContext<PackageFiles | null>(null);

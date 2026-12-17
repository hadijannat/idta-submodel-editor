import { children, setChildren, textOf, walk } from './modelTree';
import type { Draft, Element, FilePart } from './types';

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

// Resolve only package-local names here. The server independently checks
// archive safety, external URLs, the bytes and the complete part inventory.
export function localFileProblem(el: Element, files: FilePart[]) {
  const value = textOf(el);
  if (!value || /^[a-z][a-z0-9+.-]*:/i.test(value)) return;
  const path = partPath(value);
  if (
    !path.startsWith('/') ||
    /%(2f|5c)/i.test(value) ||
    /[\\:?#%\x7f]/.test(path) ||
    path
      .slice(1)
      .split('/')
      .some((part) => !part || part === '.' || part === '..') ||
    Array.from(path).length > 512
  )
    return 'The package path is not a valid local reference.';
  for (const char of path)
    if (char.charCodeAt(0) < 32) return 'The package path is not a valid local reference.';
  const part = files.find((f) => f.role !== 'metadata' && f.path === path);
  if (!part) return 'Select the missing file ' + path.split('/').pop() + '.';
  if (el.contentType && el.contentType.toLowerCase() !== part.media.toLowerCase())
    return 'The media type differs from the attached file.';
}

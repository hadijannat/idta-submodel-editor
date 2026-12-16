import type { Environment } from './types';

// The model inside a backup has the same 6 MiB compact UTF-8 limit as
// package review. Inline Base64 counts toward it. Supplementary files do not.
export const modelLimit = 6 * 1024 * 1024;
export function modelBytes(environment: Environment) {
  return new TextEncoder().encode(JSON.stringify(environment)).byteLength;
}
export function fitsModel(environment: Environment, previous?: Environment) {
  const next = JSON.stringify(environment);
  if (next.length <= modelLimit / 3) return true; // At most three UTF-8 bytes per UTF-16 code unit.
  const bytes = new TextEncoder().encode(next).byteLength;
  // Let an existing oversized draft shrink in more than one edit.
  return bytes <= modelLimit || (!!previous && bytes < modelBytes(previous));
}

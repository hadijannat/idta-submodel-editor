import { columns } from './catalogue';
import type { Mapping, Sheet } from './types';

// At most 60 headings of 4,000 code points. A JSON escape takes up to
// six bytes, with room for the name, mapping keys and indentation.
const mappingByteLimit = 60 * 4000 * 6 + 16 * 1024;

export async function readMapping(file: File, sheet: Sheet, signal: AbortSignal) {
  signal.throwIfAborted();
  if (file.size > mappingByteLimit) throw new Error();
  const text = await file.text();
  signal.throwIfAborted();
  const m = JSON.parse(text);
  if (
    !m ||
    typeof m.name !== 'string' ||
    !m.mapping ||
    typeof m.mapping !== 'object' ||
    Array.isArray(m.mapping) ||
    !m.columns ||
    JSON.stringify(m.columns) !== JSON.stringify(sheet.columns) ||
    !Object.entries(m.mapping).every(
      ([key, v]) =>
        columns.some((col) => col[0] === key) &&
        typeof v === 'number' &&
        Number.isInteger(v) &&
        v >= 0 &&
        v < sheet.columns.length
    )
  )
    throw new Error();
  return { name: m.name.slice(0, 100) as string, mapping: m.mapping as Mapping };
}

import { attachment, upload, type Separator } from './api';
import { exampleFile } from './http';
import type { FilePart, Sheet } from './types';

type Text = (en: string, de: string) => string;

export async function readSheet(
  file: File,
  separator?: Separator,
  signal?: AbortSignal
): Promise<Sheet> {
  const data = await upload(file, 'source', separator, signal);
  if (
    !('columns' in data) ||
    !Array.isArray(data.columns) ||
    !data.columns.length ||
    !data.columns.every((value) => typeof value === 'string') ||
    !Array.isArray(data.rows) ||
    !data.rows.length ||
    !data.rows.every(
      (row) =>
        Array.isArray(row) &&
        row.length === data.columns.length &&
        row.every((cell) => typeof cell === 'string')
    )
  )
    throw new Error('Choose a CSV or XLSX spreadsheet.');
  return data;
}

export async function exampleParts(signal?: AbortSignal) {
  return Promise.all(
    ['company-logo.svg', 'test-marking.svg'].map(async (name) =>
      attachment(await exampleFile(name, signal), signal)
    )
  );
}

export async function stageAttachments(
  files: FilePart[],
  items: File[],
  signal: AbortSignal,
  t: Text
) {
  if (items.length > 30)
    throw new Error(t('Choose up to 30 files at once.', 'Höchstens 30 Dateien auf einmal.'));
  // Charge shared files once when staging. A batch charges each transmitted copy.
  const encoded =
    files.reduce((total, f) => total + f.data.length, 0) +
    items.reduce((total, f) => total + 4 * Math.ceil(f.size / 3), 0);
  if (encoded > 36 * 1024 * 1024) {
    throw new Error(
      t(
        'These files exceed the 36 MiB import limit. Import smaller groups of files.',
        'Diese Dateien überschreiten das Importlimit von 36 MiB. Kleinere Dateigruppen importieren.'
      )
    );
  }
  const combined = [...files];
  const paths = new Set(files.map((f) => f.path.toLowerCase()));
  for (const file of items) {
    signal.throwIfAborted();
    const part = await attachment(file, signal);
    const path = part.path.toLowerCase();
    if (paths.has(path))
      throw new Error(
        t(
          'Two files share a name. Remove the previous file first.',
          'Doppelter Dateiname. Vorherige Datei entfernen.'
        )
      );
    paths.add(path);
    combined.push(part);
  }
  signal.throwIfAborted();
  return combined;
}

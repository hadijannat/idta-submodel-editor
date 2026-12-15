import { useRef, useState } from 'react';
import { matchSources } from './api';
import type { LibraryRow, TemplateSource } from './libraryIndex';
import { useText } from './locale';

type Located = TemplateSource & { row: LibraryRow };

export function useFileCheck<T extends TemplateSource>() {
  const t = useText();
  const request = useRef(0);
  const [result, setResult] = useState<T[] | 'busy' | 'error'>();
  function clear() {
    request.current++;
    setResult(undefined);
  }
  async function check(file: File, sources: T[]) {
    const id = ++request.current;
    setResult('busy');
    try {
      const matches = await matchSources(file, sources);
      if (request.current === id) setResult(matches);
    } catch {
      if (request.current === id) setResult('error');
    }
  }
  const busy = result === 'busy';
  const message = busy
    ? t('Checking…', 'Prüfung läuft…')
    : result === 'error'
      ? t(
          'Could not check this file. Use HTTPS or localhost.',
          'Dateiprüfung fehlgeschlagen. HTTPS oder localhost verwenden.'
        )
      : '';
  return { check, clear, busy, message, matches: Array.isArray(result) ? result : undefined };
}

export function useFileLookup(index: LibraryRow[][]) {
  const { check, ...state } = useFileCheck<Located>();
  function identify([file]: File[]) {
    if (!file) return;
    const sources = index.flatMap((group) =>
      group.flatMap((row) => row.release.files.map((source) => ({ ...source, row })))
    );
    return check(file, sources);
  }
  return { ...state, identify };
}

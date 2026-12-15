import { useLayoutEffect, useRef } from 'react';
import { identifier, type LibraryRow, type TemplateSource } from './libraryIndex';
import { useText } from './locale';
import { FilePicker } from './ui';
import { useFileCheck, type useFileLookup } from './useFileLookup';

export function FileMatches({
  lookup,
  onOpen,
}: {
  lookup: ReturnType<typeof useFileLookup>;
  onOpen: (row: LibraryRow, button: HTMLButtonElement) => void;
}) {
  const t = useText();
  const { message, matches, clear } = lookup;
  const visible = Boolean(message || matches);
  const restorePicker = useRef(false);
  useLayoutEffect(() => {
    // Clearing an in-flight check enables the picker in this commit.
    if (!visible && restorePicker.current) {
      restorePicker.current = false;
      document.getElementById('identify-template')?.focus();
    }
  }, [visible]);
  if (!visible) return null;
  return (
    <div className="libraryIdentified">
      <div className="librarySwitch">
        <strong role="status">
          {message ||
            (matches?.length
              ? t('Exact matches across all releases', 'Exakte Treffer in allen Versionen') +
                ' · ' +
                matches.length
              : t('No exact match in the catalogue.', 'Keine exakte Übereinstimmung im Katalog.'))}
        </strong>
        <button
          type="button"
          className="textButton"
          onClick={() => {
            restorePicker.current = true;
            clear();
          }}
        >
          {t('Clear result', 'Ergebnis löschen')}
        </button>
      </div>
      {matches?.map(({ row, name, sample }, i) => (
        <button
          key={row.release.path + '/' + name}
          type="button"
          className="textButton"
          id={'matched-' + i}
          onClick={(event) => onOpen(row, event.currentTarget)}
        >
          {identifier(row.entry.number)} · v{row.release.version}
          {row.entry.status === 'deprecated' && t(' · Deprecated', ' · Abgekündigt')}
          {sample && t(' · Sample', ' · Beispiel')} · {name}
        </button>
      ))}
      <small>
        {t(
          'SHA-256 compared on this device. Identical files can have different names.',
          'SHA-256-Vergleich auf diesem Gerät. Identische Dateien können verschiedene Namen haben.'
        )}
      </small>
    </div>
  );
}

export function CheckOriginal({ files }: { files: TemplateSource[] }) {
  const t = useText();
  const { check, busy, message, matches } = useFileCheck<TemplateSource>();
  return (
    <div className="libraryVerify">
      <FilePicker
        label={t('Check a local file', 'Lokale Datei prüfen')}
        accept=".json,.aasx"
        onFiles={([file]) => file && check(file, files)}
        disabled={busy}
        icon="check"
      />
      <small>
        {t(
          'Compares SHA-256 on this device. No upload.',
          'SHA-256-Vergleich auf diesem Gerät. Kein Upload.'
        )}
      </small>
      <div role="status">
        {message ||
          (matches &&
            (matches.length
              ? t('Exact SHA-256 match', 'SHA-256 stimmt überein') +
                ' · ' +
                matches.map((f) => f.name).join(' · ')
              : t(
                  'No exact match for this release. Check the version and whether the file was changed.',
                  'Keine Übereinstimmung für diese Version. Version und mögliche Änderungen an der Datei prüfen.'
                )))}
      </div>
    </div>
  );
}

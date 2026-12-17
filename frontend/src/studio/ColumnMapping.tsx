import { columns, guess } from './catalogue';
import { saveJson } from './downloads';
import { useText } from './locale';
import { FilePicker, Icon } from './ui';
import type { Mapping, Preferences, Sheet } from './types';

interface Props {
  sheet: Sheet;
  mappings: Preferences['mappings'];
  busy: boolean;
  mapping: Mapping;
  setMapping: (value: Mapping) => void;
  mapName: string;
  setMapName: (name: string) => void;
  keep: boolean;
  setKeep: (keep: boolean) => void;
  loadMapping: (file: File) => void;
}

export function ColumnMapping({
  sheet,
  mappings,
  busy,
  mapping,
  setMapping,
  mapName,
  setMapName,
  keep,
  setKeep,
  loadMapping,
}: Props) {
  const t = useText();
  return (
    <>
      <div className="row wrap gap-sm">
        <label className="field flex">
          <span>{t('Column mapping', 'Spaltenzuordnung')}</span>
          <select
            disabled={busy}
            aria-label={t('Saved mapping', 'Gespeicherte Zuordnung')}
            value={mappings.findIndex(
              (m) =>
                JSON.stringify(m.columns) === JSON.stringify(sheet.columns) &&
                JSON.stringify(m.mapping) === JSON.stringify(mapping)
            )}
            onChange={(e) => {
              const item = mappings[Number(e.target.value)];
              setMapping(item?.mapping ?? guess(sheet.columns));
              if (item) setMapName(item.name);
            }}
          >
            <option value="-1">{t('Suggested or edited', 'Vorgeschlagen oder bearbeitet')}</option>
            {mappings.map((m, i) => (
              <option
                value={i}
                key={i}
                disabled={JSON.stringify(m.columns) !== JSON.stringify(sheet.columns)}
              >
                {m.name}
              </option>
            ))}
          </select>
        </label>
        <FilePicker
          disabled={busy}
          label={t('Load mapping', 'Zuordnung laden')}
          accept=".json"
          onFiles={(f) => void loadMapping(f[0])}
        />
        <button
          className="button light"
          disabled={busy}
          onClick={() =>
            saveJson('nameplate-mapping.json', {
              name: mapName,
              columns: sheet.columns,
              mapping,
            })
          }
        >
          <Icon name="download" size={16} />
          {t('Save JSON', 'JSON speichern')}
        </button>
      </div>
      <div
        className="scrollList bordered mappingTable"
        role="region"
        aria-label={t('Column mapping', 'Spaltenzuordnung')}
        tabIndex={0}
      >
        <div className="mappingHeading">
          <span>{t('Nameplate field', 'Zielfeld')}</span>
          <span>{t('Source column', 'Quellspalte')}</span>
          <span>{t('First row', 'Erste Zeile')}</span>
        </div>
        {columns.map(([key, title]) => (
          <div key={key} className="mappingRow">
            <label htmlFor={'mapping-' + key}>{title}</label>
            <select
              disabled={busy}
              id={'mapping-' + key}
              value={mapping[key] ?? ''}
              onChange={(e) => {
                const next = { ...mapping };
                if (e.target.value === '') delete next[key];
                else next[key] = Number(e.target.value);
                setMapping(next);
              }}
            >
              <option value="">{t('Skip', 'Auslassen')}</option>
              {sheet.columns.map((h, i) => (
                <option key={i} value={i}>
                  {h}
                </option>
              ))}
            </select>
            <small>{sheet.rows[0][mapping[key]] || '—'}</small>
          </div>
        ))}
      </div>
      <label className="check">
        <input
          type="checkbox"
          disabled={busy}
          checked={keep}
          onChange={(e) => setKeep(e.target.checked)}
        />
        {t('Save this mapping for repeat orders', 'Zuordnung für weitere Aufträge speichern')}
      </label>
      {keep && (
        <label className="field">
          <span>{t('Mapping name', 'Name der Zuordnung')}</span>
          <input
            disabled={busy}
            value={mapName}
            maxLength={100}
            onChange={(e) => setMapName(e.target.value)}
          />
        </label>
      )}
    </>
  );
}

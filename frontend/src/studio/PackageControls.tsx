import { formats, requirementLabels } from './language';
import { useText } from './locale';
import type { Format, PackageTerms, Rule, Target } from './types';

export default function PackageControls({
  buyer,
  patch,
  langs,
  setLangs,
}: {
  buyer: PackageTerms;
  patch: (change: Partial<PackageTerms>) => void;
  langs: string;
  setLangs: (value: string) => void;
}) {
  const t = useText();
  return (
    <>
      <div className="cols2">
        <label className="field">
          <span>{t('AAS model', 'AAS-Modell')}</span>
          <select
            value={buyer.target}
            onChange={(e) => patch({ target: e.target.value as Target })}
          >
            <option>3.1</option>
            <option>3.0</option>
          </select>
        </label>
        <label className="field">
          <span>{t('File format', 'Dateiformat')}</span>
          <select
            value={buyer.format}
            onChange={(e) => patch({ format: e.target.value as Format })}
          >
            {Object.entries(formats).map(([v, n]) => (
              <option key={v} value={v}>
                {n}
              </option>
            ))}
          </select>
        </label>
      </div>
      <label className="field">
        <span>{t('Product name languages', 'Sprachen für Produktnamen')}</span>
        <input
          placeholder="en, de"
          value={langs}
          onChange={(e) => {
            setLangs(e.target.value);
          }}
        />
      </label>
      <div className="checksGrid">
        <label className="check">
          <input
            type="checkbox"
            checked={buyer.template === '02006-4.0'}
            onChange={(e) => patch({ template: e.target.checked ? '02006-4.0' : 'any' })}
          />
          {t('Digital Nameplate 4.0', 'Digitales Typenschild 4.0')}
        </label>
        {(Object.keys(requirementLabels) as Rule[]).map((r) => (
          <label key={r} className="check">
            <input
              type="checkbox"
              checked={buyer.require.includes(r)}
              onChange={(e) =>
                patch({
                  require: e.target.checked
                    ? [...buyer.require, r]
                    : buyer.require.filter((o) => o !== r),
                })
              }
            />
            {t(...requirementLabels[r])}
          </label>
        ))}
      </div>
    </>
  );
}

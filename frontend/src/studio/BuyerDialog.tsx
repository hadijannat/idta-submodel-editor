import { useState } from 'react';
import { download, filename, saveJson, upload } from './api';
import { buyerFeedback, sameRequest } from './buyerRequest';
import BuyerSummary from './BuyerSummary';
import { formats, requirementLabels } from './language';
import { examples } from './model';
import { Feedback, FilePicker, Icon, Modal } from './ui';
import { useText } from './locale';
import type { Buyer, Catalogue, Format, PackageTerms, Rule, Target } from './types';

interface Props {
  catalogue: Catalogue;
  active: Buyer | null;
  profiles: Buyer[];
  close: () => void;
  apply: (profile: Buyer | null, save: boolean) => Promise<void>;
  start?: boolean;
}
export default function BuyerDialog({ catalogue, active, profiles, close, apply, start }: Props) {
  const t = useText();
  const options = [...examples, ...profiles];
  const [buyer, setBuyer] = useState<Buyer | null>(active ?? (start ? examples[0] : null));
  const [langs, setLangs] = useState((buyer?.languages || []).join(', '));
  const [custom, setCustom] = useState(false);
  const [rejected, setRejected] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  function choose(b: Buyer | null, newRequest = false) {
    resume();
    setBuyer(b);
    setLangs((b?.languages || []).join(', '));
    setCustom(newRequest);
  }
  function resume() {
    setRejected(false);
    setError('');
  }
  async function load(file: File) {
    if (loading) return;
    setLoading(true);
    try {
      choose(await upload<Buyer>(file, 'request'), true);
    } catch (e) {
      setRejected(true);
      setError(t('', 'Anfrage konnte nicht geladen werden. ') + buyerFeedback(e, t));
    } finally {
      setLoading(false);
    }
  }
  async function commit(value: Buyer | null, store: boolean) {
    if (loading) return;
    setLoading(true);
    setError('');
    try {
      await apply(value, store);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }
  async function finish(mode: 'apply' | 'download') {
    if (loading) return;
    if (!buyer) {
      void commit(null, false);
      return;
    }
    setError('');
    const languages =
      buyer.schemaVersion === 2
        ? buyer.languages
        : Array.from(new Set(langs.split(/[,\s]+/).filter(Boolean)));
    const value = { ...buyer, name: buyer.name.trim(), version: buyer.version.trim(), languages };
    if (
      !value.name ||
      Array.from(value.name).length > 80 ||
      !value.version ||
      Array.from(value.version).length > 30 ||
      languages.length > 12 ||
      languages.some((s) => !/^[a-z]{2,3}(-[A-Z]{2})?$/.test(s))
    ) {
      setError(
        t(
          'Enter a name, version and valid language codes such as en and de.',
          'Name, Version und gültige Sprachcodes wie en und de eingeben.'
        )
      );
      return;
    }
    if (
      !buyer.format.startsWith('aasx') &&
      buyer.require.some((r) => ['embedded', 'reader'].includes(r))
    ) {
      setError(
        t(
          'Choose AASX for embedded files or a BaSyx package check.',
          'Für eingebettete Dateien oder eine BaSyx-Paketprüfung bitte AASX wählen.'
        )
      );
      return;
    }
    const match = options.find((p) => p.name === value.name && p.version === value.version);
    if (match && !sameRequest(match, value)) {
      setError(
        t(
          'Those rules have already been saved. Use a new buyer name or version.',
          'Diese Regeln sind bereits gespeichert. Neuen Namen oder neue Version verwenden.'
        )
      );
      return;
    }
    if (mode === 'download') {
      setLoading(true);
      try {
        const name = filename(value.name + '-' + value.version) + '.request.json';
        if (value.schemaVersion === 2)
          await download(name, JSON.stringify(value), 'application/json');
        else await saveJson(name, value);
      } catch (e) {
        setError((e as Error).message);
      } finally {
        setLoading(false);
      }
    } else await commit(value, custom && !match);
  }
  const i = options.findIndex(
    (p) => buyer && p.name === buyer.name && p.version === buyer.version && sameRequest(p, buyer)
  );
  function patch(change: Partial<PackageTerms>) {
    if (buyer) {
      setBuyer({ ...buyer, ...change });
      setCustom(true);
      setError('');
    }
  }
  return (
    <Modal
      wide={buyer?.schemaVersion === 2}
      title={t('Buyer requirements', 'Kundenanforderungen')}
      eyebrow={t('Delivery settings', 'Auslieferung')}
      onClose={() => {
        if (!loading) close();
      }}
    >
      <p className="intro">
        {t(
          'Choose a request or record the buyer’s own rules. These checks are kept separate from the template.',
          'Anfrage auswählen oder Kundenregeln erfassen. Diese Prüfungen bleiben von der Vorlage getrennt.'
        )}
      </p>
      <div className="row wrap gap-sm">
        <label className="field flex">
          <span>{t('Request', 'Anfrage')}</span>
          <select
            disabled={loading}
            aria-label={t('Request', 'Anfrage')}
            value={
              custom && buyer?.schemaVersion !== 2
                ? 'custom'
                : buyer
                  ? i < 0
                    ? 'current'
                    : String(i)
                  : 'none'
            }
            onChange={(e) => {
              const v = e.target.value;
              if (v === 'custom') choose({ ...examples[0], name: '', version: '1.0' }, true);
              else if (v === 'current') choose(buyer, custom);
              else choose(v === 'none' ? null : options[Number(v)]);
            }}
          >
            <option value="none">{t('No buyer request', 'Keine Kundenanfrage')}</option>
            {options.map((b, index) => (
              <option key={index} value={index}>
                {b.name} · v{b.version}
                {index < 2 ? t(' (example)', ' (Beispiel)') : ''}
              </option>
            ))}
            {i < 0 && buyer && (!custom || buyer.schemaVersion === 2) && (
              <option value="current">
                {buyer.name} · v{buyer.version}
              </option>
            )}
            <option value="custom">{t('New request…', 'Neue Anfrage…')}</option>
          </select>
        </label>
        <FilePicker
          disabled={loading}
          label={t('Load JSON', 'JSON laden')}
          accept=".json"
          onFiles={(files) => void load(files[0])}
        />
      </div>
      {buyer?.schemaVersion === 2 && (
        <>
          <BuyerSummary buyer={buyer} catalogue={catalogue} />
          <small>
            {t(
              'Every listed guide is required. Review the product to check its rules.',
              'Alle aufgeführten Vorlagen sind erforderlich. Regeln in der Paketprüfung prüfen.'
            )}
          </small>
        </>
      )}
      {buyer?.schemaVersion === 1 && (
        <>
          <div className="row spread sectionLine">
            <strong>{t('Request details', 'Anfragedetails')}</strong>
            {!custom && (
              <button
                className="textButton"
                disabled={loading}
                onClick={() => {
                  const suffix = ' ' + t('copy', 'Kopie');
                  const name =
                    Array.from(buyer.name)
                      .slice(0, 80 - suffix.length)
                      .join('')
                      .trimEnd() + suffix;
                  choose({ ...buyer, name }, true);
                }}
              >
                <Icon name="edit" size={15} />
                {t('Customize', 'Anpassen')}
              </button>
            )}
          </div>
          <fieldset disabled={loading || !custom} className="stack gap-md">
            <div className="row">
              <label className="field flex">
                <span>{t('Buyer name', 'Kundenname')}</span>
                <input
                  maxLength={80}
                  value={buyer.name}
                  onChange={(e) => patch({ name: e.target.value })}
                />
              </label>
              <label className="field short">
                <span>{t('Version', 'Version')}</span>
                <input
                  maxLength={30}
                  value={buyer.version}
                  onChange={(e) => patch({ version: e.target.value })}
                />
              </label>
            </div>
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
                  setError('');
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
          </fieldset>
        </>
      )}
      <Feedback message={error} />
      {rejected && (
        <button className="button light" disabled={loading} onClick={resume}>
          {t('Keep previous selection', 'Bisherige Auswahl behalten')}
        </button>
      )}
      <div className="actions">
        {buyer && (
          <button
            className="button light"
            disabled={loading || rejected}
            onClick={() => finish('download')}
          >
            <Icon name="download" />
            {t('Save request', 'Anfrage herunterladen')}
          </button>
        )}
        <button
          className="button primary"
          disabled={loading || rejected}
          onClick={() => finish('apply')}
        >
          {start ? t('Choose product', 'Produkt wählen') : t('Apply request', 'Anfrage anwenden')}
          <Icon name="arrow" />
        </button>
      </div>
    </Modal>
  );
}

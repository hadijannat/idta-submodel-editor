import { buyerContract as limits, buyerLanguage } from './buyerContract';
import { useState } from 'react';
import { download, saveJson } from './downloads';
import { filename } from './fileData';
import { upload } from './api';
import { buyerFeedback, sameRequest } from './buyerRequest';
import BuyerSummary from './BuyerSummary';
import PackageControls from './PackageControls';
import { examples } from './model';
import { Feedback, FilePicker, Icon, Modal } from './ui';
import { useText } from './locale';
import type { Buyer, Catalogue, PackageTerms } from './types';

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
      choose(await upload(file, 'request'), true);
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
      Array.from(value.name).length > limits.maxName ||
      !value.version ||
      Array.from(value.version).length > limits.maxVersion ||
      languages.length > limits.maxLanguages ||
      languages.some((s) => !buyerLanguage.test(s))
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
                      .slice(0, limits.maxName - suffix.length)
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
                  maxLength={limits.maxName}
                  value={buyer.name}
                  onChange={(e) => patch({ name: e.target.value })}
                />
              </label>
              <label className="field short">
                <span>{t('Version', 'Version')}</span>
                <input
                  maxLength={limits.maxVersion}
                  value={buyer.version}
                  onChange={(e) => patch({ version: e.target.value })}
                />
              </label>
            </div>
            <PackageControls
              buyer={buyer}
              patch={patch}
              langs={langs}
              setLangs={(value) => {
                setLangs(value);
                setError('');
              }}
            />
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

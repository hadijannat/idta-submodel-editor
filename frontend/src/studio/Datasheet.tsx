import { useContext, useState } from 'react';
import { upload } from './api';
import { label } from './language';
import { Language, useText } from './locale';
import { assureField, lookup, nameplate, setText, textOf } from './model';
import { Drop, Feedback, FilePicker, Icon, Loading, Modal } from './ui';
import { useImportRead } from './useImportRead';
import type { Catalogue, Draft, Mutate, TextSource } from './types';

export function Datasheet({
  d,
  catalogue,
  close,
  mutate,
}: {
  d: Draft;
  catalogue: Catalogue;
  close: () => void;
  mutate: Mutate;
}) {
  const t = useText();
  const locale = useContext(Language);
  const [source, setSource] = useState<TextSource>();
  const [fileName, setFileName] = useState('');
  const [page, setPage] = useState(0);
  const [search, setSearch] = useState('');
  const [choice, setChoice] = useState('ManufacturerName');
  const [value, setValue] = useState('');
  const [evidence, setEvidence] = useState('');
  const { busy, error, setError, read } = useImportRead();
  const keys = [
    'ManufacturerName',
    'CityName',
    'PostalCode',
    'CountryCode',
    'TypeNameOfProduct',
    'SerialNumber',
    'UniqueProductIdentifier',
    'ArticleNumber',
    'ModelNameOfProduct',
    'ProductTypeId',
    'DateOfManufacture',
    'OrderCodeOfProduct',
  ];
  function load(file: File) {
    if (busy) return;
    void read(async (signal) => {
      if (!/\.pdf$/i.test(file.name))
        throw new Error(t('Choose a text PDF.', 'Text-PDF auswählen.'));
      const result = await upload(file, 'source', undefined, signal);
      signal.throwIfAborted();
      if (!('pages' in result) || !Array.isArray(result.pages))
        throw new Error('Choose a text PDF.');
      setSource(result);
      setFileName(file.name);
      setPage(0);
      setValue('');
      setEvidence('');
    });
  }
  const current = source?.pages[page];
  const lines =
    current?.text
      .split('\n')
      .filter((line) => line.trim() && line.toLowerCase().includes(search.toLowerCase()))
      .slice(0, 350) ?? [];
  const existing = textOf(lookup(nameplate(d), choice));
  function chooseLine(line: string) {
    setEvidence(line);
    setValue(line.replace(/^[^:]{1,60}:\s*/, '').trim());
    const hints: Record<string, string> = {
      manufacturer: 'ManufacturerName',
      hersteller: 'ManufacturerName',
      serial: 'SerialNumber',
      seriennummer: 'SerialNumber',
      city: 'CityName',
      stadt: 'CityName',
      country: 'CountryCode',
      postal: 'PostalCode',
      plz: 'PostalCode',
      article: 'ArticleNumber',
      product: 'TypeNameOfProduct',
    };
    const matched = Object.keys(hints).find((k) => line.toLowerCase().startsWith(k));
    if (matched) setChoice(hints[matched]);
  }
  return (
    <Modal
      title={t('Use a datasheet', 'Datenblatt nutzen')}
      onClose={close}
      wide={!!source}
      eyebrow={fileName || t('Text PDF', 'Text-PDF')}
    >
      {!source ? (
        <Drop onFiles={(f) => void load(f[0])}>
          <div className="uploadZone">
            <Icon name="file" size={32} />
            <h3>{t('Choose a PDF with selectable text', 'PDF mit auswählbarem Text wählen')}</h3>
            <p>
              {t(
                'Up to 40 pages. No external AI service is used.',
                'Bis zu 40 Seiten. Keine externen KI-Dienste.'
              )}
            </p>
            <FilePicker
              label={t('Choose PDF', 'PDF auswählen')}
              accept=".pdf"
              disabled={busy}
              onFiles={(f) => void load(f[0])}
            />
          </div>
        </Drop>
      ) : (
        <>
          <div className="row wrap">
            <select
              className="compact"
              aria-label={t('Source page', 'Quellseite')}
              value={page}
              onChange={(e) => {
                setPage(Number(e.target.value));
                setValue('');
                setEvidence('');
              }}
            >
              {source.pages.map((item, i) => (
                <option key={i} value={i}>
                  {t('Page ', 'Seite ') + item.page}
                </option>
              ))}
            </select>
            <label className="search flex">
              <Icon name="search" />
              <input
                type="search"
                aria-label={t('Search page', 'Seite durchsuchen')}
                placeholder={t('Find a value on this page', 'Wert auf dieser Seite finden')}
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </label>
          </div>
          <div className="scrollList bordered pdfLines">
            {lines.map((line, i) => (
              <button
                key={i}
                className={line === evidence ? 'selected' : ''}
                onClick={() => chooseLine(line)}
              >
                {line}
              </button>
            ))}
            {!lines.length && <p>{t('No matching lines.', 'Keine passenden Zeilen.')}</p>}
          </div>
          <div className="cols2">
            <label className="field">
              <span>{t('Destination field', 'Zielfeld')}</span>
              <select value={choice} onChange={(e) => setChoice(e.target.value)}>
                {keys.map((key) => (
                  <option key={key} value={key}>
                    {label(key, locale)}
                    {[
                      'ManufacturerName',
                      'CityName',
                      'TypeNameOfProduct',
                      'ModelNameOfProduct',
                    ].includes(key)
                      ? ' · EN'
                      : ''}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>{t('Value to confirm', 'Wert bestätigen')}</span>
              <input
                placeholder={t('Select a line above', 'Oben eine Zeile wählen')}
                disabled={!evidence}
                maxLength={250000}
                value={value}
                onChange={(e) => setValue(e.target.value)}
              />
            </label>
          </div>
          {existing && (
            <Feedback
              kind="hint"
              message={
                t('Replaces the current value “', 'Ersetzt den aktuellen Wert „') + existing + '”'
              }
            />
          )}
          <div className="actions">
            <button className="button light" onClick={close}>
              {t('Cancel', 'Abbrechen')}
            </button>
            <button
              className="button primary"
              disabled={!evidence || !value.trim() || value.length > 250000}
              onClick={() => {
                const accepted = mutate(
                  (next) => {
                    setText(assureField(next, catalogue, choice), value.trim());
                    next.citations = next.citations.filter((c) => c.key !== choice + '.en');
                    next.citations.push({
                      key: choice + '.en',
                      value: value.trim(),
                      text: evidence,
                      file: fileName,
                      page: current!.page,
                      sha256: source.sha256,
                    });
                  },
                  t('Accepted PDF value · ', 'PDF-Wert übernommen · ') + label(choice, locale)
                );
                if (accepted) close();
                else
                  setError(
                    t(
                      'The draft did not accept the value. Check the field type and try again.',
                      'Wert nicht übernommen. Feldtyp prüfen und erneut versuchen.'
                    )
                  );
              }}
            >
              <Icon name="check" />
              {t('Confirm value', 'Wert übernehmen')}
            </button>
          </div>
        </>
      )}
      {busy && <Loading label={t('Reading text…', 'Text lesen…')} />}
      <Feedback message={error} />
    </Modal>
  );
}

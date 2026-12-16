import { useContext, useEffect, useMemo, useRef, useState } from 'react';
import { Language, useText } from './locale';
import { definitionConflicts, type DefinitionConflict, includesTemplate } from './model';
import { titles } from './language';
import { useGuide } from './useGuide';
import { Icon, Modal, Feedback } from './ui';
import type { Buyer, Catalogue, Code, Draft, Guide } from './types';
import { DefinitionReview } from './DefinitionReview';
import { quickSearch } from './libraryIndex';
import LibraryDialog from './LibraryDialog';
import { guideIcon } from './quickStarts';

export default function CreateDialog({
  catalogue,
  close,
  submit,
  original,
  addTo,
  browse = false,
  showAll = false,
  preferred,
  buyer,
}: {
  catalogue: Catalogue;
  close: () => void;
  submit: (guide: Guide, label: string, kind: string, keep: DefinitionConflict[]) => void;
  original?: Draft;
  addTo?: Draft;
  browse?: boolean;
  showAll?: boolean;
  preferred?: Code;
  buyer: Buyer | null;
}) {
  const t = useText();
  const [query, setQuery] = useState('');
  const choices = useMemo(
    () =>
      (Object.keys(catalogue) as Code[])
        .sort((a, b) => (a === '02006' ? -1 : b === '02006' ? 1 : a.localeCompare(b)))
        .filter((code) => !includesTemplate(addTo?.environment.submodels, catalogue[code])),
    [catalogue, addTo]
  );
  const [code, setCode] = useState<Code | undefined>(
    preferred && choices.includes(preferred)
      ? preferred
      : choices.find((k) => !('key' in catalogue[k]))
  );
  const [browsing, setBrowsing] = useState(browse);
  const form = useRef<HTMLFormElement>(null);
  const returning = useRef(false);
  useEffect(() => {
    if (browsing) returning.current = true;
    if (!browsing && returning.current) {
      const field = form.current?.querySelector<HTMLElement>(
        addTo ? 'button.choice[aria-pressed="true"]' : 'input'
      );
      field?.focus();
      field?.scrollIntoView({ block: 'center' });
      returning.current = false;
    }
  }, [browsing, addTo]);
  const [kind, setKind] = useState('Instance');
  const [name, setName] = useState(original ? original.label + t(' copy', ' Kopie') : '');
  const [all, setAll] = useState(showAll);
  const visible = query.trim()
    ? choices.filter(quickSearch(catalogue, query))
    : choices.filter((key) => all || !code || key === code || !('key' in catalogue[key]));
  // A partial number such as 02031 matches several parts. Waiting for an
  // explicit choice prevents fetching a plan for the wrong part mid-search.
  const selected =
    code && visible.includes(code) ? code : visible.length === 1 ? visible[0] : undefined;
  const choice = selected && catalogue[selected];
  const { ready, error, retry } = useGuide(
    browsing ? undefined : choice,
    selected !== code ? query.trim() : ''
  );
  const conflicts = useMemo(
    () => (addTo && ready ? definitionConflicts(addTo, ready) : []),
    [addTo, ready]
  );
  return (
    <Modal
      wide={browsing}
      title={
        browsing
          ? t('IDTA catalogue', 'IDTA-Katalog')
          : addTo
            ? t('Add a submodel', 'Teilmodell hinzufügen')
            : original
              ? t('Duplicate product', 'Produkt duplizieren')
              : t('New product', 'Neues Produkt')
      }
      eyebrow={buyer ? buyer.name + ' · v' + buyer.version : undefined}
      onClose={close}
    >
      {browsing ? (
        <LibraryDialog
          catalogue={catalogue}
          choices={choices}
          initialQuery={query}
          onBack={() => setBrowsing(false)}
          onChoose={(choice) => {
            setCode(choice);
            setQuery('');
            setBrowsing(false);
          }}
        />
      ) : (
        <form
          ref={form}
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            if (ready && (addTo || name.trim()) && e.currentTarget.reportValidity())
              submit(ready, name.trim(), kind, conflicts);
          }}
        >
          {!addTo && (
            <>
              <label className="field">
                <span>{t('Product label', 'Produktbezeichnung')}</span>
                <input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  maxLength={100}
                  required
                  placeholder={t('e.g. Drive unit 17', 'z. B. Antrieb 17')}
                />
              </label>
              <div className="cols2">
                {(['Instance', 'Type'] as const).map((k) => (
                  <button
                    type="button"
                    key={k}
                    className={'choice ' + (kind === k ? 'selected' : '')}
                    aria-pressed={kind === k}
                    onClick={() => setKind(k)}
                  >
                    <Icon name={k === 'Instance' ? 'cube' : 'layers'} />
                    <span>
                      {k === 'Instance'
                        ? t('Individual unit', 'Einzelprodukt')
                        : t('Product type', 'Produkttyp')}
                      <small>
                        {k === 'Instance'
                          ? t('One physical asset', 'Ein physisches Objekt')
                          : t('A shared design', 'Gemeinsame Bauart')}
                      </small>
                    </span>
                  </button>
                ))}
              </div>
            </>
          )}
          {original ? (
            <Feedback
              kind="hint"
              message={t(
                'The copy gets new IDs and keeps shared values and files. Review any product-specific attachments before delivery.',
                'Die Kopie erhält neue IDs und behält gemeinsame Werte und Dateien. Produktspezifische Anhänge prüfen.'
              )}
            />
          ) : (
            <>
              <label className="field">
                <span>{t('Choose a template', 'Vorlage auswählen')}</span>
                <span className="search">
                  <Icon name="search" />
                  <input
                    type="search"
                    placeholder={t(
                      'Title, 02017@1.2.2 or semantic ID',
                      'Titel, 02017@1.2.2 oder semantische ID'
                    )}
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                  />
                </span>
              </label>
              {!query.trim() && (all || visible.length < choices.length) && (
                <button
                  className="textButton guideToggle"
                  type="button"
                  aria-expanded={all}
                  onClick={() => setAll(!all)}
                >
                  <Icon name={all ? 'up' : 'down'} size={15} />
                  {all
                    ? t('Show quick starts', 'Schnellstart anzeigen')
                    : t('Show all guided templates', 'Alle geführten Vorlagen') +
                      ' · ' +
                      choices.length}
                </button>
              )}
              {!selected && visible.length > 1 && (
                <small role="status">
                  {t(
                    'Select a matching template to load its fields.',
                    'Passende Vorlage auswählen, um die Felder zu laden.'
                  )}
                </small>
              )}
              <GuideChoices
                catalogue={catalogue}
                visible={visible}
                selected={selected}
                onSelect={setCode}
              />
              {conflicts.length > 0 && (
                <DefinitionReview key={String(selected) + '-' + addTo?.rev} conflicts={conflicts} />
              )}
              {error ? (
                <div role="alert" className="stack gap-sm">
                  <Feedback message={error} />
                  <button type="button" className="button light" onClick={retry}>
                    {t('Retry', 'Erneut versuchen')}
                  </button>
                </div>
              ) : (
                selected &&
                !ready && (
                  <span role="status">{t('Loading fields…', 'Felder werden geladen…')}</span>
                )
              )}
              {!visible.length && (
                <Feedback
                  kind="hint"
                  message={
                    choices.length
                      ? t(
                          'No matching local templates. Try another ID.',
                          'Keine lokale Vorlage gefunden. Andere ID versuchen.'
                        )
                      : t(
                          'All guided templates are already included.',
                          'Alle geführten Vorlagen sind bereits enthalten.'
                        )
                  }
                />
              )}
              <button type="button" className="textButton" onClick={() => setBrowsing(true)}>
                <Icon name="layers" size={16} />
                {t('Browse all IDTA templates', 'Alle IDTA-Vorlagen ansehen')}
                <Icon name="right" size={15} />
              </button>
            </>
          )}
          <div className="actions">
            <button type="button" className="button light" onClick={close}>
              {t('Cancel', 'Abbrechen')}
            </button>
            <button className="button primary" disabled={!ready || (!addTo && !name.trim())}>
              {addTo
                ? t('Add submodel', 'Hinzufügen')
                : original
                  ? t('Create copy', 'Kopie erstellen')
                  : t('Create product', 'Produkt erstellen')}
              <Icon name="arrow" />
            </button>
          </div>
        </form>
      )}
    </Modal>
  );
}

function GuideChoices({
  catalogue,
  visible,
  selected,
  onSelect,
}: {
  catalogue: Catalogue;
  visible: Code[];
  selected?: Code;
  onSelect: (code: Code) => void;
}) {
  const lang = useContext(Language);
  const choice = selected && catalogue[selected];
  return (
    <>
      <div className="templateChoices">
        {visible.map((key) => {
          const item = catalogue[key];
          return (
            <button
              key={key}
              type="button"
              aria-pressed={selected === key}
              className={'choice ' + (selected === key ? 'selected' : '')}
              onClick={() => onSelect(key)}
            >
              <Icon name={guideIcon(key)} size={20} />
              <span className="flex">
                {titles(item)[lang === 'en' ? 0 : 1]}
                <small>
                  IDTA {item.number} · v{item.version}
                </small>
              </span>
              {selected === key && <Icon name="check" />}
            </button>
          );
        })}
      </div>
      {choice && 'key' in choice && (
        <p className="caption">{choice.start[lang === 'en' ? 0 : 1]}</p>
      )}
      {choice && 'key' in choice && choice.notes && (
        <Feedback kind="hint" message={choice.notes[lang === 'en' ? 0 : 1]} />
      )}
    </>
  );
}

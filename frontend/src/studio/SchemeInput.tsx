import { useEffect, useRef, useState } from 'react';
import { schemeOptions, selectedScheme, type Slot } from './guideBindings';
import { previewValue } from './guideTree';
import { useText } from './locale';
import type { Element, Reference } from './types';
import { Feedback, Icon, Modal } from './ui';

const PAGE = 20;

// A list can show 40 references to the same interface. Only materialize a
// large set of definition names for the picker the supplier actually opens.
function SchemePicker({
  title,
  options,
  chosen,
  clearable,
  choose,
  close,
}: {
  title: string;
  options: ReadonlyMap<string, Reference>;
  chosen: string;
  clearable: boolean;
  choose: (name: string) => void;
  close: () => void;
}) {
  const t = useText();
  const [query, setQuery] = useState('');
  const [offset, setOffset] = useState(() => {
    const index = chosen ? [...options.keys()].indexOf(chosen) : -1;
    return index > 0 ? Math.floor(index / PAGE) * PAGE : 0;
  });
  const search = useRef<HTMLInputElement>(null);
  useEffect(() => {
    search.current?.focus();
  }, []);
  const needle = query.trim().toLowerCase();
  const names = [...options.keys()].filter((name) => name.toLowerCase().includes(needle));
  const start = offset < names.length ? offset : 0;
  const end = Math.min(start + PAGE, names.length);

  return (
    <Modal title={t('Select a scheme', 'Schema auswählen')} eyebrow={title} onClose={close}>
      <label className="search">
        <Icon name="search" />
        <input
          ref={search}
          type="search"
          onKeyDown={(e) => {
            // Browsers can consume Escape to clear a search input before
            // the enclosing dialog gets the cancel event.
            if (e.key === 'Escape') {
              e.preventDefault();
              close();
            }
          }}
          aria-label={t('Search schemes', 'Schemata suchen')}
          placeholder={t('Find a definition by name', 'Definition nach Name suchen')}
          value={query}
          onChange={(e) => {
            setOffset(0);
            setQuery(e.target.value);
          }}
        />
      </label>
      <div className="row spread wrap gap-sm">
        <small role="status">
          {names.length
            ? `${start + 1}–${end} / ${names.length}`
            : t('No matches', 'Keine Treffer')}
        </small>
        {names.length > PAGE && (
          <div className="row gap-sm">
            <button
              type="button"
              className="textButton small"
              disabled={!start}
              onClick={() => setOffset(start - PAGE)}
            >
              {t('Previous results', 'Vorherige Treffer')}
            </button>
            <button
              type="button"
              className="textButton small"
              disabled={end === names.length}
              onClick={() => setOffset(end)}
            >
              {t('Next results', 'Weitere Treffer')}
            </button>
          </div>
        )}
      </div>
      {clearable && (
        <div className="actions">
          <button type="button" className="textButton" onClick={() => choose('')}>
            {t('Clear reference', 'Verweis entfernen')}
          </button>
        </div>
      )}
      <div className="templateChoices">
        {names.slice(start, end).map((name) => (
          <button
            key={name}
            type="button"
            className={'choice schemeChoice' + (name === chosen ? ' selected' : '')}
            aria-pressed={name === chosen}
            onClick={() => choose(name)}
          >
            {name === chosen && <Icon name="check" />}
            <span>{name}</span>
          </button>
        ))}
      </div>
    </Modal>
  );
}

export function SchemeInput({
  slot,
  title,
  id,
  update,
}: {
  slot: Slot;
  title: string;
  id: string;
  update: (edit: (item: Element) => void) => boolean;
}) {
  const t = useText();
  const [open, setOpen] = useState(false);
  const options = schemeOptions(slot);
  const chosen = selectedScheme(slot, options);
  const errorId = slot.choiceIssue ? id + '-error' : undefined;
  const description = [id + '-requirement', errorId].filter(Boolean).join(' ');
  const item = slot.item ?? slot.field.element;
  function choose(name: string) {
    // Keep imported metadata (including referredSemanticId) and Undo history intact.
    if (name && name === chosen) {
      setOpen(false);
      return;
    }
    const ref = options.get(name);
    if (name && !ref) return;
    if (
      update((next) => {
        if (ref) next.value = ref;
        else delete next.value;
      })
    )
      setOpen(false);
  }

  return (
    <div className="stack gap-xs">
      {options.size <= PAGE ? (
        <label className="field">
          <span>{title}</span>
          <select
            id={id}
            aria-required={slot.required || undefined}
            aria-invalid={!!slot.choiceIssue}
            aria-describedby={description}
            value={chosen}
            onChange={(event) => choose(event.target.value)}
          >
            <option value="">{t('Select a scheme', 'Schema auswählen')}</option>
            {[...options.keys()].map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
        </label>
      ) : (
        <>
          <span className="fieldHead">{title}</span>
          <button
            type="button"
            id={id}
            className="choice schemeChoice"
            aria-haspopup="dialog"
            aria-label={[t('Search schemes', 'Schemata suchen'), title, chosen]
              .filter(Boolean)
              .join(' · ')}
            aria-invalid={!!slot.choiceIssue}
            aria-describedby={description}
            onClick={(e) => {
              // WebKit does not always focus a button when clicked.
              e.currentTarget.focus({ preventScroll: true });
              setOpen(true);
            }}
          >
            <Icon name="search" />
            <span>
              {t('Search schemes', 'Schemata suchen')}
              {chosen && <small>{chosen}</small>}
            </span>
          </button>
          {open && (
            <SchemePicker
              title={title}
              options={options}
              chosen={chosen}
              clearable={!!item.value}
              choose={choose}
              close={() => setOpen(false)}
            />
          )}
        </>
      )}
      {options.size <= PAGE && !chosen && !!item.value && (
        <button type="button" className="textButton small" onClick={() => choose('')}>
          {t('Clear reference', 'Verweis entfernen')}
        </button>
      )}
      {slot.choiceIssue && (
        <Feedback
          id={errorId}
          message={
            slot.choiceIssue === 'duplicate'
              ? t(
                  'Choose a different scheme for each entry.',
                  'Für jeden Eintrag ein anderes Schema wählen.'
                )
              : t(
                  'This reference does not resolve to an available scheme on this interface.',
                  'Dieser Verweis führt zu keinem verfügbaren Schema dieser Schnittstelle.'
                )
          }
        />
      )}
      {item.value && <small>{previewValue(item)}</small>}
      <small>
        {t(
          'Manage schemes under Endpoint metadata → Security definitions for this interface.',
          'Schemata dieser Schnittstelle unter Endpunkt-Metadaten → Sicherheitsdefinitionen verwalten.'
        )}
      </small>
    </div>
  );
}

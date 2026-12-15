import { useContext, useEffect, useMemo, useRef, useState } from 'react';
import { FileField, ValueInput } from './Fields';
import ParameterFields from './ParameterFields';
import {
  ancestors,
  caption,
  ensureSlot,
  guideTree,
  previewValue,
  targetSlot,
  type Slot,
} from './guideTree';
import { matches, searchText, sourceUrl } from './libraryIndex';
import { Language, useText } from './locale';
import {
  addField,
  isGroup,
  langValues,
  putFile,
  removeAt,
  semantic,
  setText,
  textOf,
} from './model';
import type { Draft, Element, GuideField, Mutate, PublishedGuide, Submodel } from './types';
import { Control, Feedback, Icon } from './ui';
import './publishedFields.css';

type Update = (edit: (item: Element, draft: Draft) => void) => boolean;
const formats: Record<string, string> = {
  'xs:dateTime': '2026-03-16T08:30:00+00:00',
  'xs:duration': 'PT1H30M',
  'xs:time': '08:30:00',
  'xs:gYear': '2026',
  'xs:anyURI': 'https://…',
  'xs:decimal': '12.5',
  'xs:double': '12.5',
  'xs:float': '12.5',
};

function Input({
  slot,
  title,
  id,
  draft,
  update,
}: {
  slot: Slot;
  title: string;
  id: string;
  draft: Draft;
  update: Update;
}) {
  const t = useText();
  const locale = useContext(Language);
  const el = slot.item ?? slot.field.element;
  const [language, setLanguage] = useState('');
  const [languages, setLanguages] = useState<string[]>([]);
  const note = el.valueType?.replace('xs:', '');
  if (el.modelType !== slot.field.element.modelType)
    return (
      <Feedback
        message={t(
          'Different element type. Inspect the original data.',
          'Abweichender Elementtyp. Originaldaten prüfen.'
        )}
      />
    );
  if (el.modelType === 'Range')
    return (
      <div className="cols2">
        {(['min', 'max'] as const).map((key) => (
          <label className="field" key={key}>
            <span>{title + ' · ' + key}</span>
            <input
              value={el[key] ?? ''}
              placeholder={note}
              onChange={(e) => {
                const value = e.target.value;
                update((next) => {
                  if (value) next[key] = value;
                  else delete next[key];
                });
              }}
            />
          </label>
        ))}
      </div>
    );
  if (el.modelType === 'File')
    return (
      <FileField
        id={id}
        el={el}
        title={title}
        draft={draft}
        onChange={(file, url) => update((next, d) => putFile(d, next, file, url))}
      />
    );
  if (slot.field.choices) {
    const value = textOf(el);
    const invalid = !!value && !slot.field.choices.includes(value);
    return (
      <label className="field">
        <span>{title}</span>
        <select
          id={id}
          value={value}
          aria-invalid={invalid}
          onChange={(e) =>
            update((next) => {
              const value = e.target.value;
              setText(next, value);
              const pair = slot.field.valuePairs?.find((p) => p.value === value);
              if (pair) next.valueId = structuredClone(pair.valueId);
            })
          }
        >
          <option value="">{t('Choose a value', 'Wert auswählen')}</option>
          {invalid && <option>{value}</option>}
          {slot.field.choices.map((option) => (
            <option key={option}>{option}</option>
          ))}
        </select>
      </label>
    );
  }
  if (el.modelType === 'MultiLanguageProperty') {
    const existing = langValues(el).map((v) => v.language);
    const tags = [...new Set([...(existing.length ? existing : [locale]), ...languages])];
    return (
      <div className="stack gap-xs">
        {tags.map((tag) => (
          <ValueInput
            key={tag}
            el={el}
            language={tag}
            id={id + '-' + tag}
            title={title + ' · ' + tag.toUpperCase()}
            onValue={(value) => {
              if (!languages.includes(tag)) setLanguages([...languages, tag]);
              update((next) => setText(next, value, tag));
            }}
          />
        ))}
        <div className="row gap-sm wrap guideLanguage">
          <input
            value={language}
            aria-label={t('Language code for ', 'Sprachcode für ') + title}
            placeholder="en-GB"
            maxLength={35}
            onChange={(e) => setLanguage(e.target.value)}
          />
          <button
            type="button"
            className="textButton small"
            disabled={
              !/^[a-z]{2,3}(-[a-z0-9]{2,8})*$/i.test(language) ||
              tags.some((tag) => tag.toLowerCase() === language.toLowerCase())
            }
            onClick={() => {
              setLanguages([...tags, language]);
              setLanguage('');
            }}
          >
            <Icon name="plus" size={14} />
            {t('Add language', 'Sprache ergänzen')}
          </button>
        </div>
      </div>
    );
  }
  return (
    <ValueInput
      id={id}
      el={el}
      title={title}
      hint={slot.field.unit || note}
      placeholder={formats[el.valueType || '']}
      onValue={(value) => update((next) => setText(next, value))}
    />
  );
}

function FieldInfo({ field }: { field: GuideField }) {
  const locale = useContext(Language);
  const t = useText();
  const el = field.element;
  const text =
    el.description?.find((row) => row.language === locale)?.text ||
    el.description?.find((row) => row.language === 'en')?.text ||
    el.description?.[0]?.text;
  return (
    <details className="guideInfo">
      <summary>{t('Field details', 'Feldhinweise')}</summary>
      {text && <p>{text}</p>}
      {field.example && (
        <p>
          {t('Example only · ', 'Nur ein Beispiel · ')}
          {field.example}
        </p>
      )}
      <small className="mono">
        {[el.idShort, el.modelType, el.valueType].filter(Boolean).join(' · ')}
      </small>
      {semantic(el) && <small className="mono">{semantic(el)}</small>}
    </details>
  );
}

export function PublishedPreview({
  sm,
  guide,
  draft,
}: {
  sm: Submodel;
  guide: PublishedGuide;
  draft: Draft;
}) {
  const locale = useContext(Language);
  const t = useText();
  const { all, top } = useMemo(() => guideTree(guide.plan!.root, sm, 0), [guide, sm]);
  const values = all.filter((slot) => previewValue(slot.item, locale)).slice(0, 5);
  return (
    <section className="preview guidedPreview">
      <div className="previewTop">
        <div className="overline">
          <span className="tealDot" />
          {t('Live preview', 'Vorschau')}
        </div>
        <span className="miniTag">IDTA {guide.number}</span>
      </div>
      <h2>{draft.label}</h2>
      {values.length ? (
        <dl>
          {values.map((slot) => (
            <div key={slot.key}>
              <dt>{caption(slot, locale)}</dt>
              <dd>{previewValue(slot.item, locale)}</dd>
            </div>
          ))}
          {top.filled > values.length && (
            <div>
              <dt>{t('More values', 'Weitere Werte')}</dt>
              <dd>+{top.filled - values.length}</dd>
            </div>
          )}
        </dl>
      ) : (
        <p>{t('Your first entries will appear here.', 'Hier erscheinen Ihre ersten Eingaben.')}</p>
      )}
    </section>
  );
}

export default function PublishedFields({
  guide,
  draft,
  index,
  mutate,
  focus,
}: {
  guide: PublishedGuide;
  draft: Draft;
  index: number;
  mutate: Mutate;
  focus: string;
}) {
  const locale = useContext(Language);
  const t = useText();
  const sm = draft.environment.submodels![index];
  const { top, all, missing, extra } = useMemo(
    () => guideTree(guide.plan!.root, sm, index),
    [guide, sm, index]
  );
  const first = focus ? targetSlot(all, focus) : undefined;
  const [section, setSection] = useState(first?.parent?.key ?? '');
  const [query, setQuery] = useState('');
  const [jump, setJump] = useState<{ key: string } | undefined>(first && { key: first.key });
  const current = all.find((s) => s.key === section) ?? top;
  const panel = useRef<HTMLDivElement>(null);
  const [raw, setRaw] = useState(false);
  const needle = query.trim();
  const results = needle
    ? all.filter((slot) => {
        const e = slot.field.element;
        return matches(
          searchText(
            caption(slot, 'en'),
            caption(slot, 'de'),
            e.idShort,
            semantic(e),
            slot.item?.idShort,
            previewValue(slot.item, locale)
          ),
          needle
        );
      })
    : [];
  function open(slot: Slot) {
    setRaw(false);
    setQuery('');
    setSection(slot.parent?.key ?? '');
    setJump({ key: slot.key });
  }
  function browse(slot: Slot) {
    setQuery('');
    setSection(slot.key);
    setJump({ key: '' });
  }
  useEffect(() => {
    if (!jump) return;
    const container = panel.current;
    const row =
      jump.key && container?.querySelector<HTMLElement>('[data-guide-key="' + jump.key + '"]');
    const target = row
      ? row.querySelector<HTMLElement>('input:not([type=hidden]), select, textarea, button')
      : container?.querySelector<HTMLElement>('.guideCrumbs');
    target?.focus({ preventScroll: true });
    target?.scrollIntoView?.({ block: 'center' });
  }, [jump]);
  function edit(slot: Slot, change: (node: Element, d: Draft) => void, reason?: string) {
    return mutate(
      (d) => change(ensureSlot(d.environment.submodels![index], slot), d),
      reason ?? t('Edited ', 'Geändert ') + caption(slot, locale)
    );
  }
  function include(slot: Slot) {
    const name = caption(slot, locale);
    if (edit(slot, () => {}, t('Added ', 'Ergänzt ') + name)) browse(slot);
  }
  function repeat(slot: Slot) {
    if (
      edit(
        slot.parent!,
        (parent) => {
          addField(parent, slot.field);
        },
        t('Added ', 'Ergänzt ') + caption(slot, locale)
      )
    ) {
      const key = slot.key.replace(/-\d+$/, '-' + slot.ordinal);
      setSection(slot.parent!.key);
      setJump({ key });
    }
  }
  function entered(count: number) {
    return count === 1
      ? t('1 value entered', '1 Wert erfasst')
      : count + t(' values entered', ' Werte erfasst');
  }
  function remove(slot: Slot) {
    if (
      edit(
        slot.parent!,
        (parent, d) => removeAt(d, parent, slot.index),
        t('Removed ', 'Entfernt ') + caption(slot, locale)
      )
    )
      browse(slot.parent!);
  }
  return (
    <div className="guideBody" ref={panel}>
      <div className="guideStart">
        <div className="row spread wrap">
          <strong>
            {top.total
              ? top.done +
                ' / ' +
                top.total +
                (top.total === 1
                  ? t(' required value', ' Pflichtwert')
                  : t(' required values', ' Pflichtwerte'))
              : entered(top.filled)}
          </strong>
          {!!missing.length && (
            <button className="textButton small" onClick={() => open(missing[0])}>
              {t('Next missing field', 'Nächstes offenes Feld')}
              <Icon name="right" size={15} />
            </button>
          )}
        </div>
        {!!top.total && (
          <progress
            aria-label={t('Required fields', 'Pflichtfelder')}
            value={top.done}
            max={top.total}
          />
        )}
        <p>{guide.start[locale === 'en' ? 0 : 1]}</p>
      </div>
      {guide.notes && <Feedback kind="hint" message={guide.notes[locale === 'en' ? 0 : 1]} />}
      <label className="search">
        <Icon name="search" size={17} />
        <input
          type="search"
          aria-label={t('Find a field', 'Feld suchen')}
          placeholder={t(
            'Find a field, group or semantic ID',
            'Feld, Gruppe oder semantische ID suchen'
          )}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
      </label>
      {needle ? (
        <div className="stack gap-sm">
          <div className="row spread">
            <small role="status">
              {results.length === 1
                ? t('1 match', '1 Treffer')
                : results.length + t(' matches', ' Treffer')}
            </small>
            <button className="textButton small" onClick={() => setQuery('')}>
              {t('Clear search', 'Suche löschen')}
            </button>
          </div>
          {results.slice(0, 50).map((s) => (
            <button key={s.key} className="guideJump" onClick={() => open(s)}>
              <span className="flex">
                {caption(s, locale)}
                <small>
                  {ancestors(s)
                    .slice(1, -1)
                    .map((p) => caption(p, locale))
                    .join(' / ') || s.field.element.modelType}
                </small>
              </span>
              <Icon name="right" size={16} />
            </button>
          ))}
          {results.length > 50 && (
            <small>
              {t('First 50 results. Refine your search.', 'Erste 50 Treffer. Suche eingrenzen.')}
            </small>
          )}
        </div>
      ) : (
        <>
          <nav className="guideCrumbs" tabIndex={-1} aria-label={t('Field location', 'Feldpfad')}>
            {ancestors(current).map((s, i) => (
              <span key={s.key}>
                {i > 0 && <Icon name="right" size={14} />}
                <button
                  type="button"
                  className="textButton"
                  aria-current={current.key === s.key ? 'page' : undefined}
                  onClick={() => browse(s)}
                >
                  {i === 0 ? t('Overview', 'Übersicht') : caption(s, locale)}
                </button>
              </span>
            ))}
          </nav>
          {current !== top && !current.item && (
            <small>
              {t(
                'This group will be included when you enter a value.',
                'Die Gruppe wird mit der ersten Eingabe hinzugefügt.'
              )}
            </small>
          )}
          {current.slots.map((slot) => {
            const name = caption(slot, locale);
            const group = isGroup(slot.field.element);
            const required = slot.required ? t('Required', 'Pflicht') : t('Optional', 'Optional');
            return (
              <div
                className="guideRow"
                key={slot.key}
                data-guide-key={slot.key}
                data-field={slot.field.element.idShort || slot.parent?.field.element.idShort}
              >
                {group ? (
                  <button
                    className="guideJump"
                    type="button"
                    onClick={() => (slot.item ? browse(slot) : include(slot))}
                  >
                    <Icon name={slot.item ? 'layers' : 'plus'} size={18} />
                    <span className="flex">
                      {name}
                      <small>
                        {slot.item
                          ? entered(slot.filled)
                          : required + t(' · Add group', ' · Gruppe hinzufügen')}
                      </small>
                    </span>
                    {!!slot.total && (
                      <span className="badge neutral">
                        {slot.done} / {slot.total}
                      </span>
                    )}
                    <Icon name="right" size={17} />
                  </button>
                ) : (
                  <Input
                    title={name}
                    id={'guide-' + slot.key.split('/').join('-')}
                    slot={slot}
                    draft={draft}
                    update={(fn) => edit(slot, fn)}
                  />
                )}
                <div className="guideTools">
                  {!group && <small>{required}</small>}
                  <FieldInfo field={slot.field} />
                  {slot.canAdd && (
                    <button className="textButton small" onClick={() => repeat(slot)}>
                      <Icon name="plus" size={15} />
                      {t('Add another', 'Weitere hinzufügen')}
                    </button>
                  )}
                  {slot.canRemove && (
                    <Control
                      icon="delete"
                      title={t('Remove ', 'Entfernen ') + name}
                      onClick={() => remove(slot)}
                    />
                  )}
                </div>
              </div>
            );
          })}
          {!current.slots.length && current.item?.modelType === 'SubmodelElementCollection' && (
            <ParameterFields
              key={current.key}
              group={current.item}
              update={(change, reason) => edit(current, change, reason)}
              remove={(i) =>
                edit(
                  current,
                  (parent, d) => removeAt(d, parent, i),
                  t('Removed property', 'Merkmal entfernt')
                )
              }
            />
          )}

          {current !== top && (
            <button type="button" className="textButton" onClick={() => browse(current.parent!)}>
              <Icon name="back" size={15} />
              {t('Back to ', 'Zurück zu ') +
                (current.parent === top
                  ? t('overview', 'Übersicht')
                  : caption(current.parent!, locale))}
            </button>
          )}
        </>
      )}
      {extra.length > 0 && (
        <details open={raw} onToggle={(e) => setRaw(e.currentTarget.open)}>
          <summary>
            {extra.length === 1
              ? t('1 additional element preserved', '1 zusätzliches Element erhalten')
              : extra.length +
                t(' additional elements preserved', ' zusätzliche Elemente erhalten')}
          </summary>
          <p>
            {t(
              'Use All fields to edit supported values.',
              'Unter „Alle Felder“ können Sie unterstützte Werte bearbeiten.'
            )}
          </p>
          {raw && extra.map((x, i) => <pre key={i}>{JSON.stringify(x.item, null, 2)}</pre>)}
        </details>
      )}
      <div className="row gap-sm wrap guideLinks">
        <a
          className="textButton small"
          href={sourceUrl(guide.commit, guide.source)}
          target="_blank"
          rel="noreferrer"
        >
          {t('Original template', 'Originalvorlage')}
          <Icon name="external" size={13} />
        </a>
        {guide.pdf && (
          <a
            className="textButton small"
            href={sourceUrl(guide.commit, guide.pdf)}
            target="_blank"
            rel="noreferrer"
          >
            {t('Specification PDF', 'Spezifikation (PDF)')}
            <Icon name="external" size={13} />
          </a>
        )}
      </div>
    </div>
  );
}

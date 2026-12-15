import { useContext, useEffect, useMemo, useRef, useState } from 'react';
import { Input, FieldInfo } from './GuideInput';
import ParameterFields from './ParameterFields';
import {
  ancestors,
  caption,
  ensureSlot,
  fieldSearch,
  previewValue,
  targetSlot,
  type Slot,
  type GuideTree,
} from './guideTree';
import { sourceUrl } from './libraryIndex';
import { Language, useText } from './locale';
import { addField, isGroup, removeAt } from './model';
import type { Draft, Element, Mutate, PublishedGuide } from './types';
import { Control, Feedback, Icon } from './ui';
import './publishedFields.css';

const PAGE_SIZE = 40;
const RESULT_LIMIT = 50;

export function PublishedPreview({
  tree,
  guide,
  draft,
}: {
  tree: GuideTree;
  guide: PublishedGuide;
  draft: Draft;
}) {
  const locale = useContext(Language);
  const t = useText();
  const { all, top } = tree;
  const values: Slot[] = [];
  for (const slot of all) {
    if (previewValue(slot.item, locale)) values.push(slot);
    if (values.length === 5) break;
  }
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
  tree,
}: {
  tree: GuideTree;
  guide: PublishedGuide;
  draft: Draft;
  index: number;
  mutate: Mutate;
  focus: string;
}) {
  const locale = useContext(Language);
  const t = useText();
  const { top, all, missing, extra } = tree;
  const first = focus ? targetSlot(all, focus) : undefined;
  const [section, setSection] = useState(first?.parent?.key ?? '');
  const [query, setQuery] = useState('');
  const [jump, setJump] = useState<{ key: string } | undefined>(first && { key: first.key });
  const current = (section && all.find((s) => s.key === section)) || top;
  const [offset, setOffset] = useState(() =>
    first ? Math.max(0, current.slots.indexOf(first)) : 0
  );
  const start =
    Math.floor(Math.min(offset, Math.max(0, current.slots.length - 1)) / PAGE_SIZE) * PAGE_SIZE;
  const shown = current.slots.slice(start, start + PAGE_SIZE);
  const search = useMemo(() => fieldSearch(all, locale), [all, locale]);
  const panel = useRef<HTMLDivElement>(null);
  const [raw, setRaw] = useState(false);
  const needle = query.trim();
  const results = needle ? search(needle, RESULT_LIMIT + 1) : [];
  function changePage(next: number) {
    setOffset(next);
    setJump({ key: current.slots[next]?.key || '' });
  }
  function open(slot: Slot) {
    setRaw(false);
    setQuery('');
    setSection(slot.parent?.key ?? '');
    setOffset(Math.max(0, slot.parent?.slots.indexOf(slot) ?? 0));
    setJump({ key: slot.key });
  }
  function browse(slot: Slot) {
    setQuery('');
    setSection(slot.key);
    setOffset(current.parent === slot ? Math.max(0, slot.slots.indexOf(current)) : 0);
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
      setOffset(slot.parent!.slots.indexOf(slot) + 1);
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
      changePage(Math.max(0, slot.parent!.slots.indexOf(slot) - 1));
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
                : (results.length > RESULT_LIMIT ? RESULT_LIMIT + '+' : results.length) +
                  t(' matches', ' Treffer')}
            </small>
            <button className="textButton small" onClick={() => setQuery('')}>
              {t('Clear search', 'Suche löschen')}
            </button>
          </div>
          {results.slice(0, RESULT_LIMIT).map((s) => (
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
          {results.length > RESULT_LIMIT && (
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
          {current.slots.length > PAGE_SIZE && (
            <nav className="row spread wrap gap-sm" aria-label={t('Field pages', 'Feldseiten')}>
              <button
                type="button"
                className="textButton"
                disabled={start === 0}
                onClick={() => changePage(start - PAGE_SIZE)}
              >
                {t('Previous fields', 'Vorherige Felder')}
              </button>
              <small role="status">
                {start + 1}–{start + shown.length} / {current.slots.length}
              </small>
              <button
                type="button"
                className="textButton"
                disabled={start + PAGE_SIZE >= current.slots.length}
                onClick={() => changePage(start + PAGE_SIZE)}
              >
                {t('Next fields', 'Weitere Felder')}
              </button>
            </nav>
          )}
          {shown.map((slot) => {
            const name = caption(slot, locale);
            const group = isGroup(slot.field.element);
            const id = 'guide-' + slot.key.split('/').join('-');
            const kind = slot.field.element.modelType;
            const compound = !group && kind !== 'Property';
            const required = !slot.required
              ? t('Optional', 'Optional')
              : kind === 'MultiLanguageProperty'
                ? t('Required · at least one language', 'Pflicht · mindestens eine Sprache')
                : kind === 'Range'
                  ? t('Required · at least one bound', 'Pflicht · mindestens eine Grenze')
                  : t('Required', 'Pflicht');
            return (
              <div
                className="guideRow"
                role={compound ? 'group' : undefined}
                aria-label={compound ? name : undefined}
                aria-describedby={compound ? id + '-requirement' : undefined}
                key={slot.key}
                data-guide-key={slot.key}
                data-field={slot.field.element.idShort || slot.parent?.field.element.idShort}
              >
                {slot.item?.modelType === 'SubmodelElementList' &&
                  (slot.item.orderRelevant ?? true) !==
                    (slot.field.element.orderRelevant ?? true) && (
                    <Feedback
                      message={t(
                        'List ordering differs from the template. Check the original file before changing the data.',
                        'Die Listenreihenfolge weicht von der Vorlage ab. Vor Änderungen die Originaldatei prüfen.'
                      )}
                    />
                  )}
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
                    id={id}
                    slot={slot}
                    draft={draft}
                    update={(fn) => edit(slot, fn)}
                  />
                )}
                <div className="guideTools">
                  {!group && <small id={id + '-requirement'}>{required}</small>}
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

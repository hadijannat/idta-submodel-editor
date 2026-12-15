import { useContext, useEffect, useMemo, useRef, useState } from 'react';
import { EntityIdentity, ListType } from './LinkedFields';
import GuideRow from './GuideRow';
import { EntryPageRequest } from './useEntryPage';
import ParameterFields from './ParameterFields';
import PlantLinks from './PlantLinks';
import { ancestors } from './guideBindings';
import {
  caption,
  ensureSlot,
  fieldSearch,
  previewValue,
  roleOf,
  targetSlot,
  type Slot,
  type GuideTree,
} from './guideTree';
import { sourceUrl } from './libraryIndex';
import { Language, useText } from './locale';
import { addField, removeAt, lookup, partPath, textOf } from './model';
import type { Draft, Element, Mutate, PublishedGuide } from './types';
import { Feedback, Icon } from './ui';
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
  const values: { slot: Slot; value: string }[] = [];
  for (const slot of all) {
    let value = previewValue(slot.item, locale);
    if (slot.item?.modelType === 'Capability' && slot.field.roles) {
      const role = roleOf(slot.field, slot.item).selected;
      if (role === 'Required') value = t('Required', 'Benötigt');
      else if (role === 'Offered') value = t('Offered', 'Angeboten');
      else if (role === 'NotAssigned') value = t('Not assigned', 'Nicht zugeordnet');
    }
    if (value) {
      const ids = slot.item?.specificAssetIds;
      if (ids && ids.length > 2)
        value = ids.length + t(' specific asset IDs', ' spezifische Asset-IDs');
      // A reference path or value can occupy most of the entire model limit.
      // Limit the preview only. Search, editing and export keep the full text.
      if (value.length > 180) value = value.slice(0, 180).replace(/[\uD800-\uDBFF]$/, '') + '…';
      values.push({ slot, value });
    }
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
          {values.map(({ slot, value }) => (
            <div key={slot.key}>
              <dt>{caption(slot, locale)}</dt>
              <dd>{value}</dd>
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

function ChoiceHelp({ current }: { current: Slot }) {
  const locale = useContext(Language);
  const t = useText();
  const { field, slots } = current;
  function instruction() {
    if (field.protocols && current.choiceIssue === 'unknown')
      return t(
        'Check the interface semantic ID and protocol identifier in the source file. ',
        'Semantische ID der Schnittstelle und Protokollkennung in der Quelldatei prüfen. '
      );
    if (field.protocols)
      return t(
        'Choose at least one interface. Configure its endpoint, then define and link its security schemes. ',
        'Mindestens eine Schnittstelle wählen. Endpunkt konfigurieren, Sicherheitsschemata definieren und verknüpfen. '
      );
    if (field.schemes && current.choiceIssue === 'unknown')
      return t(
        'Check the custom definition in All fields. It needs its own semantic ID and a nonblank scheme property. Use a standard definition for a built-in mechanism. ',
        'Eigene Definition unter Alle Felder prüfen. Sie braucht eine eigene semantische ID und einen Schemanamen. Für bekannte Verfahren eine Standarddefinition verwenden. '
      );
    if (field.schemes)
      return t(
        'Define at least one scheme used by this interface. Store configuration only, never credentials. ',
        'Mindestens ein Schema für diese Schnittstelle definieren. Nur Einstellungen, keine Zugangsdaten speichern. '
      );
    if (field.combination)
      return t(
        'Choose one list and link at least two other schemes. ',
        'Eine Liste wählen und mindestens zwei andere Schemata verknüpfen. '
      );
    if (field.discriminator)
      return t(
        'Choose one constraint and match Constraint type to it. ',
        'Eine Bedingung wählen und den Bedingungstyp darauf abstimmen. '
      );
    if (slots.some((s) => s.field.exclusive))
      return t(
        'Choose one property representation. ',
        'Eine Darstellung für die Eigenschaft wählen. '
      );
    return t(
      'Choose one or both constraint groups. ',
      'Eine oder beide Bedingungsgruppen wählen. '
    );
  }
  // Describe each kind once even when the supplier has thousands of entries.
  const names = (field.requireAny ?? []).map((name) => {
    const row = slots.find((s) => s.field.element.idShort === name);
    return row ? caption({ ...row, ordinal: 0 }, locale) : name;
  });
  return (
    <Feedback
      kind={current.choiceIssue ? undefined : 'hint'}
      message={instruction() + names.join(' · ')}
    />
  );
}

export default function PublishedFields({
  historyStep,
  guide,
  draft,
  index,
  mutate,
  focus,
  tree,
}: {
  historyStep: number;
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
  const sm = draft.environment.submodels?.[index];
  const projectPath = guide.number === '02075' && partPath(textOf(lookup(sm, 'AutomationMLData')));
  const project =
    projectPath && draft.files.find((f) => f.path === projectPath && /\.aml$/i.test(f.path));
  const [section, setSection] = useState(first?.parent?.key ?? '');
  const [query, setQuery] = useState('');
  const [jump, setJump] = useState<{ key: string } | undefined>(first && { key: first.key });
  const current = (section && all.find((s) => s.key === section)) || top;
  const definitions = current.field.children?.[0]?.schemeReference
    ? ancestors(current)[1]
        ?.slots.find((s) => s.field.element.idShort === 'EndpointMetadata')
        ?.slots.find((s) => s.field.schemes)
    : undefined;
  const [offset, setOffset] = useState(() =>
    first ? Math.max(0, current.slots.indexOf(first)) : 0
  );
  const start =
    Math.floor(Math.min(offset, Math.max(0, current.slots.length - 1)) / PAGE_SIZE) * PAGE_SIZE;
  const shown = current.slots.slice(start, start + PAGE_SIZE);
  // A repeated ancestor can be replaced at the same ordinal on Undo or Redo,
  // even when an empty placeholder becomes a single anonymous list member.
  // Never reuse unconfirmed bytes across that ambiguous history boundary.
  const blobScope = ancestors(current).some((row) => row.ordinal) ? historyStep : 0;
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
    // A search result can point inside a shape that is unavailable while
    // a sibling is selected. Show the choice, preserving the existing values.
    slot = ancestors(slot).find((s) => !s.item && s.alternative) ?? slot;
    setRaw(false);
    if (slot.choiceIssue && !slot.field.schemeReference) {
      browse(slot);
      return;
    }
    if (slot.item?.entityType === 'SelfManagedEntity') {
      browse(slot);
      setJump({ key: slot.key });
      return;
    }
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
      ? (row.querySelector<HTMLElement>('[aria-invalid=true]:enabled') ??
        row.querySelector<HTMLElement>(
          'input:not([type=hidden]):enabled, select:enabled, textarea:enabled, button:enabled'
        ))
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
          {current === top && project && sm && (
            <PlantLinks
              key={JSON.stringify([draft.id, sm.id, project.path, project.sha256])}
              file={project}
              sm={sm}
              index={index}
              mutate={mutate}
            />
          )}
          {definitions && (
            <button type="button" className="textButton" onClick={() => browse(definitions)}>
              {t('Manage security definitions', 'Sicherheitsdefinitionen verwalten')}
            </button>
          )}
          {current.field.requireAny && <ChoiceHelp current={current} />}
          {current.field.canForm && (
            <Feedback
              kind={current.choiceIssue ? undefined : 'hint'}
              message={t(
                'Choose a payload mapping for an object, or pair a direct offset with a length. Remove the other mapping before review.',
                'Für ein Objekt eine Nutzdatenzuordnung wählen oder Offset und Länge zusammen angeben. Vor der Prüfung die andere Zuordnung entfernen.'
              )}
            />
          )}
          {current.field.requiredNames && (
            <Feedback
              kind={current.choiceIssue ? undefined : 'hint'}
              message={
                (current.choiceIssue === 'duplicate'
                  ? t('Use each name only once. ', 'Jeden Namen nur einmal verwenden. ')
                  : '') +
                (current.missingNames?.length
                  ? t(
                      'Add an entry with a specification file for each missing variable · ',
                      'Für jede fehlende Variable einen Eintrag mit Spezifikationsdatei hinzufügen · '
                    ) + current.missingNames.join(' · ')
                  : t(
                      'Include all three variables. You may add more. ',
                      'Alle drei Variablen angeben. Weitere sind möglich. '
                    ) + current.field.requiredNames.join(' · '))
              }
            />
          )}
          {current.field.children?.[0]?.memberKey && (
            <Feedback
              kind={current.choiceIssue ? undefined : 'hint'}
              message={
                current.choiceIssue
                  ? t(
                      'Check the imported rows. Each must contain one recognised AutomationML attribute. Each attribute must occur once.',
                      'Importierte Zeilen prüfen. Jede Zeile muss ein bekanntes AutomationML-Attribut enthalten. Jedes Attribut muss einmal vorkommen.'
                    )
                  : t(
                      'For each of the 21 attributes, enter its value and both ends of its relationship. Order does not matter.',
                      'Für jedes der 21 Attribute den Wert und beide Enden der Beziehung angeben. Die Reihenfolge ist beliebig.'
                    )
              }
            />
          )}
          {current.item?.modelType === 'Entity' &&
            (current.item.entityType === 'CoManagedEntity' ? (
              <p>
                {t(
                  'This entity is managed by the parent asset. Reference it by its path in this model.',
                  'Diese Entität wird vom übergeordneten Asset verwaltet. Im Modell über ihren Pfad referenzieren.'
                )}
              </p>
            ) : (
              <div data-guide-key={current.key}>
                <EntryPageRequest.Provider
                  key={current.key}
                  value={jump?.key === current.key ? jump : undefined}
                >
                  <EntityIdentity item={current.item} update={(fn) => edit(current, fn)} />
                </EntryPageRequest.Provider>
              </div>
            ))}
          {current.item && current.field.itemTypes && (
            <ListType slot={current} update={(fn) => edit(current, fn)} />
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
          {shown.map((slot) => (
            <EntryPageRequest.Provider
              value={jump?.key === slot.key ? jump : undefined}
              // A drawing can move when another row is removed or restored.
              // Keep its staged file with the named Blob in this group.
              key={
                slot.field.element.modelType === 'Blob'
                  ? JSON.stringify([current.key, blobScope, slot.item?.idShort ?? slot.key])
                  : slot.key
              }
            >
              <GuideRow
                slot={slot}
                draft={draft}
                entered={entered}
                enter={() => (slot.item ? browse(slot) : include(slot))}
                open={open}
                repeat={() => repeat(slot)}
                remove={() => remove(slot)}
                update={(fn) => edit(slot, fn)}
              />
            </EntryPageRequest.Provider>
          ))}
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

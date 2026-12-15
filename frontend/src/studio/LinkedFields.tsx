import { useText } from './locale';
import { useEntryPage } from './useEntryPage';
import type { Element, Reference } from './types';
import { ReferenceInput } from './ReferenceInput';
import { children } from './model';
import { listMember, roleOf, type Slot } from './guideTree';

type Edit = (fn: (item: Element) => void) => boolean;

export function LinkedInput({
  title,
  item,
  update,
}: {
  title: string;
  item: Element;
  update: Edit;
}) {
  const t = useText();
  const change = (key: 'first' | 'second' | 'observed') => (value?: Reference) =>
    update((next) => {
      if (value) next[key] = value;
      else delete next[key];
    });
  if (item.modelType === 'RelationshipElement')
    return (
      <div className="stack gap-sm">
        <strong>{title}</strong>
        <small>
          {t(
            'Complete both ends for a linked product. Keys stay in the order entered.',
            'Für eine Verknüpfung beide Enden angeben. Die Schlüssel bleiben in der eingegebenen Reihenfolge.'
          )}
        </small>
        <ReferenceInput
          title={t('First endpoint', 'Erster Endpunkt')}
          reference={item.first}
          onChange={change('first')}
        />
        <ReferenceInput
          title={t('Second endpoint', 'Zweiter Endpunkt')}
          reference={item.second}
          onChange={change('second')}
        />
      </div>
    );
  return (
    <div className="stack gap-sm">
      <strong>{title}</strong>
      <small>
        {t(
          'Describe the event in the model. Studio does not send or subscribe to events.',
          'Das Ereignis im Modell beschreiben. Studio sendet oder abonniert keine Ereignisse.'
        )}
      </small>
      <ReferenceInput
        title={t('Observed model path', 'Beobachteter Modellpfad')}
        reference={item.observed}
        modelOnly
        onChange={change('observed')}
      />
      <div className="cols2">
        <label className="field">
          <span>{t('Direction', 'Richtung')}</span>
          <select
            value={item.direction ?? ''}
            aria-required="true"
            onChange={(event) => {
              const value = event.target.value;
              update((next) => {
                if (value === 'input' || value === 'output') next.direction = value;
                else delete next.direction;
              });
            }}
          >
            <option value="">{t('Choose direction', 'Richtung wählen')}</option>
            <option value="input">{t('Input', 'Eingang')}</option>
            <option value="output">{t('Output', 'Ausgang')}</option>
          </select>
        </label>
        <label className="field">
          <span>{t('Event state', 'Ereignisstatus')}</span>
          <select
            value={item.state ?? ''}
            aria-required="true"
            onChange={(event) => {
              const value = event.target.value;
              update((next) => {
                if (value === 'on' || value === 'off') next.state = value;
                else delete next.state;
              });
            }}
          >
            <option value="">{t('Choose state', 'Status wählen')}</option>
            <option value="on">{t('On', 'Ein')}</option>
            <option value="off">{t('Off', 'Aus')}</option>
          </select>
        </label>
      </div>
    </div>
  );
}

export function EntityIdentity({ item, update }: { item: Element; update: Edit }) {
  const t = useText();
  const ids = item.specificAssetIds ?? [];
  const page = useEntryPage(
    ids.length,
    t('Specific IDs', 'Spezifische IDs'),
    ids.findIndex((id) => !id.name.trim() || !id.value.trim())
  );
  return (
    <fieldset ref={page.fieldset} className="referenceInput">
      <legend>{t('Asset identity', 'Asset-Identität')}</legend>
      <small>
        {t(
          'A self-managed entity needs a global asset ID or a specific ID. Clear one type before filling the other.',
          'Eine selbstverwaltete Entität benötigt eine globale oder spezifische Asset-ID. Vor dem Wechsel die bisherige Kennung entfernen.'
        )}
      </small>
      <label className="field">
        <span>{t('Global asset ID', 'Globale Asset-ID')}</span>
        <input
          disabled={ids.length > 0 && !item.globalAssetId}
          value={item.globalAssetId ?? ''}
          autoComplete="off"
          spellCheck={false}
          onChange={(event) => {
            const value = event.target.value;
            update((next) => {
              if (value) next.globalAssetId = value;
              else delete next.globalAssetId;
            });
          }}
        />
      </label>
      {page.controls}
      {ids.slice(page.start, page.end).map((entry, pos) => {
        const i = page.start + pos;
        return (
          <div className="stack gap-xs" data-entry={i} key={i}>
            <div className="cols2">
              {(['name', 'value'] as const).map((key) => (
                <label key={key} className="field">
                  <span>
                    {(key === 'name'
                      ? t('Specific ID name', 'Spezifischer ID-Name')
                      : t('Specific ID value', 'Spezifischer ID-Wert')) +
                      ' ' +
                      (i + 1)}
                  </span>
                  <input
                    value={entry[key]}
                    aria-invalid={!entry[key].trim() || undefined}
                    autoComplete="off"
                    onChange={(event) => {
                      const value = event.target.value;
                      update((next) => {
                        next.specificAssetIds![i][key] = value;
                      });
                    }}
                  />
                </label>
              ))}
            </div>
            <button
              type="button"
              className="textButton small"
              onClick={() => {
                if (
                  update((next) => {
                    next.specificAssetIds!.splice(i, 1);
                    if (!next.specificAssetIds!.length) delete next.specificAssetIds;
                  }) &&
                  ids.length > 1
                )
                  page.show(Math.min(i, ids.length - 2));
              }}
            >
              {t('Remove specific ID ', 'Spezifische ID entfernen ') + (i + 1)}
            </button>
          </div>
        );
      })}
      <button
        className="textButton small"
        type="button"
        disabled={!!item.globalAssetId}
        onClick={() => {
          if (
            update((next) => {
              (next.specificAssetIds ??= []).push({ name: '', value: '' });
            })
          )
            page.show(ids.length);
        }}
      >
        {t('Add specific ID', 'Spezifische ID hinzufügen')}
      </button>
    </fieldset>
  );
}

export function ListType({ slot, update }: { slot: Slot; update: Edit }) {
  const t = useText();
  const item = slot.item!;
  const allowed = slot.field.itemTypes!;
  const current = String(item.typeValueListElement);
  const rows = children(item);
  // Never discard entered values, model references or imported member metadata.
  const locked = rows.some((row) =>
    Object.keys(row).some((k) => k !== 'modelType' && k !== 'valueType')
  );
  return (
    <label className="field">
      <span>{t('List item type', 'Typ der Listeneinträge')}</span>
      <select
        value={current}
        disabled={locked}
        onChange={(e) => {
          const kind = e.target.value;
          if (!allowed.includes(kind)) return;
          update((next) => {
            next.typeValueListElement = kind;
            next.valueTypeListElement = 'xs:string';
            next.value = Array.from(
              { length: Math.max(rows.length, 1) },
              () => listMember(kind).element
            );
          });
        }}
      >
        {!allowed.includes(current) && <option value={current}>{current}</option>}
        {allowed.map((kind) => (
          <option key={kind}>{kind}</option>
        ))}
      </select>
      <small>
        {locked
          ? t(
              'The item type is locked while the list contains data.',
              'Der Typ ist gesperrt, solange die Liste Daten enthält.'
            )
          : t(
              'Choose one type for all entries before entering values.',
              'Vor der Eingabe einen gemeinsamen Typ auswählen.'
            )}
      </small>
    </label>
  );
}

export function CapabilityRole({ slot, update }: { slot: Slot; update: Edit }) {
  const t = useText();
  const { selected } = roleOf(slot.field, slot.item!);
  const titles: Record<string, string> = {
    Required: t('Required', 'Benötigt'),
    Offered: t('Offered', 'Angeboten'),
    NotAssigned: t('Not assigned', 'Nicht zugeordnet'),
  };
  return (
    <label className="field">
      <span>{t('Capability role', 'Rolle der Fähigkeit')}</span>
      <select
        value={selected}
        aria-invalid={selected === 'invalid'}
        onChange={(e) => {
          const role = slot.field.roles?.find((r) => r.type === e.target.value);
          update((next) => {
            const candidates = new Set(roleOf(slot.field, next).candidates);
            const qualifiers = (next.qualifiers ?? []).filter((q) => !candidates.has(q));
            if (role)
              qualifiers.push({
                ...structuredClone(role),
                kind: 'ValueQualifier',
                valueType: 'xs:boolean',
                value: 'true',
              });
            if (qualifiers.length) next.qualifiers = qualifiers;
            else delete next.qualifiers;
          });
        }}
      >
        {selected === 'invalid' && (
          <option value="invalid" disabled>
            {t('Check imported roles', 'Importierte Rollen prüfen')}
          </option>
        )}
        <option value="">{t('Default · not assigned', 'Standard · nicht zugeordnet')}</option>
        {slot.field.roles?.map((r) => (
          <option key={r.type} value={r.type}>
            {titles[r.type] ?? r.type}
          </option>
        ))}
      </select>
      <small>
        {selected === 'invalid'
          ? t(
              'The imported roles are inconsistent. Selecting a role replaces the existing role qualifiers.',
              'Importierte Rollen sind widersprüchlich. Eine Auswahl ersetzt die vorhandenen Rollenqualifikatoren.'
            )
          : t(
              'An explicit role is stored as a boolean qualifier. The default omits the role.',
              'Eine gewählte Rolle wird als boolescher Qualifikator gespeichert. Der Standard lässt die Rolle weg.'
            )}
      </small>
    </label>
  );
}

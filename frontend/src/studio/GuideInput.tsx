import { useContext, useState } from 'react';
import { FileField, ValueInput } from './Fields';
import { BlobInput } from './BlobInput';
import { CapabilityRole, LinkedInput } from './LinkedFields';
import { ReferenceInput } from './ReferenceInput';
import { validProjectMedia } from './plant';
import { outsideBounds, previewValue, schemeOptions, selectedScheme, type Slot } from './guideTree';
import { Language, useText } from './locale';
import { langValues, putFile, semantic, setText, textOf } from './model';
import type { Draft, Element, GuideField, Reference } from './types';
import { Feedback, Icon } from './ui';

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

export function Input({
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
  if (slot.field.unavailable)
    return (
      <div className="stack gap-xs">
        <strong>{title}</strong>
        <Feedback
          message={t(
            'The published text values Rack and Pinion conflict with the numeric field. Leave this optional field out.',
            'Die Textwerte Rack und Pinion widersprechen dem Zahlenfeld. Dieses optionale Feld weglassen.'
          )}
        />
        {slot.item && <small>{textOf(slot.item)}</small>}
      </div>
    );
  if (el.modelType === 'RelationshipElement' || el.modelType === 'BasicEventElement')
    return <LinkedInput item={el} title={title} update={update} />;
  if (el.modelType === 'Capability')
    return (
      <div className="stack gap-xs">
        <strong>{title}</strong>
        {slot.item && slot.field.roles ? (
          <CapabilityRole slot={slot} update={update} />
        ) : slot.item ? (
          <small>
            {t(
              'Capability declared. Its properties and relationships describe the ability.',
              'Fähigkeit deklariert. Eigenschaften und Beziehungen beschreiben sie.'
            )}
          </small>
        ) : (
          <button type="button" className="textButton" onClick={() => update(() => {})}>
            {t('Declare capability', 'Fähigkeit deklarieren')}
          </button>
        )}
      </div>
    );
  if (el.modelType === 'Blob')
    return (
      <BlobInput
        el={el}
        title={title}
        hint={slot.field.mediaHint}
        onChange={(edit) => update(edit)}
      />
    );
  if (slot.field.schemeReference) {
    const options = schemeOptions(slot);
    const chosen = selectedScheme(slot, options) ?? '';
    return (
      <div className="stack gap-xs">
        <label className="field">
          <span>{title}</span>
          <select
            id={id}
            aria-required={slot.required || undefined}
            aria-invalid={!!slot.choiceIssue}
            value={chosen}
            onChange={(event) => {
              const ref = options.get(event.target.value);
              update((next) => {
                if (ref) next.value = ref;
                else delete next.value;
              });
            }}
          >
            <option value="">{t('Select a scheme', 'Schema auswählen')}</option>
            {[...options.keys()].map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
        </label>
        {slot.choiceIssue && (
          <Feedback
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
        {el.value && <small>{previewValue(el)}</small>}
        <small>
          {t(
            'Manage schemes under Endpoint metadata → Security definitions for this interface.',
            'Schemata dieser Schnittstelle unter Endpunkt-Metadaten → Sicherheitsdefinitionen verwalten.'
          )}
        </small>
      </div>
    );
  }
  if (el.modelType === 'ReferenceElement')
    return (
      <ReferenceInput
        title={title}
        reference={el.value as Reference | undefined}
        onChange={(reference) =>
          update((next) => {
            if (reference) next.value = reference;
            else delete next.value;
          })
        }
      />
    );
  if (el.modelType === 'Range')
    return (
      <div className="cols2">
        {(['min', 'max'] as const).map((key) => (
          <label className="field" key={key}>
            <span>{title + ' · ' + key}</span>
            <input
              aria-describedby={id + '-requirement'}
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
        message={
          slot.field.plantFile && previewValue(el) && !validProjectMedia(el.contentType)
            ? t(
                'Check the declared media type of this AutomationML project.',
                'Angegebenen Medientyp dieses AutomationML-Projekts prüfen.'
              )
            : undefined
        }
        kind={
          slot.field.plantFile
            ? 'plant'
            : slot.field.requiredMedia === 'text/calendar'
              ? 'calendar'
              : 'document'
        }
        onChange={(file, url) => update((next, d) => putFile(d, next, file, url))}
      />
    );
  if (slot.field.choices) {
    const value = textOf(el);
    const invalid = el.value !== undefined && !slot.field.choices.includes(value);
    return (
      <label className="field">
        <span>{title}</span>
        <select
          id={id}
          aria-required={slot.required || undefined}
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
          {invalid && value && (
            <option value={value}>{value.trim() || t('Blank entry', 'Leerer Eintrag')}</option>
          )}
          {slot.field.choices.map((option) => (
            <option key={option}>{option}</option>
          ))}
        </select>
        {invalid && (
          <small>
            {t(
              'The imported value is outside the list. Choose a listed value.',
              'Der importierte Wert steht nicht in der Liste. Einen Listenwert wählen.'
            )}
          </small>
        )}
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
            describedBy={id + '-requirement'}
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
  if (slot.field.suggestions?.length && el.valueType === 'xs:string')
    return (
      <label className="field">
        <span>{title}</span>
        <input
          id={id}
          aria-required={slot.required || undefined}
          aria-describedby={id + '-requirement'}
          list={id + '-options'}
          value={textOf(el)}
          onChange={(e) => update((next) => setText(next, e.target.value))}
        />
        <datalist id={id + '-options'}>
          {Array.from(new Set(slot.field.suggestions)).map((option) => (
            <option value={option} key={option} />
          ))}
        </datalist>
        <small>
          {t(
            'Select a suggestion or enter your own value.',
            'Vorschlag wählen oder eigenen Wert eingeben.'
          )}
        </small>
      </label>
    );
  const constraint = slot.field.nonNegative
    ? t('Non-negative number', 'Nicht negative Zahl')
    : slot.field.canIdentifier
      ? t('CAN identifier · 0x00000000 – 0x1fffffff', 'CAN-Kennung · 0x00000000 – 0x1fffffff')
      : slot.field.bounds?.join(' – ');
  return (
    <ValueInput
      id={id}
      el={el}
      title={title}
      requiredValue={slot.required}
      hint={[slot.field.unit || note, constraint].filter(Boolean).join(' · ')}
      message={
        constraint && outsideBounds(slot.field, el)
          ? !slot.field.bounds
            ? constraint
            : ['xs:nonNegativeInteger', 'xs:unsignedShort'].includes(el.valueType ?? '')
              ? t(
                  'Enter a whole number in this range · ',
                  'Ganze Zahl in diesem Bereich eingeben · '
                ) + constraint
              : t(
                  'Enter a value in this inclusive range · ',
                  'Wert innerhalb dieser Grenzen eingeben · '
                ) + slot.field.bounds.join(' – ')
          : undefined
      }
      placeholder={formats[el.valueType || '']}
      onValue={(value) => update((next) => setText(next, value))}
    />
  );
}

export function FieldInfo({ field }: { field: GuideField }) {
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
      {field.qualityLevel && (
        <p>
          {t('Required at data quality level ', 'Erforderlich bei Datenqualitätsstufe ') +
            field.qualityLevel}
        </p>
      )}
      {field.exclusive && (
        <p>
          {t(
            'Choose at most one alternative in this group.',
            'Pro Gruppe höchstens eine Alternative wählen.'
          )}
        </p>
      )}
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

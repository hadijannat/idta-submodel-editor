// SPDX-License-Identifier: MPL-2.0
import { useId, useState } from 'react';
import { useController, useFormContext } from 'react-hook-form';
import type { ElementFormData } from '../../types/aas-elements';
import type { UIElementSchema } from '../../types/ui-schema';
import FieldGuidance from './FieldGuidance';
import './DeclarationField.css';

type Props = { path: string; schema: UIElementSchema; label: string };
type Edits = NonNullable<ElementFormData['capability']>;
type EventEdits = NonNullable<ElementFormData['event']>;

// Keep the spelling used by an individual source field, including regional tags.
function translations(values: Edits, key: keyof Edits, language: string) {
  const texts = values[key] ?? {};
  const spelling =
    Object.keys(texts).find((code) => code.toLowerCase() === language.toLowerCase()) ?? language;
  return { spelling, value: texts[spelling] };
}

function Capability({ schema, path }: Pick<Props, 'schema' | 'path'>) {
  const { control } = useFormContext();
  const { field } = useController({ control, name: path + '.capability', defaultValue: {} });
  const patch: Edits = field.value ?? {};
  const original = schema.capabilityMetadata ?? {};
  const [extra, setExtra] = useState<string[]>([]);
  const [tag, setTag] = useState('');
  const [problem, setProblem] = useState('');
  const tagId = useId();
  const available = new Map<string, string>();
  const codes = (value: Edits) => [
    ...Object.keys(value.displayName ?? {}),
    ...Object.keys(value.description ?? {}),
  ];
  for (const language of [
    ...codes(original),
    ...(schema.requiredLanguages ?? []),
    'en',
    'de',
    ...extra,
    ...codes(patch),
  ]) {
    if (!available.has(language.toLowerCase())) available.set(language.toLowerCase(), language);
  }

  function addLanguage() {
    const language = tag.trim();
    if (available.has(language.toLowerCase())) {
      setProblem('That language is already shown.');
      return;
    }
    try {
      if (!language || language.length > 255) throw new RangeError();
      Intl.getCanonicalLocales(language);
    } catch {
      setProblem('Enter a language tag such as fr or pt-BR.');
      return;
    }
    setExtra([...extra, language]);
    setTag('');
    setProblem('');
  }

  function edit(key: keyof Edits, code: string, value: string) {
    const next = { ...patch };
    const texts = { ...next[key] };
    const source = translations(original, key, code);
    if (value === (source.value ?? '')) delete texts[source.spelling];
    else texts[source.spelling] = value;
    if (Object.keys(texts).length) next[key] = texts;
    else delete next[key];
    field.onChange(next);
  }

  return (
    <>
      <p className="aas-help-text">
        Describe what this asset can do. Clearing an existing translation removes only that
        translation. Dictionary definitions stay unchanged.
      </p>
      {Array.from(available.values(), (code) => (
        <div className="aas-declaration-grid" key={code}>
          {(['displayName', 'description'] as const).map((key) => {
            const source = translations(original, key, code);
            const value = translations(patch, key, source.spelling).value ?? source.value ?? '';
            const title = key === 'displayName' ? 'Display name' : 'Description';
            const limit = key === 'displayName' ? 128 : 1023;
            const size = Array.from(value).length;
            const invalid = size > limit || (!!value && !value.trim());
            return (
              <label key={key}>
                <span>
                  {title} ({code})
                </span>
                <textarea
                  className="aas-input"
                  rows={key === 'displayName' ? 1 : 2}
                  value={value}
                  lang={code}
                  dir="auto"
                  onChange={(e) => edit(key, code, e.target.value)}
                  onBlur={field.onBlur}
                  aria-invalid={invalid || undefined}
                />
                {invalid && (
                  <span className="aas-error-message" role="alert">
                    Use up to {limit} characters, or clear this translation.
                  </span>
                )}
                {source.value && !value && <span className="aas-help-text">Removed on export</span>}
              </label>
            );
          })}
        </div>
      ))}
      {!schema.readOnly && (
        <div className="aas-declaration-language">
          <label>
            <span>Add a language</span>
            <input
              className="aas-input"
              placeholder="e.g. fr-CA"
              value={tag}
              onChange={(e) => {
                setTag(e.target.value);
                setProblem('');
              }}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  addLanguage();
                }
              }}
              aria-invalid={!!problem || undefined}
              aria-describedby={problem ? tagId : undefined}
            />
          </label>
          <button type="button" className="btn btn-secondary" onClick={addLanguage}>
            Add language
          </button>
          {problem && (
            <span className="aas-error-message" id={tagId} role="alert">
              {problem}
            </span>
          )}
        </div>
      )}
    </>
  );
}

function EventDeclaration({ schema, path }: Pick<Props, 'schema' | 'path'>) {
  const { control } = useFormContext();
  const { field } = useController({ control, name: path + '.event', defaultValue: {} });
  const edits: EventEdits = field.value ?? {};
  const current = (key: keyof EventEdits) => edits[key] ?? schema[key] ?? '';
  const limited = current('direction') === 'input';
  const unexpected = limited && !!current('maxInterval');
  const messageId = useId();
  const reference = (key: 'observed' | 'messageBroker') =>
    schema.eventReferencePaths?.[key]?.join(' › ') || schema[key];
  function edit(key: keyof EventEdits, value: string) {
    const next = { ...edits };
    if (value === (schema[key] ?? '')) delete next[key];
    else next[key] = value;
    field.onChange(next);
  }

  return (
    <>
      <p className="aas-help-text">
        These settings describe an event in the exported model. Editing them sends no messages and
        leaves the live equipment unchanged.
      </p>
      <dl className="aas-declaration-references">
        <dt>Observed</dt>
        <dd>{reference('observed') || 'No target in source'}</dd>
        {reference('messageBroker') && (
          <>
            <dt>Message broker</dt>
            <dd>{reference('messageBroker')}</dd>
          </>
        )}
        {schema.lastUpdate && (
          <>
            <dt>Last update</dt>
            <dd>{schema.lastUpdate}</dd>
          </>
        )}
      </dl>
      <div className="aas-declaration-grid">
        {(['direction', 'state'] as const).map((key) => (
          <label key={key}>
            <span>{key === 'direction' ? 'Direction' : 'Event state'}</span>
            <select
              className="aas-input"
              value={current(key)}
              onChange={(e) => edit(key, e.target.value)}
              onBlur={field.onBlur}
            >
              {!current(key) && (
                <option value="" disabled>
                  Choose a value
                </option>
              )}
              {(key === 'direction' ? ['input', 'output'] : ['on', 'off']).map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </select>
          </label>
        ))}
      </div>
      <label>
        <span>Message topic</span>
        <input
          className="aas-input"
          value={current('messageTopic')}
          onBlur={field.onBlur}
          onChange={(e) => edit('messageTopic', e.target.value)}
        />
        {Array.from(current('messageTopic')).length > 255 && (
          <span className="aas-error-message" role="alert">
            Use at most 255 characters.
          </span>
        )}
      </label>
      <div className="aas-declaration-grid">
        {(['minInterval', 'maxInterval'] as const).map((key) => (
          <label key={key}>
            <span>{key === 'minInterval' ? 'Minimum interval' : 'Maximum interval'}</span>
            <input
              className="aas-input"
              value={current(key)}
              placeholder={key === 'maxInterval' && limited ? 'Output only' : 'PT30S'}
              disabled={key === 'maxInterval' && limited && !unexpected}
              aria-invalid={(key === 'maxInterval' && unexpected) || undefined}
              aria-describedby={messageId}
              onBlur={field.onBlur}
              onChange={(e) => edit(key, e.target.value)}
            />
          </label>
        ))}
      </div>
      <div id={messageId}>
        {unexpected && (
          <p className="aas-error-message" role="alert">
            Clear the maximum interval or choose output. Only output events can have a maximum.
          </p>
        )}
        <p className="aas-help-text">
          Use an ISO 8601 duration such as PT30S for 30 seconds or PT1M30S for 90 seconds. Leave
          optional fields blank to remove them.
        </p>
      </div>
    </>
  );
}

export default function DeclarationField({ schema, label, path }: Props) {
  return (
    <fieldset className="aas-element aas-declaration" disabled={!!schema.readOnly}>
      <legend className="aas-label">
        {label} {label !== schema.idShort && <code className="aas-id-short">{schema.idShort}</code>}
      </legend>
      {schema.readOnly && <p className="aas-help-text">This template is read-only here.</p>}
      <FieldGuidance schema={schema} path={path} hideExample />
      {schema.modelType === 'Capability' ? (
        <Capability path={path} schema={schema} />
      ) : (
        <EventDeclaration path={path} schema={schema} />
      )}
    </fieldset>
  );
}

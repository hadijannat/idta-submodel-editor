import { useState } from 'react';
import { ValueInput } from './Fields';
import { useText } from './locale';
import { children, setChildren, setText } from './model';
import type { Element } from './types';
import { Control, Feedback, Icon } from './ui';

const types = [
  'string',
  'decimal',
  'integer',
  'double',
  'boolean',
  'date',
  'dateTime',
  'duration',
  'anyURI',
];

// Some published collections (e.g. 02031 ProcessParameters) intentionally
// leave their member catalogue open. Never invent parameters or semantics.
export default function ParameterFields({
  group,
  update,
  remove,
}: {
  group: Element;
  update: (edit: (parent: Element) => void, reason: string) => boolean;
  remove: (index: number) => void;
}) {
  const t = useText();
  const [name, setName] = useState('');
  const [type, setType] = useState('string');
  const [meaning, setMeaning] = useState('');
  const rows = children(group);
  const conflict = rows.some((row) => row.idShort === name);
  const valid = /^[A-Za-z][A-Za-z0-9_]{0,127}$/.test(name);
  const warning = conflict
    ? t('This name is in use.', 'Der Name ist bereits vergeben.')
    : name && !valid
      ? t(
          'Start with a letter. Use letters A–Z, digits and underscores.',
          'Mit einem Buchstaben beginnen. A–Z, Ziffern und Unterstriche verwenden.'
        )
      : '';
  return (
    <section className="stack gap-md">
      <Feedback
        kind="hint"
        message={t(
          'This group has no predefined members. Add properties agreed with your buyer. The guide cannot check their meaning.',
          'Diese Gruppe hat keine vordefinierten Felder. Mit dem Kunden abgestimmte Merkmale ergänzen. Die Bedeutung wird nicht geprüft.'
        )}
      />
      {rows.map(
        (row, i) =>
          row.modelType === 'Property' && (
            <div key={row.idShort} className="stack gap-xs">
              <ValueInput
                el={row}
                title={row.idShort!}
                id={'parameter-' + i}
                hint={row.valueType}
                onValue={(value) =>
                  update(
                    (parent) => setText(children(parent)[i], value),
                    t('Edited ', 'Geändert ') + row.idShort
                  )
                }
              />
              <div className="row spread">
                <small>{row.semanticId?.keys[0]?.value}</small>
                <Control
                  icon="delete"
                  title={t('Remove ', 'Entfernen ') + row.idShort}
                  onClick={() => remove(i)}
                />
              </div>
            </div>
          )
      )}
      <div className="cols2">
        <label className="field">
          <span>{t('Property name', 'Merkmalsname')} · idShort</span>
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            maxLength={128}
            aria-invalid={!!warning}
            autoComplete="off"
          />
        </label>
        <label className="field">
          <span>{t('Data type', 'Datentyp')}</span>
          <select value={type} onChange={(e) => setType(e.target.value)}>
            {types.map((s) => (
              <option key={s} value={s}>
                xs:{s}
              </option>
            ))}
          </select>
        </label>
      </div>
      {warning && <Feedback message={warning} />}
      <label className="field">
        <span>{t('Semantic identifier (optional)', 'Semantische Kennung (optional)')}</span>
        <input value={meaning} maxLength={2048} onChange={(e) => setMeaning(e.target.value)} />
      </label>
      <div>
        <button
          type="button"
          className="button light"
          disabled={!valid || conflict}
          onClick={() => {
            if (
              update(
                (parent) => {
                  const field: Element = {
                    modelType: 'Property',
                    idShort: name,
                    valueType: 'xs:' + type,
                  };
                  if (meaning.trim())
                    field.semanticId = {
                      type: 'ExternalReference',
                      keys: [{ type: 'GlobalReference', value: meaning.trim() }],
                    };
                  setChildren(parent, [...children(parent), field]);
                },
                t('Added ', 'Ergänzt ') + name
              )
            ) {
              setName('');
              setMeaning('');
            }
          }}
        >
          <Icon name="plus" />
          {t('Add property', 'Merkmal hinzufügen')}
        </button>
      </div>
    </section>
  );
}

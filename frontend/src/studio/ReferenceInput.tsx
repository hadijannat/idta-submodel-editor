import type { Reference } from './types';
import { useText } from './locale';
import { useEntryPage } from './useEntryPage';
import { Icon } from './ui';

const modelRoots = ['Submodel', 'AssetAdministrationShell', 'ConceptDescription'];
const fragments = [
  'SubmodelElementCollection',
  'SubmodelElementList',
  'Property',
  'MultiLanguageProperty',
  'File',
  'Blob',
  'Range',
  'ReferenceElement',
  'RelationshipElement',
  'AnnotatedRelationshipElement',
  'Entity',
  'Operation',
  'Capability',
  'BasicEventElement',
  'SubmodelElement',
  'DataElement',
  'EventElement',
];

// References are AAS data. Pasting an identifier or adding a key never fetches a target.
export function ReferenceInput({
  title,
  reference,
  modelOnly = false,
  onChange,
}: {
  title: string;
  reference?: Reference;
  modelOnly?: boolean;
  onChange: (value?: Reference) => void;
}) {
  const t = useText();
  const external = !modelOnly && reference?.type !== 'ModelReference';
  const keys = reference?.keys ?? [{ type: external ? 'GlobalReference' : 'Submodel', value: '' }];
  const page = useEntryPage(
    keys.length,
    t('Reference keys', 'Referenzschlüssel') + ' · ' + title,
    keys.findIndex((k) => !k.value.trim())
  );
  function changeKeys(next: Reference['keys']) {
    onChange({
      ...reference,
      type: external ? 'ExternalReference' : 'ModelReference',
      keys: next,
    });
  }
  return (
    <fieldset ref={page.fieldset} className="referenceInput">
      <legend>{title}</legend>
      {!modelOnly && (
        <label className="field">
          <span>{t('Reference type', 'Referenztyp')}</span>
          <select
            value={external ? 'ExternalReference' : 'ModelReference'}
            onChange={(e) => {
              const type = e.target.value;
              onChange({
                ...reference,
                type,
                keys: keys.map((key, index) => ({
                  ...key,
                  type:
                    type === 'ExternalReference'
                      ? 'GlobalReference'
                      : index === 0
                        ? 'Submodel'
                        : 'SubmodelElement',
                })),
              });
            }}
          >
            <option value="ExternalReference">{t('External identifier', 'Externe Kennung')}</option>
            <option value="ModelReference">{t('AAS model path', 'AAS-Modellpfad')}</option>
          </select>
        </label>
      )}
      {page.controls}
      {keys.slice(page.start, page.end).map((key, positionInPage) => {
        const index = page.start + positionInPage;
        const previous = keys[index - 1]?.type;
        const position = !external && previous === 'SubmodelElementList';
        const fragmentAllowed =
          index === keys.length - 1 && (previous === 'File' || previous === 'Blob');
        const choices = external
          ? index
            ? ['GlobalReference', 'FragmentReference']
            : ['GlobalReference']
          : index
            ? fragmentAllowed
              ? [...fragments, 'FragmentReference']
              : fragments
            : modelRoots;
        const change = (patch: Partial<typeof key>) =>
          changeKeys(keys.map((k, i) => (i === index ? { ...k, ...patch } : k)));
        return (
          <div className="keyParts" key={index} data-entry={index}>
            <label className="field">
              <span>{t('Key type ', 'Schlüsseltyp ') + (index + 1)}</span>
              <select
                value={key.type}
                aria-invalid={!choices.includes(key.type) || undefined}
                onChange={(e) => change({ type: e.target.value })}
              >
                {!choices.includes(key.type) && <option>{key.type}</option>}
                {choices.map((type) => (
                  <option key={type}>{type}</option>
                ))}
              </select>
              {!choices.includes(key.type) && (
                <small>
                  {t(
                    'Choose a valid key for this position.',
                    'Passenden Schlüssel für diese Position wählen.'
                  )}
                </small>
              )}
            </label>
            <label className="field">
              <span>{t('Key value ', 'Schlüsselwert ') + (index + 1)}</span>
              <input
                inputMode={position ? 'numeric' : undefined}
                aria-invalid={
                  (!!reference && !key.value.trim()) ||
                  (position && !/^[0-9]+$/.test(key.value)) ||
                  undefined
                }
                autoComplete="off"
                spellCheck={false}
                value={key.value}
                placeholder={
                  index ? t('Path segment', 'Pfadabschnitt') : t('Identifier', 'Kennung')
                }
                onChange={(e) => change({ value: e.target.value })}
              />
              {position && (
                <small>
                  {t('Enter the list index, starting at 0.', 'Listenindex ab 0 angeben.')}
                </small>
              )}
            </label>
            {index > 0 && (
              <button
                type="button"
                className="textButton small"
                onClick={() => {
                  changeKeys(keys.filter((_, i) => i !== index));
                  page.show(Math.min(index, keys.length - 2));
                }}
              >
                {t('Remove key ', 'Schlüssel entfernen ') + (index + 1)}
              </button>
            )}
          </div>
        );
      })}
      <div className="row wrap">
        <button
          type="button"
          className="textButton small"
          disabled={
            !keys[keys.length - 1]?.value.trim() ||
            keys[keys.length - 1]?.type === 'FragmentReference'
          }
          onClick={() => {
            changeKeys([
              ...keys,
              { type: external ? 'GlobalReference' : 'SubmodelElement', value: '' },
            ]);
            page.show(keys.length);
          }}
        >
          <Icon name="plus" size={15} />
          {t('Add key', 'Schlüssel hinzufügen')}
        </button>
        {reference && (
          <button type="button" className="textButton small" onClick={() => onChange()}>
            {t('Clear reference', 'Referenz löschen')}
          </button>
        )}
      </div>
      <small>
        {t(
          'Keys are read in order. Studio does not visit the target.',
          'Die Reihenfolge zählt. Studio ruft das Ziel nicht auf.'
        )}
      </small>
    </fieldset>
  );
}

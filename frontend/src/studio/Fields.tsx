import { useContext, useEffect, useMemo, useRef, useState } from 'react';
import { attachment, bytes, download, size } from './api';
import { countries, label, languageName } from './language';
import { Language, useText } from './locale';
import {
  append,
  children,
  codeOf,
  fields,
  isGroup,
  langValues,
  lookup,
  pin,
  partPath,
  putFile,
  removeAt,
  required,
  resolve,
  semantic,
  setText,
  textOf,
} from './model';
import { dialogTrigger } from './dialogTrigger';
import {
  materialValues,
  variableIssue,
  variableKey,
  quantityUnit,
  quantityUnits,
  setQuantityUnit,
} from './guided';
import { validProjectMedia } from './plant';
import ProcessVariables from './ProcessVariables';
import { Control, Drop, Feedback, FilePicker, Icon, Modal } from './ui';
import guidance from './nameplate-guidance.json';
import type { Catalogue, Draft, Element, FilePart, Mutate, Submodel } from './types';

const pages: Record<string, number> = guidance.pages;
const notes: Record<string, string[]> = guidance.notes;
const sourceURL =
  'https://github.com/admin-shell-io/submodel-templates/blob/main/published/Digital%20nameplate/4/0/IDTA%2002006-4-0_Submodel_Digital%20Nameplate.pdf';

const materialHelp: Record<string, [string, string]> = {
  MaterialType: [
    'Use the material type code from your source system.',
    'Die Materialart als Code aus dem Quellsystem übernehmen.',
  ],
  BaseUnitOfMeasure: [
    'Name the base unit used to manage stock. Add the equivalent term in each requested language.',
    'Die Basismengeneinheit für die Bestandsführung je angeforderter Sprache angeben.',
  ],
  MaterialStatus: [
    'Enter the status code used in materials management or production planning.',
    'Statuscode aus der Materialwirtschaft oder Produktionsplanung angeben.',
  ],
  Industry: [
    'Use the industry sector key from the material record.',
    'Branchenschlüssel aus dem Materialstammsatz übernehmen.',
  ],
  ProductName: [
    'Use the product name shown to the buyer. Add translations separately.',
    'Produktnamen für den Kunden angeben. Übersetzungen einzeln ergänzen.',
  ],
  MaterialNumber: [
    'Copy the full material number as text, including any leading zeros.',
    'Die vollständige Materialnummer als Text inklusive führender Nullen übernehmen.',
  ],
  Description: [
    'Enter the material short text. Keep each translation in its own language field.',
    'Materialkurztext eingeben. Jede Übersetzung in einem eigenen Sprachfeld erfassen.',
  ],
  Plant: [
    'Enter the plant identifier assigned to this material in your source system.',
    'Das Werk angeben, dem das Material im Quellsystem zugeordnet ist.',
  ],
};

export function Help({
  el,
  template,
  code,
  close,
}: {
  el: Element;
  template?: Element;
  code?: string;
  close: () => void;
}) {
  const locale = useContext(Language);
  const t = useText();
  const key = el.idShort || template?.idShort || el.modelType;
  const description =
    el.description?.find((row) => row.language === locale)?.text || el.description?.[0]?.text;
  const example = template?.qualifiers?.find((q) => q.type === 'SMT/ExampleValue')?.value;
  return (
    <Modal title={label(key, locale)} eyebrow={t('Field guide', 'Feldhilfe')} onClose={close}>
      {description && <p>{description}</p>}
      {code === '02034' && Array.isArray(materialHelp[key]) && <p>{t(...materialHelp[key])}</p>}
      {code === '02066' && key === 'comment' && (
        <p>
          {t(
            'Describe what this variable measures in your process and the period it covers. Add translations as needed.',
            'Beschreiben Sie Messgröße und Bezugszeitraum für Ihren Prozess. Ergänzen Sie bei Bedarf Übersetzungen.'
          )}
        </p>
      )}
      {code === '02066' && key === 'currentValue' && (
        <p>
          {el.valueType === 'xs:duration'
            ? t(
                'PT1H30M means one hour and thirty minutes. Use P0D for a measured zero with BaSyx. Seconds allow up to 12 fractional digits.',
                'PT1H30M steht für eine Stunde und dreißig Minuten. Für eine gemessene Null mit BaSyx P0D verwenden. Sekunden erlauben bis zu 12 Nachkommastellen.'
              )
            : t(
                'Enter a decimal with a point. Choose the measured unit only if known. This adds a QUDT supplemental reference without converting the value.',
                'Dezimalzahl mit Punkt eingeben. Nur eine bekannte Einheit wählen. Sie wird als zusätzliche QUDT-Referenz hinterlegt, ohne den Wert umzurechnen.'
              )}
        </p>
      )}
      {code === '02006' &&
        Array.isArray(notes[key]) &&
        notes[key].map((note) => (
          <p className="intro" key={note}>
            {note}
          </p>
        ))}
      <dl className="facts">
        <div>
          <dt>idShort</dt>
          <dd className="mono">{el.idShort || '—'}</dd>
        </div>
        <div>
          <dt>{t('Element', 'Element')}</dt>
          <dd>
            {el.modelType}
            {el.valueType ? ' · ' + el.valueType : ''}
          </dd>
        </div>
        {template && (
          <div>
            <dt>{t('Template', 'Vorlage')}</dt>
            <dd>
              {required(template)
                ? t('Required in this group', 'Pflichtfeld in dieser Gruppe')
                : t('Optional', 'Optional')}
            </dd>
          </div>
        )}
        {semantic(el) && (
          <div>
            <dt>{t('Semantic ID', 'Semantische ID')}</dt>
            <dd className="mono">{semantic(el)}</dd>
          </div>
        )}
        {example && (
          <div>
            <dt>{t('Example only', 'Nur ein Beispiel')}</dt>
            <dd>{example}</dd>
          </div>
        )}
      </dl>
      {code === '02006' && typeof pages[key] === 'number' && (
        <a
          href={sourceURL + '#page=' + pages[key]}
          className="textButton"
          target="_blank"
          rel="noreferrer"
        >
          IDTA 02006 v4.0 · {t('page', 'Seite')} {pages[key]}
          <Icon name="external" size={15} />
        </a>
      )}
    </Modal>
  );
}

interface ValueProps {
  el: Element;
  title: string;
  id: string;
  language?: string;
  message?: string;
  hint?: string;
  placeholder?: string;
  requiredValue?: boolean;
  describedBy?: string;
  onValue: (s: string) => void;
  onHelp?: () => void;
}
export function ValueInput({
  el,
  title,
  id,
  language = 'en',
  message,
  hint,
  placeholder,
  requiredValue,
  describedBy,
  onValue,
  onHelp,
}: ValueProps) {
  const locale = useContext(Language);
  const t = useText();
  const options = useMemo(
    () =>
      el.idShort === 'CountryCode' || el.idShort === 'CountryOfOrigin' ? countries(locale) : null,
    [locale, el.idShort]
  );
  const value = textOf(el, language);
  const attrs = {
    id,
    'aria-invalid': !!message,
    'aria-required': requiredValue || undefined,
    'aria-describedby':
      [describedBy, message && id + '-error'].filter(Boolean).join(' ') || undefined,
    value,
    onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
      onValue(e.target.value),
  };
  return (
    <div className={'field' + (message ? ' invalid' : '')} data-key={el.idShort}>
      <span className="fieldHead">
        <label htmlFor={id}>{title}</label>
        {onHelp && (
          <button
            type="button"
            className="fieldHelp"
            title={t('Field guide', 'Feldhilfe')}
            aria-label={t('About ', 'Über ') + title}
            onClick={dialogTrigger(onHelp)}
          >
            <Icon name="info" size={14} />
          </button>
        )}
        <span className="spacer" />
        <small>
          {hint || (el.modelType === 'MultiLanguageProperty' ? languageName(language, locale) : '')}
        </small>
      </span>
      {options ? (
        <select {...attrs}>
          <option value="">{t('Choose country', 'Land wählen')}</option>
          {value && !options.some((o) => o.code === value) && (
            <option value={value}>{value}</option>
          )}
          {options.map((o) => (
            <option key={o.code} value={o.code}>
              {o.name} ({o.code})
            </option>
          ))}
        </select>
      ) : el.valueType === 'xs:boolean' ? (
        <select {...attrs}>
          <option value="">—</option>
          <option value="true">{t('Yes', 'Ja')}</option>
          <option value="false">{t('No', 'Nein')}</option>
          {value && !['true', 'false'].includes(value) && <option>{value}</option>}
        </select>
      ) : (
        <input
          {...attrs}
          autoComplete="off"
          type={
            el.valueType === 'xs:date' && (!value || /^\d{4}-\d\d-\d\d$/.test(value))
              ? 'date'
              : el.valueType === 'xs:anyURI'
                ? 'url'
                : 'text'
          }
          placeholder={placeholder}
        />
      )}
      {message && (
        <small className="errorText" id={id + '-error'}>
          {message}
        </small>
      )}
    </div>
  );
}

export function FileField({
  kind = 'document',
  id,
  el,
  draft,
  title,
  onChange,
  message,
}: {
  id?: string;
  el: Element;
  draft: Draft;
  title: string;
  kind?: 'document' | 'calendar' | 'plant';
  onChange: (part?: FilePart, external?: { value: string; media: string }) => boolean;
  message?: string;
}) {
  const t = useText();
  const value = textOf(el);
  const attached = draft.files.find((f) => f.path === partPath(value));
  const calendar = kind === 'calendar';
  const plant = kind === 'plant';
  const [editing, setEditing] = useState(false);
  const [url, setUrl] = useState(value.startsWith('/') ? '' : value);
  const [media, setMedia] = useState(el.contentType || '');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const selection = useRef(0);
  useEffect(
    () => () => {
      selection.current++;
    },
    []
  );
  async function select(files: File[]) {
    if (loading) return;
    const version = ++selection.current;
    setLoading(true);
    setError('');
    try {
      const item = await attachment(files[0]);
      if (selection.current !== version) return;
      if (calendar !== (item.media === 'text/calendar') || plant !== /\.aml$/i.test(item.path)) {
        setError(
          calendar
            ? t('Select an iCalendar file (.ics).', 'Eine iCalendar-Datei (.ics) auswählen.')
            : plant
              ? t(
                  'Choose an AutomationML file (.aml).',
                  'Eine AutomationML-Datei (.aml) auswählen.'
                )
              : t(
                  'Select a PNG, JPEG, static SVG or PDF.',
                  'PNG, JPEG, statisches SVG oder PDF auswählen.'
                )
        );
        return;
      }
      if (!onChange(item)) {
        setError(
          t(
            'The draft did not accept this file. Check the current product and try again.',
            'Die Datei konnte nicht übernommen werden. Produkt prüfen und erneut versuchen.'
          )
        );
        return;
      }
      setEditing(false);
      setMedia('');
      setUrl('');
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }
  return (
    <div className="field" data-key={el.idShort}>
      <span className="fieldHead">
        <strong>{title}</strong>
      </span>
      <Drop onFiles={(files) => void select(files)}>
        <div className="attachment">
          <span className="fileTile">
            {attached &&
            ['image/png', 'image/jpeg', 'image/svg+xml'].includes(attached.media) &&
            /\.(png|jpe?g|svg)$/i.test(attached.path) ? (
              <img src={'data:' + attached.media + ';base64,' + attached.data} alt="" />
            ) : (
              <Icon name={value && !attached ? 'link' : 'image'} size={22} />
            )}
          </span>
          <div className="flex">
            <strong>
              {attached
                ? attached.path.split('/').pop()
                : value ||
                  (calendar
                    ? t('Drop an iCalendar file here', 'iCalendar-Datei hier ablegen')
                    : plant
                      ? t('Drop an AutomationML project here', 'AutomationML-Projekt hier ablegen')
                      : t('Drop a file here', 'Datei hier ablegen'))}
            </strong>
            <small>
              {attached
                ? attached.media + ' · ' + size(attached.size)
                : value.startsWith('/')
                  ? t('Missing from package', 'Fehlt im Paket')
                  : value
                    ? t('External link · not fetched', 'Externer Link · nicht geladen')
                    : calendar
                      ? 'iCalendar 2.0 · .ics · 8 MiB'
                      : plant
                        ? 'CAEX 2.15 / 3.0 · .aml · 8 MiB'
                        : t(
                            'PNG, JPEG, static SVG or PDF · 8 MiB',
                            'PNG, JPEG, statisches SVG oder PDF · 8 MiB'
                          )}
            </small>
          </div>
          <div className="row gap-xs">
            <FilePicker
              id={id}
              accept={calendar ? '.ics' : plant ? '.aml' : '.jpg,.jpeg,.svg,.png,.pdf'}
              label={
                loading
                  ? t('Checking…', 'Prüfen…')
                  : value
                    ? t('Replace', 'Ersetzen')
                    : t('Choose file', 'Datei wählen')
              }
              disabled={loading}
              onFiles={(files) => void select(files)}
            />
            {attached && (
              <Control
                icon="download"
                title={t('Download ', 'Herunterladen ') + title}
                onClick={() => download(attached.path.split('/').pop()!, bytes(attached.data))}
              />
            )}
            {value && (
              <Control
                icon="close"
                title={t('Remove ', 'Entfernen ') + title}
                disabled={loading}
                onClick={() => {
                  if (!onChange()) return;
                  setError('');
                  setEditing(false);
                  setUrl('');
                  setMedia('');
                }}
              />
            )}
          </div>
        </div>
      </Drop>
      {message && <small className="errorText">{message}</small>}
      {!editing ? (
        <button
          className="textButton small"
          disabled={loading}
          onClick={() => {
            setUrl(attached ? '' : value);
            setMedia(attached ? '' : el.contentType || '');
            setEditing(true);
            setError('');
          }}
        >
          <Icon name="link" size={14} />
          {value && !attached
            ? t('Edit link', 'Link bearbeiten')
            : t('Use an external link', 'Externen Link verwenden')}
        </button>
      ) : (
        <div className="soft stack gap-sm">
          <label className="field">
            <span>URL</span>
            <input
              type="url"
              value={url}
              placeholder="https://"
              onChange={(e) => setUrl(e.target.value)}
            />
          </label>
          <label className="field">
            <span>
              {calendar
                ? t('Media type', 'Medientyp')
                : t('Media type if known', 'Medientyp, falls bekannt')}
            </span>
            <input
              value={media}
              placeholder={calendar ? 'text/calendar' : plant ? 'application/xml' : 'image/png'}
              onChange={(e) => setMedia(e.target.value)}
            />
          </label>
          <div className="row">
            <button className="button light" onClick={() => setEditing(false)}>
              {t('Cancel', 'Abbrechen')}
            </button>
            <button
              className="button teal"
              disabled={loading}
              onClick={() => {
                if (!/^https?:\/\/[^\s]+$/i.test(url)) {
                  setError(t('Use an absolute web link.', 'Vollständigen Weblink angeben.'));
                  return;
                }
                if (calendar && media.split(';')[0].trim().toLowerCase() !== 'text/calendar') {
                  setError(
                    t(
                      'Check the file and enter its media type. iCalendar requires text/calendar.',
                      'Datei prüfen und den Medientyp eingeben. iCalendar erfordert text/calendar.'
                    )
                  );
                  return;
                }
                if (plant && !validProjectMedia(media)) {
                  setError(
                    t(
                      'Check the AutomationML media type. Leave it empty if unknown.',
                      'Medientyp der AutomationML-Datei prüfen. Falls unbekannt, leer lassen.'
                    )
                  );
                  return;
                }
                if (!onChange(undefined, { value: url, media })) {
                  setError(
                    t(
                      'The link could not be saved. Check the current draft.',
                      'Der Link konnte nicht gespeichert werden. Entwurf prüfen.'
                    )
                  );
                  return;
                }
                setEditing(false);
                setError('');
              }}
            >
              {t('Apply link', 'Link übernehmen')}
            </button>
          </div>
        </div>
      )}
      <Feedback message={error} />
    </div>
  );
}

interface TreeProps {
  draft: Draft;
  catalogue: Catalogue;
  index: number;
  mutate: Mutate;
  initialSearch?: string;
}
interface RowProps extends TreeProps {
  el: Element;
  template?: Element;
  path: number[];
  query: string;
  caption?: string;
  canRemove?: boolean;
}
function fieldMatches(node: Element, needle: string) {
  return [
    node.idShort,
    semantic(node),
    textOf(node),
    ...(node.modelType === 'Range' ? [node.min, node.max] : []),
    node.modelType,
    ...langValues(node).map((v) => v.text),
    ...(['en', 'de'] as const).map((lang) => label(node.idShort || '', lang)),
  ]
    .join(' ')
    .toLowerCase()
    .includes(needle);
}

function TreeRow(props: RowProps) {
  const { draft, catalogue, index, mutate, el, template, path, query, caption, canRemove } = props;
  const t = useText();
  const locale = useContext(Language);
  const [guide, setGuide] = useState(false);
  const [extra, setExtra] = useState<string[]>([]);
  const [lang, setLang] = useState('');
  const key = el.idShort || template?.idShort || caption || el.modelType;
  const title = label(key, locale);
  const sm = draft.environment.submodels![index];
  const code = codeOf(catalogue, sm);
  const id = 'element-' + index + '-' + path.join('-');
  const group = path.length === 2 ? children(sm)[path[0]] : undefined;
  const variable =
    code === '02066' && group && template
      ? lookup(pin(catalogue, code), group.idShort || '')
      : undefined;
  const unit =
    variable && key === 'currentValue' && el.valueType === 'xs:decimal'
      ? quantityUnit(el)
      : undefined;
  const issue = variable && group ? variableIssue(group, variable, key) : undefined;
  const guidance =
    issue === 'key'
      ? t('Use the standard key ', 'Standardkürzel verwenden · ') + variableKey(variable!)
      : issue === 'duration'
        ? t(
            'Enter a duration such as PT1H30M. Use at most 12 fractional digits for seconds.',
            'Eine Dauer wie PT1H30M eingeben. Sekunden mit höchstens 12 Nachkommastellen angeben.'
          )
        : issue === 'decimal'
          ? t('Enter a decimal such as 125.5.', 'Dezimalzahl mit Punkt eingeben, z. B. 125.5.')
          : undefined;
  const example =
    variable && key === 'currentValue'
      ? el.valueType === 'xs:duration'
        ? 'PT1H30M'
        : '125.5'
      : undefined;
  function update(change: (next: Element, d: Draft) => void, reason?: string) {
    return mutate(
      (d) => {
        const current = resolve(d.environment.submodels![index], path);
        if (!current) throw new Error('This field is no longer available.');
        change(current, d);
      },
      reason || t('Edited ', 'Geändert ') + title
    );
  }
  const activeSearch = query && path.length && fieldMatches(el, query) ? '' : query;
  const matching = !activeSearch || fields(el).some(({ node }) => fieldMatches(node, activeSearch));
  if (!matching) return null;
  const kid = children(el),
    spec = template ? children(template) : [];
  const isList = el.modelType === 'SubmodelElementList';
  const unused = isList
    ? []
    : spec.filter((e) => !!e.idShort && !kid.some((item) => item.idShort === e.idShort));
  const remove = canRemove ? (
    <Control
      icon="delete"
      title={t('Remove ', 'Entfernen ') + title}
      onClick={() =>
        mutate(
          (d) =>
            removeAt(
              d,
              resolve(d.environment.submodels![index], path.slice(0, -1))!,
              path[path.length - 1]
            ),
          t('Removed ', 'Entfernt ') + title
        )
      }
    />
  ) : null;
  const content = (
    <>
      {kid.map((child, i) => {
        const childSpec = isList ? spec[0] : spec.find((e) => e.idShort === child.idShort);
        return (
          <TreeRow
            key={(isList ? kid.length + '-' : '') + i + '-' + (child.idShort ?? child.modelType)}
            {...props}
            query={activeSearch}
            el={child}
            template={childSpec}
            caption={isList ? title + ' ' + (i + 1) : undefined}
            path={[...path, i]}
            canRemove={
              !!template &&
              (isList
                ? kid.length > 1
                : !!childSpec &&
                  !required(childSpec) &&
                  (isGroup(child) || child.modelType === 'File'))
            }
          />
        );
      })}
      {isList && spec[0] && (
        <button
          className="textButton"
          onClick={() =>
            update((e) => append(e, spec[0]), t('Added an item to ', 'Eintrag ergänzt in ') + title)
          }
        >
          <Icon name="plus" size={16} />
          {t('Add item', 'Eintrag hinzufügen')}
        </button>
      )}
      {unused.length > 0 && !(code === '02066' && path.length === 0) && (
        <label className="field">
          <span>
            {t('Add an optional field or group', 'Optionales Feld oder Gruppe hinzufügen')}
          </span>
          <select
            value=""
            onChange={(e) => {
              if (!e.target.value) return;
              const value = unused[Number(e.target.value)];
              if (!value) return;
              update(
                (node) => {
                  append(node, value);
                  // Restore a missing standard key only by explicit user action.
                  if (code === '02066' && value.idShort === 'key' && textOf(value))
                    setText(lookup(node, 'key')!, textOf(value));
                },
                t('Added ', 'Ergänzt ') + value.idShort
              );
            }}
          >
            <option value="">{t('Choose a field…', 'Feld auswählen…')}</option>
            {unused.map((u, i) => (
              <option key={i} value={i}>
                {label(u.idShort!, locale)}
              </option>
            ))}
          </select>
        </label>
      )}
    </>
  );
  if (el.modelType === 'Submodel') return <div className="stack gap-md">{content}</div>;
  const guideDialog = guide && (
    <Help el={el} template={template} code={code} close={() => setGuide(false)} />
  );
  if (isGroup(el))
    return (
      <div className="groupRow">
        <details open={!!query || required(template) || path.length > 1 || code === '02066'}>
          <summary id={id}>
            <Icon name="right" size={15} />
            {code === '02066' && template && (
              <span className="variableCode">{variableKey(template)}</span>
            )}
            <strong>{title}</strong>
            <span className="count">
              {code === '02066' && template
                ? spec.filter((child) => !variableIssue(el, template, child.idShort!)).length +
                  ' / ' +
                  spec.length
                : kid.length}
            </span>
          </summary>
          <div className="stack gap-md treeBranch">
            {content}
            <div className="row spread">
              <button className="textButton small" onClick={dialogTrigger(() => setGuide(true))}>
                <Icon name="info" size={15} />
                {t('Field guide', 'Feldhilfe')}
              </button>
              {remove}
            </div>
          </div>
        </details>
        {guideDialog}
      </div>
    );
  const values = langValues(el);
  const langs = Array.from(
    new Set([
      ...values.map((v) => v.language),
      ...extra,
      ...(!values.length && !extra.length ? ['en'] : []),
    ])
  );
  return (
    <div className="treeField" data-tree={id}>
      {['Property', 'MultiLanguageProperty'].includes(el.modelType) ? (
        <div className="stack gap-xs">
          {(el.modelType === 'MultiLanguageProperty' ? langs : ['en']).map((language) => (
            <ValueInput
              key={language}
              id={id + '-' + language}
              onHelp={() => setGuide(true)}
              el={el}
              title={title + (required(template) ? ' *' : '')}
              language={language}
              message={guidance}
              hint={
                variable && key === 'currentValue'
                  ? el.valueType
                  : variable && key === 'key'
                    ? variableKey(variable)
                    : code === '02034' && key === 'MaterialNumber'
                      ? t('Keep leading zeros', 'Führende Nullen erhalten')
                      : undefined
              }
              placeholder={example}
              onValue={(value) => {
                if (!value && el.modelType === 'MultiLanguageProperty' && !extra.includes(language))
                  setExtra([...extra, language]);
                update((node) => setText(node, value, language));
              }}
            />
          ))}
          {variable &&
            key === 'currentValue' &&
            el.valueType === 'xs:decimal' &&
            /^[+-]?\d+\.$/.test(textOf(el)) && (
              <div className="stack gap-xs">
                <small>
                  {t(
                    'This XML decimal is valid, but the AAS checker requires a digit after the point. For a whole number you can remove the point.',
                    'Diese XML-Dezimalzahl ist gültig. Die AAS-Prüfung benötigt eine Ziffer nach dem Punkt. Bei einer ganzen Zahl können Sie den Punkt entfernen.'
                  )}
                </small>
                <button
                  type="button"
                  className="textButton"
                  onClick={() => {
                    if (update((node) => setText(node, textOf(node).slice(0, -1)))) {
                      document.getElementById(id + '-en')?.focus();
                    }
                  }}
                >
                  {t('Remove trailing point', 'Punkt am Ende entfernen')}
                </button>
              </div>
            )}
          {unit === null ? (
            <small>
              {t(
                'Existing supplemental references retained. See Technical details.',
                'Vorhandene zusätzliche Referenzen bleiben erhalten. Siehe Technische Details.'
              )}
            </small>
          ) : (
            unit !== undefined && (
              <label className="field">
                <span>
                  {t('Quantity unit', 'Mengeneinheit')} · {variableKey(variable!)}
                </span>
                <select
                  value={unit}
                  onChange={(event) => {
                    const value = event.target.value;
                    update(
                      (node) => setQuantityUnit(node, value),
                      t('Updated unit', 'Einheit aktualisiert')
                    );
                  }}
                >
                  <option value="">{t('Unspecified', 'Keine Angabe')}</option>
                  {quantityUnits.map(([id, en, de]) => (
                    <option key={id} value={id}>
                      {t(en, de)}
                    </option>
                  ))}
                </select>
              </label>
            )
          )}
          {el.modelType === 'MultiLanguageProperty' && (
            <div className="row gap-xs">
              <input
                className="languageCode"
                aria-label={t('Language code for ', 'Sprachcode für ') + title}
                placeholder="de"
                maxLength={6}
                value={lang}
                onChange={(e) => setLang(e.target.value)}
              />
              <button
                className="textButton small"
                disabled={!/^[a-z]{2,3}(-[A-Z]{2})?$/.test(lang) || langs.includes(lang)}
                onClick={() => {
                  setExtra([...extra, lang]);
                  setLang('');
                }}
              >
                <Icon name="plus" size={14} />
                {t('Add language', 'Sprache ergänzen')}
              </button>
            </div>
          )}
        </div>
      ) : el.modelType === 'File' ? (
        <FileField
          title={title}
          el={el}
          draft={draft}
          onChange={(part, external) => update((node, d) => putFile(d, node, part, external))}
        />
      ) : el.modelType === 'Range' ? (
        <div className="cols2">
          {(['min', 'max'] as const).map((bound) => (
            <label key={bound} className="field">
              <span>
                {title} · {bound}
              </span>
              <input
                value={el[bound] ?? ''}
                onChange={(e) =>
                  update((next) => {
                    if (e.target.value) next[bound] = e.target.value;
                    else delete next[bound];
                  })
                }
              />
            </label>
          ))}
        </div>
      ) : (
        <details className="readOnly">
          <summary>
            {title} · {t('Preserved · inspect', 'Erhalten · anzeigen')}
          </summary>
          <pre>{JSON.stringify(el, null, 2)}</pre>
        </details>
      )}
      {remove}
      {guideDialog}
    </div>
  );
}

export function AllFields(props: TreeProps) {
  const { draft, catalogue, index, initialSearch } = props;
  const t = useText();
  const [query, setQuery] = useState(initialSearch || '');
  const sm = draft.environment.submodels?.[index] as Submodel | undefined;
  if (!sm)
    return (
      <Feedback
        message={t(
          'This shell has no local submodel. Add one to continue.',
          'Diese Shell hat kein lokales Teilmodell. Bitte eines hinzufügen.'
        )}
        kind="hint"
      />
    );
  const code = codeOf(catalogue, sm);
  const source = pin(catalogue, code);
  const needle = query.trim().toLowerCase();
  const matches = fields(sm).filter(({ node }) => fieldMatches(node, needle));
  return (
    <div className="stack">
      {code === '02034' && source && (
        <section className="guidedPanel">
          <div className="guidedHeading">
            <h3>{t('Material record', 'Materialstamm')}</h3>
            <span>
              {materialValues(sm, source)} /{' '}
              {children(lookup(source, 'MaterialSystemProperties')!).length}{' '}
              {t('filled', 'ausgefüllt')}
            </span>
          </div>
          {sm.idShort !== source.idShort && (
            <div className="stack gap-xs">
              <p>
                {t(
                  'The submodel name must match IDTA 02034.',
                  'Der Teilmodellname muss IDTA 02034 entsprechen.'
                )}
              </p>
              <button
                type="button"
                className="button light"
                onClick={() =>
                  props.mutate(
                    (d) => {
                      d.environment.submodels![index].idShort = source.idShort;
                    },
                    t(
                      'Restored material submodel name',
                      'Material-Teilmodellname wiederhergestellt'
                    )
                  )
                }
              >
                {t('Use ', 'Übernehmen · ')}
                {source.idShort}
              </button>
            </div>
          )}
          <p>
            {t(
              'Use the codes from your ERP, PDM or PIM system. Keep leading zeros in the material number. The collection is required and each field is optional. Add translations for the unit, product name and description as needed.',
              'Verwenden Sie die Schlüssel aus ERP, PDM oder PIM. Führende Nullen der Materialnummer beibehalten. Die Gruppe ist erforderlich, alle Felder sind optional. Einheit, Produktname und Beschreibung können mehrsprachig sein.'
            )}
          </p>
          <p>
            <strong>{t('Before delivery', 'Vor der Lieferung')}</strong>
            {' · '}
            {t(
              'The 1.0.1 template and PDF use different IDs for the submodel, base unit and industry. Compare the IDs in Review package.',
              'Vorlage 1.0.1 und PDF verwenden unterschiedliche IDs für Teilmodell, Basismengeneinheit und Branche. Unter „Paket prüfen“ vergleichen.'
            )}
          </p>
        </section>
      )}
      {code === '02066' && source && (
        <ProcessVariables
          model={sm}
          spec={source}
          index={index}
          mutate={props.mutate}
          clearFilter={() => setQuery('')}
        />
      )}
      {(code !== '02066' || !!children(sm).length || !!query) && (
        <label className="search">
          <Icon name="search" />
          <input
            type="search"
            aria-label={t('Search fields', 'Felder suchen')}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={t(
              'Find a field, value or semantic ID',
              'Feld, Wert oder semantische ID suchen'
            )}
          />
        </label>
      )}
      {code !== '02034' && code !== '02066' && (
        <div className="fieldNotice">
          {t(
            '* Required in this group. Complex references are preserved for inspection.',
            '* Pflichtfeld in dieser Gruppe. Komplexe Referenzen bleiben zur Ansicht erhalten.'
          )}
        </div>
      )}
      {needle && !matches.length ? (
        <Feedback
          message={t(
            'No matching fields in this submodel.',
            'Keine passenden Felder im Teilmodell.'
          )}
          kind="hint"
        />
      ) : (
        <TreeRow {...props} el={sm} path={[]} query={needle} template={pin(catalogue, code)} />
      )}
    </div>
  );
}

export function FieldGuide({
  draft,
  code,
  catalogue,
  id,
  close,
}: {
  draft: Draft;
  code: '02006';
  catalogue: Catalogue;
  id: string;
  close: () => void;
}) {
  const spec = lookup(pin(catalogue, code), id);
  const el =
    lookup(
      draft.environment.submodels?.find((s) => codeOf(catalogue, s) === code),
      id
    ) ?? spec;
  return el ? <Help el={el} template={spec} code={code} close={close} /> : null;
}

import { useContext, useEffect, useMemo, useState } from 'react';
import { plateLanguages, requiresProductLink } from './buyerRequest';
import { guideTree } from './guideTree';
import { fieldLocation, indexIssues, missingTemplate } from './issueTarget';
import { indexIdentities, quickIssues } from './productChecks';
import PublishedFields, { PublishedPreview } from './PublishedFields';
import { AllFields, FieldGuide, ValueInput } from './Fields';
import { FileField } from './FileField';
import { label, titles } from './language';
import { Language, useText } from './locale';
import {
  assureField,
  changeId,
  children,
  codeOf,
  langValues,
  includesTemplate,
  lookup,
  makeShell,
  nameplate,
  pin,
  putFile,
  removeAt,
  setText,
  shellOf,
  subRef,
  textOf,
  titleFor,
  uuid,
} from './model';
import { dialogTrigger } from './dialogTrigger';
import { Control, Icon, Modal } from './ui';
import { Preview, GuidedPreview } from './ProductPreview';
import type { Catalogue, Code, Draft, Mutate, Screen } from './types';

interface Props {
  draft: Draft;
  drafts: Draft[];
  catalogue: Catalogue;
  mutate: Mutate;
  index: number;
  setIndex: (value: number) => void;
  screen: Screen;
  go: (screen: Screen, key?: string) => void;
  focus: { key: string; sequence: number };
  onAdd: (code?: Code) => void;
  onBuyer: () => void;
  onSource: () => void;
  onInspect: () => void;
  onReview: () => void;
  onHistory: () => void;
  onCopy: () => void;
  onEdit: (d: Draft) => void;
  historyStep: number;
  undo?: () => void;
  redo?: () => void;
}

export default function Editor(props: Props) {
  const {
    draft: d,
    drafts,
    catalogue,
    mutate,
    index,
    setIndex,
    screen,
    go,
    focus: focusRequest,
    onAdd,
    onBuyer,
    onSource,
    onInspect,
    onReview,
    onHistory,
    onCopy,
    onEdit,
    undo,
    redo,
  } = props;
  const locale = useContext(Language);
  const t = useText();
  const [guide, setGuide] = useState('');
  const [sourceOpen, setSourceOpen] = useState(false);
  const [langs, setLangs] = useState<string[]>([]);
  const [askRemove, setAskRemove] = useState(false);
  const [showExtra, setShowExtra] = useState(false);
  const focus = focusRequest.key;
  const sm = d.environment.submodels?.[index];
  const np = nameplate(d);
  const code = codeOf(catalogue, sm);
  const isNameplate = sm === np && !!np;
  const templates = Object.values(catalogue);
  const entry = code && catalogue[code];
  const published = entry && 'key' in entry ? entry : undefined;
  const title = entry ? titles(entry)[locale === 'en' ? 0 : 1] : titleFor(catalogue, sm);
  const tabs: [Screen, string][] = isNameplate
    ? [
        ['maker', t('Manufacturer', 'Hersteller')],
        ['product', t('Product', 'Produkt')],
        ['files', t('Files', 'Dateien')],
        ['identity', t('Identifiers', 'Kennungen')],
        ['fields', t('All fields', 'Alle Felder')],
      ]
    : [
        [
          'fields',
          published ? t('Guided fields', 'Geführte Eingabe') : t('All fields', 'Alle Felder'),
        ],
        ...(published ? [['structure', t('All fields', 'Alle Felder')] as [Screen, string]] : []),
        ['identity', t('Identifiers', 'Kennungen')],
      ];
  const selected = tabs.some(([id]) => id === screen) ? screen : 'fields';
  const owners = useMemo(() => indexIdentities(drafts), [drafts]);
  const tree = useMemo(
    () => (sm && published?.plan ? guideTree(published.plan.root, sm, index) : undefined),
    [sm, published, index]
  );
  const issues = useMemo(
    () => indexIssues(quickIssues(d, owners, catalogue, tree)),
    [d, owners, catalogue, tree]
  );
  const shell = shellOf(d);
  const row = d.sourceRow;
  const postalIndex =
    row?.columns.findIndex((key) =>
      ['postal_code', 'plz', 'postalcode', 'postal code'].includes(key.toLowerCase())
    ) ?? -1;
  const suggested = postalIndex >= 0 && row?.cells[postalIndex];
  const sourceCity =
    row?.columns.findIndex((key) =>
      ['city_en', 'cityname', 'city', 'ort', 'stadt'].includes(key.toLowerCase())
    ) ?? -1;
  const productLanguages = Array.from(
    new Set([
      'en',
      ...(d.buyer?.languages ?? []),
      ...plateLanguages(d.buyer, 'TypeNameOfProduct'),
      ...langValues(lookup(np, 'TypeNameOfProduct')).map((item) => {
        const [language, ...suffix] = item.language.split('-');
        return [
          language.toLowerCase(),
          ...suffix.map((s) => (s.length === 2 ? s.toUpperCase() : s)),
        ].join('-');
      }),
      ...langs,
    ])
  );
  const hasMarkings = !!lookup(np, 'Markings');
  const phase = tabs.findIndex(([id]) => id === selected);
  function issueAction(key: string) {
    const missing = missingTemplate(catalogue, key);
    if (missing) return dialogTrigger(() => onAdd(missing));
    if (key === 'source') return dialogTrigger(() => setSourceOpen(true));
    return () => jump(key);
  }
  function jump(key: string) {
    const target = fieldLocation(d, catalogue, key);
    if (target.index !== undefined) setIndex(target.index);
    go(target.screen, target.key);
  }
  useEffect(() => {
    if (!focus) return;
    const id = focus
      .replace(/^submodels\[\d+\]\.(?!id$)/, '')
      .split('.')
      .pop();
    const input = /^element-\d+(?:-\d+)+$/.test(focus)
      ? document.getElementById(focus) ||
        document.querySelector<HTMLElement>(
          '[data-tree="' + focus + '"] input:not([hidden]), [data-tree="' + focus + '"] select'
        )
      : document.getElementById('studio-' + focus) || document.getElementById('studio-' + id);
    if (input) {
      for (
        let group = input.closest('details');
        group;
        group = group.parentElement?.closest('details') ?? null
      )
        group.open = true;
      // Finish the jump before focus so the user's next click stays on its target.
      input.scrollIntoView({ block: 'center', behavior: 'instant' });
      input.focus({ preventScroll: true });
    }
  }, [focus, focusRequest, selected, hasMarkings]);
  function updateField(key: string, value: string, language = 'en') {
    if (key === 'TypeNameOfProduct' && !value && !langs.includes(language))
      setLangs([...langs, language]);
    mutate(
      (next) => {
        const el = assureField(next, catalogue, key);
        setText(el, value, language);
      },
      t('Edited ', 'Geändert ') + label(key, locale)
    );
  }
  function input(
    key: string,
    opts: { language?: string; placeholder?: string; hint?: string; alias?: string } = {}
  ): React.ReactElement {
    const el = lookup(np, key) ?? lookup(pin(catalogue, '02006'), key)!;
    const language = opts.language ?? 'en';
    if (!opts.language && el.modelType === 'MultiLanguageProperty') {
      const requested = plateLanguages(d.buyer, key);
      const extra = requested.filter((code) => code !== 'en');
      if (extra.length)
        return (
          <div key={key} className="stack gap-md">
            {input(key, { ...opts, language: 'en' })}
            {extra.map((code) =>
              input(key, { language: code, alias: label(key, locale) + ' · ' + code.toUpperCase() })
            )}
          </div>
        );
    }
    const fieldKey = key === 'TypeNameOfProduct' || language !== 'en' ? key + '.' + language : key;
    const error = issues.first.get(fieldKey);
    return (
      <ValueInput
        key={fieldKey}
        id={'studio-' + fieldKey}
        title={opts.alias || label(key, locale)}
        el={el}
        hint={opts.hint}
        language={language}
        placeholder={opts.placeholder}
        message={
          error ? (locale === 'de' ? label(key, locale) + ' prüfen.' : error.message) : undefined
        }
        onValue={(v) => updateField(key, v, language)}
        onHelp={() => setGuide(key)}
      />
    );
  }
  function file(key: string) {
    const el = lookup(np, key) ?? lookup(pin(catalogue, '02006'), key)!;
    return (
      <FileField
        id={'studio-' + key}
        title={label(key, locale)}
        el={el}
        draft={d}
        message={issues.first.get(key)?.message}
        onChange={(part, external) =>
          mutate(
            (next) => putFile(next, assureField(next, catalogue, key), part, external),
            t('Updated ', 'Geändert ') + label(key, locale)
          )
        }
      />
    );
  }
  function idInput(
    key: string,
    title: string,
    value: string | undefined,
    part: number | 'asset' | 'shell'
  ) {
    const error = issues.first.get(key);
    return (
      <div key={key} className={'field' + (error ? ' invalid' : '')}>
        <div className="fieldHead">
          <label htmlFor={'studio-' + key}>{title}</label>
          <span className="spacer" />
          <button
            className="textButton small"
            onClick={() =>
              mutate((next) => changeId(next, part, uuid()), t('Generated ', 'Erstellt ') + title)
            }
          >
            <Icon name="refresh" size={14} />
            {t('New ID', 'Neue ID')}
          </button>
        </div>
        <input
          id={'studio-' + key}
          className="mono"
          value={value ?? ''}
          onChange={(e) =>
            mutate(
              (next) => changeId(next, part, e.target.value),
              t('Edited ', 'Geändert ') + title
            )
          }
        />
        {error && <small className="errorText">{error.message}</small>}
      </div>
    );
  }
  const checks = [
    { name: t('Template fields', 'Vorlagenfelder'), group: 'template', action: () => go('fields') },
    {
      name: d.buyer ? d.buyer.name + ' · v' + d.buyer.version : t('Buyer request', 'Kundenanfrage'),
      group: 'buyer',
      action: dialogTrigger(onBuyer),
    },
    { name: t('Product IDs', 'Produkt-IDs'), group: 'identity', action: () => go('identity') },
    {
      name: t('Attachments', 'Anhänge'),
      group: 'files',
      action: () => go(isNameplate ? 'files' : 'fields'),
    },
    {
      name: t('Package contents', 'Paketinhalt'),
      group: 'inspect',
      action: dialogTrigger(onInspect),
    },
  ];
  const otherArrays = d.environment.submodels ?? [];
  const reviewNext = selected === 'identity' || selected === 'fields' || selected === 'structure';
  const nextTab = reviewNext ? dialogTrigger(onReview) : () => go(tabs[phase + 1][0]);
  return (
    <main className="container editor">
      <nav className="crumbs" aria-label={t('Product controls', 'Produktaktionen')}>
        <span className="productSelect">
          <Icon name="cube" size={17} />
          <select
            aria-label={t('Switch product', 'Produkt wechseln')}
            value={d.id}
            onChange={(e) => onEdit(drafts.find((item) => item.id === e.target.value)!)}
          >
            {drafts.map((item) => (
              <option key={item.id} value={item.id}>
                {item.label}
              </option>
            ))}
          </select>
        </span>
        {d.example && <span className="badge neutral">{t('Example', 'Beispiel')}</span>}
        <span className="spacer" />
        <Control
          title={t('Undo', 'Rückgängig')}
          icon="undo"
          disabled={!undo}
          onClick={() => undo?.()}
        />
        <Control
          title={t('Redo', 'Wiederholen')}
          icon="redo"
          disabled={!redo}
          onClick={() => redo?.()}
        />
        <span className="separator" />
        <Control title={t('History', 'Verlauf')} icon="history" onClick={dialogTrigger(onHistory)}>
          <span className="desktopOnly">{t('History', 'Verlauf')}</span>
        </Control>
        <Control
          title={t('Duplicate product', 'Produkt duplizieren')}
          icon="copy"
          onClick={dialogTrigger(onCopy)}
        >
          <span className="desktopOnly">{t('Duplicate', 'Duplizieren')}</span>
        </Control>
      </nav>
      <div className="pageHeading">
        <div>
          <div className="overline">
            {code
              ? 'IDTA ' +
                catalogue[code].number +
                '  ·  ' +
                t('Version ', 'Version ') +
                catalogue[code].version
              : t('Imported model', 'Importiertes Modell')}
          </div>
          <h1 id="studio-heading" tabIndex={-1}>
            {title}
          </h1>
        </div>
        <div className="row wrap gap-sm">
          {otherArrays.length > 1 && (
            <select
              className="compact"
              aria-label={t('Switch submodel', 'Teilmodell wechseln')}
              value={index}
              onChange={(e) => {
                const i = Number(e.target.value);
                setIndex(i);
                go(otherArrays[i] === np ? 'maker' : 'fields');
              }}
            >
              {otherArrays.map((model, i) => (
                <option key={i} value={i}>
                  {titleFor(catalogue, model)}
                </option>
              ))}
            </select>
          )}
          {templates.some((temp) => !includesTemplate(otherArrays, temp)) && (
            <button className="button light" onClick={dialogTrigger(onAdd)}>
              <Icon name="plus" size={16} />
              {t('Add submodel', 'Teilmodell ergänzen')}
            </button>
          )}
          {isNameplate && (
            <button className="button light" onClick={dialogTrigger(onSource)}>
              <Icon name="file" size={16} />
              {t('Use a datasheet', 'Datenblatt nutzen')}
            </button>
          )}
        </div>
      </div>
      <div className="workspaceGrid">
        <section className="card work">
          <nav className="tabs" aria-label={t('Editing sections', 'Bearbeitungsbereiche')}>
            {tabs.map(([id, text]) => (
              <button
                key={id}
                aria-current={selected === id ? 'page' : undefined}
                onClick={() => go(id)}
              >
                {text}
                {issues.counts.has(id) && (
                  <span className="count warn">{issues.counts.get(id)}</span>
                )}
              </button>
            ))}
          </nav>
          <div className="formBody stack">
            {!!d.importIssues?.length && (
              <div className="callout amberBox">
                <Icon name="alert" />
                <div>
                  <strong>{t('Check the imported row', 'Importierte Zeile prüfen')}</strong>
                  {d.importIssues.map((p, i) => (
                    <p key={i}>{p}</p>
                  ))}
                  <button
                    className="textButton"
                    onClick={() =>
                      mutate(
                        (next) => {
                          delete next.importIssues;
                        },
                        t('Confirmed source row', 'Quellzeile bestätigt')
                      )
                    }
                  >
                    {t('I reviewed these values', 'Werte geprüft')}
                    <Icon name="check" size={15} />
                  </button>
                </div>
              </div>
            )}
            {selected === 'maker' && (
              <>
                <div>
                  <h2>{t('Manufacturer details', 'Herstellerangaben')}</h2>
                  <p className="intro">
                    {t(
                      'These fields are required for this nameplate.',
                      'Diese Felder sind für das Typenschild erforderlich.'
                    )}
                  </p>
                </div>
                {input('ManufacturerName', {
                  placeholder: t('Registered company name', 'Eingetragener Firmenname'),
                })}
                <div className="row address">
                  {input('PostalCode', { placeholder: t('e.g. 52062', 'z. B. 52062') })}
                  {input('CityName', { placeholder: t('City or town', 'Ort') })}
                </div>
                {input('CountryCode', { hint: t('Two-letter code', 'Zweistelliger Code') })}
                {row && (
                  <div className="callout">
                    <Icon name="table" />
                    <div className="flex">
                      <strong>
                        {t('Supplier spreadsheet', 'Lieferantentabelle')} · {t('Row', 'Zeile')}{' '}
                        {row.row}
                      </strong>
                      {suggested && !textOf(lookup(np, 'PostalCode')) ? (
                        <>
                          <p>
                            {t('The sheet lists ', 'In der Tabelle steht ')}
                            <b>{suggested}</b> {t('for', 'für')} {row.cells[sourceCity] || d.label}.{' '}
                            {t(
                              'Confirm the postal code before adding it.',
                              'Postleitzahl vor der Übernahme bestätigen.'
                            )}
                          </p>
                          <div className="row wrap">
                            <button
                              className="textButton"
                              onClick={() =>
                                mutate(
                                  (next) => {
                                    setText(assureField(next, catalogue, 'PostalCode'), suggested);
                                    next.citations.push({
                                      key: 'PostalCode.en',
                                      value: suggested,
                                      text: row.columns[postalIndex] + ' · ' + suggested,
                                      file: row.name,
                                      sha256: row.sha256,
                                      row: row.row,
                                    });
                                  },
                                  t(
                                    'Confirmed postal code from row ',
                                    'Postleitzahl bestätigt, Zeile '
                                  ) + row.row
                                )
                              }
                            >
                              {t('Use ', 'Übernehmen ')}
                              {suggested}
                              <Icon name="arrow" size={15} />
                            </button>
                            <button
                              className="textButton"
                              onClick={dialogTrigger(() => setSourceOpen(true))}
                            >
                              {t('View source row', 'Quellzeile ansehen')}
                            </button>
                          </div>
                        </>
                      ) : (
                        <div className="row wrap">
                          <p>{row.name}</p>
                          <button
                            className="textButton"
                            onClick={dialogTrigger(() => setSourceOpen(true))}
                          >
                            {t('View source row', 'Quellzeile ansehen')}
                            <Icon name="right" size={15} />
                          </button>
                        </div>
                      )}
                    </div>
                  </div>
                )}
                <details
                  className="moreFields"
                  open={showExtra}
                  onToggle={(e) => setShowExtra(e.currentTarget.open)}
                >
                  <summary>
                    <Icon name="right" size={15} />
                    {t('Street and manufacturer ID', 'Straße und Hersteller-ID')}
                  </summary>
                  <div className="stack gap-md">
                    <div className="row">
                      {input('StreetName')}
                      {input('StreetNo')}
                    </div>
                    {input('ManufacturerId')}
                  </div>
                </details>
              </>
            )}
            {selected === 'product' && (
              <>
                <div>
                  <h2>{t('Product details', 'Produktangaben')}</h2>
                  <p className="intro">
                    {t(
                      'Keep the unit’s serial number separate from its product link.',
                      'Seriennummer und Produktlink getrennt erfassen.'
                    )}
                  </p>
                </div>
                <button className="buyerCard" onClick={dialogTrigger(onBuyer)}>
                  <Icon name="inbox" size={19} />
                  <span className="flex">
                    <small>{t('Buyer request', 'Kundenanfrage')}</small>
                    <strong>
                      {d.buyer
                        ? d.buyer.name + ' · v' + d.buyer.version
                        : t('Choose or load requirements', 'Anforderungen auswählen oder laden')}
                    </strong>
                  </span>
                  <Icon name="right" size={16} />
                </button>
                {productLanguages.map((lang) =>
                  input('TypeNameOfProduct', {
                    language: lang,
                    alias: label('TypeNameOfProduct', locale) + ' · ' + lang.toUpperCase(),
                  })
                )}
                {!productLanguages.includes('de') && (
                  <button className="textButton" onClick={() => setLangs([...langs, 'de'])}>
                    <Icon name="plus" size={16} />
                    {t('Add German name', 'Deutschen Namen ergänzen')}
                  </button>
                )}
                {input('SerialNumber', {
                  hint: d.buyer?.require.includes('serial') ? d.buyer.name : undefined,
                })}
                {input('UniqueProductIdentifier', {
                  hint: d.buyer && requiresProductLink(d.buyer) ? d.buyer.name : 'URI',
                  placeholder: 'https://',
                })}
                <details className="moreFields">
                  <summary>
                    <Icon name="right" size={15} />
                    {t(
                      'Model, article number and manufacture',
                      'Modell, Artikelnummer und Herstellung'
                    )}
                  </summary>
                  <div className="stack gap-md">
                    {[
                      'ModelNameOfProduct',
                      'ArticleNumber',
                      'OrderCodeOfProduct',
                      'ProductTypeId',
                      'DateOfManufacture',
                      'CountryOfOrigin',
                    ].map((key) => input(key))}
                  </div>
                </details>
              </>
            )}
            {selected === 'files' && (
              <>
                <div>
                  <h2>{t('Files and markings', 'Dateien und Kennzeichnungen')}</h2>
                  <p className="intro">
                    {t(
                      'Selected files travel inside the AASX. A marking is optional unless requested.',
                      'Dateien werden im AASX mitgeliefert. Kennzeichnungen sind optional, soweit nicht angefordert.'
                    )}
                  </p>
                </div>
                {file('CompanyLogo')}
                {(d.buyer?.target ?? d.target) === '3.0' &&
                  lookup(np, 'CompanyLogo') &&
                  !textOf(lookup(np, 'CompanyLogo')) &&
                  !d.buyer?.require.includes('logo') && (
                    <div className="soft stack gap-sm">
                      <p>
                        {t(
                          'AAS 3.0 requires a media type for every File element. You can omit the empty, optional logo.',
                          'AAS 3.0 erfordert einen Medientyp für jedes File-Element. Das leere, optionale Logo kann entfallen.'
                        )}
                      </p>
                      <button
                        className="textButton"
                        onClick={() =>
                          mutate(
                            (next) => {
                              const root = nameplate(next)!;
                              removeAt(
                                next,
                                root,
                                children(root).indexOf(lookup(root, 'CompanyLogo')!)
                              );
                            },
                            t('Omitted empty company logo', 'Leeres Firmenlogo ausgelassen')
                          )
                        }
                      >
                        {t('Omit empty logo', 'Leeres Logo weglassen')}
                      </button>
                    </div>
                  )}
                <div className="row spread sectionLine">
                  <strong>{t('Product marking', 'Produktkennzeichnung')}</strong>
                  {hasMarkings ? (
                    <button
                      className="textButton danger"
                      onClick={dialogTrigger(() => setAskRemove(true))}
                    >
                      {t('Remove group', 'Gruppe entfernen')}
                    </button>
                  ) : (
                    <button
                      className="textButton"
                      id="studio-MarkingFile"
                      onClick={() =>
                        mutate(
                          (next) => {
                            assureField(next, catalogue, 'MarkingFile');
                          },
                          t('Added marking', 'Kennzeichnung hinzugefügt')
                        )
                      }
                    >
                      <Icon name="plus" size={16} />
                      {t('Add marking', 'Kennzeichnung hinzufügen')}
                    </button>
                  )}
                </div>
                {hasMarkings && (
                  <>
                    {input('TypeOfConformityRegulation')}
                    {file('MarkingFile')}
                    <details className="moreFields">
                      <summary>
                        <Icon name="right" size={15} />
                        {t('Certificate details', 'Zertifikatsangaben')}
                      </summary>
                      <div className="stack gap-md">
                        {[
                          'IdentifierOfCertificate',
                          'CertificateSupplement',
                          'DateOfIssue',
                          'EndOfValidity',
                          'AdditionalMarkingText',
                        ].map((key) => input(key))}
                      </div>
                    </details>
                    <button className="textButton" onClick={() => go('fields', 'Markings')}>
                      {t('Manage all markings', 'Alle Kennzeichnungen verwalten')}
                      <Icon name="arrow" size={16} />
                    </button>
                  </>
                )}
              </>
            )}
            {selected === 'identity' && (
              <>
                <div>
                  <h2>{t('Product identity', 'Produktidentität')}</h2>
                  <p className="intro">
                    {t(
                      'Keep these IDs when updating a unit. Duplicate the product to create a different unit.',
                      'Bei Änderungen IDs beibehalten. Für eine andere Einheit das Produkt duplizieren.'
                    )}
                  </p>
                </div>
                <label className="field">
                  <span>{t('Draft label', 'Entwurfsname')}</span>
                  <input
                    maxLength={100}
                    value={d.label}
                    onChange={(e) =>
                      mutate(
                        (next) => {
                          next.label = e.target.value;
                        },
                        t('Renamed draft', 'Entwurf umbenannt')
                      )
                    }
                  />
                </label>
                {shell ? (
                  <>
                    <label className="field">
                      <span>{t('Kind of asset', 'Art des Assets')}</span>
                      <select
                        id="studio-kind"
                        value={shell.assetInformation.assetKind}
                        onChange={(e) =>
                          mutate(
                            (next) => {
                              shellOf(next)!.assetInformation.assetKind = e.target.value;
                            },
                            t('Changed asset kind', 'Asset-Art geändert')
                          )
                        }
                      >
                        <option value="Instance">
                          {t('Individual unit', 'Einzelprodukt')} · Instance
                        </option>
                        <option value="Type">{t('Product type', 'Produkttyp')} · Type</option>
                        {!['Instance', 'Type'].includes(shell.assetInformation.assetKind) && (
                          <option>{shell.assetInformation.assetKind}</option>
                        )}
                      </select>
                    </label>
                    {idInput('shell', t('Shell ID', 'Shell-ID'), shell.id, 'shell')}
                    {idInput(
                      'asset',
                      t('Global asset ID', 'Globale Asset-ID'),
                      shell.assetInformation.globalAssetId,
                      'asset'
                    )}
                  </>
                ) : (
                  <button
                    className="button light"
                    onClick={() =>
                      mutate(
                        (next) => {
                          next.environment.assetAdministrationShells = [
                            makeShell(next.environment.submodels ?? []),
                          ];
                        },
                        t('Created a shell', 'Shell erstellt')
                      )
                    }
                  >
                    <Icon name="plus" />
                    {t('Create product shell', 'Produktshell erstellen')}
                  </button>
                )}
                {otherArrays.map((item, i) =>
                  idInput('submodels[' + i + '].id', titleFor(catalogue, item) + ' ID', item.id, i)
                )}
                {shell && (
                  <button
                    className="textButton"
                    onClick={() =>
                      mutate(
                        (next) => {
                          shellOf(next)!.submodels = next.environment.submodels?.map((item) =>
                            subRef(item.id)
                          );
                        },
                        t('Rebuilt shell links', 'Shell-Verknüpfungen erneuert')
                      )
                    }
                  >
                    <Icon name="link" size={15} />
                    {t(
                      'Relink shell to these submodels',
                      'Shell mit diesen Teilmodellen verknüpfen'
                    )}
                  </button>
                )}
              </>
            )}
            {selected === 'fields' && published && tree && (
              <PublishedFields
                key={index + ':' + focusRequest.sequence}
                historyStep={props.historyStep}
                draft={d}
                index={index}
                guide={published}
                tree={tree}
                mutate={mutate}
                focus={focus}
              />
            )}
            {((selected === 'fields' && !published) || selected === 'structure') && (
              <AllFields
                fileFields={tree?.fileFields}
                key={index + ':' + (focus ? focusRequest.sequence : '')}
                initialSearch={
                  focus && !focus.startsWith('submodels[') && !focus.startsWith('element-')
                    ? focus
                    : ''
                }
                draft={d}
                catalogue={catalogue}
                index={index}
                mutate={mutate}
              />
            )}
          </div>
          <div className="formFoot">
            <button className="textButton muted" onClick={dialogTrigger(onInspect)}>
              <Icon name="code" size={17} />
              {t('Technical details', 'Technische Details')}
            </button>
            <button className="button teal" onClick={nextTab}>
              {reviewNext ? t('Review', 'Prüfen') : tabs[phase + 1]?.[1]}
              <Icon name="arrow" size={16} />
            </button>
          </div>
        </section>
        <aside className="side">
          {tree && published ? (
            <PublishedPreview tree={tree} guide={published} draft={d} />
          ) : sm && (code === '02034' || code === '02066') ? (
            <GuidedPreview sm={sm} code={code} d={d} />
          ) : (
            <Preview d={d} />
          )}
          <section className="card checks">
            <div className="row spread">
              <h3>{t('Delivery checks', 'Lieferprüfung')}</h3>
              <Control
                icon="info"
                title={t('Check details', 'Prüfdetails')}
                onClick={dialogTrigger(onReview)}
              />
            </div>
            {checks.map((item) => {
              const errors = issues.groups.get(item.group) ?? [];
              const skip =
                item.group === 'inspect' ||
                (item.group === 'buyer' && (!d.buyer || d.buyer.schemaVersion === 2)) ||
                (item.group === 'template' && (!np || otherArrays.length > 1));
              const result = errors.length
                ? errors.length + t(' to fix', ' offen')
                : item.group === 'files'
                  ? d.files.length + t(' included', ' enthalten')
                  : skip
                    ? item.group === 'buyer'
                      ? d.buyer
                        ? t('Run check', 'Prüfen')
                        : t('Choose', 'Wählen')
                      : item.group === 'template'
                        ? t('Run check', 'Prüfen')
                        : t('Inspect', 'Ansehen')
                    : item.group === 'identity'
                      ? t('Distinct', 'Eindeutig')
                      : t('Filled', 'Ausgefüllt');
              return (
                <button
                  key={item.group}
                  className={'checkLine ' + (errors.length ? 'problem' : skip ? 'neutralLine' : '')}
                  onClick={
                    errors.length
                      ? issueAction(errors[0].key)
                      : (item.group === 'template' || (item.group === 'buyer' && !!d.buyer)) && skip
                        ? dialogTrigger(onReview)
                        : item.action
                  }
                >
                  <span className="dotStatus">
                    {errors.length ? '!' : skip ? '·' : <Icon name="check" size={12} />}
                  </span>
                  <span className="flex">{item.name}</span>
                  <strong>{result}</strong>
                  <Icon name="arrow" size={14} />
                </button>
              );
            })}
          </section>
          {!!d.citations.filter((c) => c.page).length && (
            <button className="textButton" onClick={dialogTrigger(onHistory)}>
              <Icon name="file" size={16} />
              {t('View confirmed sources', 'Bestätigte Quellen anzeigen')}
            </button>
          )}
        </aside>
      </div>
      <div className="footerLine">
        <span>
          {d.example
            ? t(
                'Fictional products and test markings. No certification is implied.',
                'Fiktive Produkte und Testkennzeichen. Keine Zertifizierung.'
              )
            : t(
                'Local draft · Run package review before delivery.',
                'Lokaler Entwurf · Vor Auslieferung das Paket prüfen.'
              )}
        </span>
        <button className="textButton" onClick={dialogTrigger(onBuyer)}>
          <Icon name="inbox" size={16} />
          {t('Buyer requirements', 'Kundenanforderungen')}
        </button>
      </div>
      {guide && (
        <FieldGuide
          draft={d}
          catalogue={catalogue}
          code="02006"
          id={guide}
          close={() => setGuide('')}
        />
      )}
      {sourceOpen && row && (
        <Modal
          title={row.name}
          eyebrow={t('Source row ', 'Quellzeile ') + row.row}
          onClose={() => setSourceOpen(false)}
        >
          <dl className="facts">
            {row.columns.map((col, i) => (
              <div key={i}>
                <dt>{col}</dt>
                <dd>{row.cells[i] || '—'}</dd>
              </div>
            ))}
          </dl>
          <p className="mono digest">SHA-256 · {row.sha256}</p>
        </Modal>
      )}
      {askRemove && (
        <Modal
          title={t('Remove all markings?', 'Alle Kennzeichnungen entfernen?')}
          onClose={() => setAskRemove(false)}
        >
          <p>
            {t(
              'This also removes marking files that no other field uses. You can undo this edit.',
              'Nicht anderweitig verwendete Kennzeichnungsdateien werden entfernt. Diese Änderung kann rückgängig gemacht werden.'
            )}
          </p>
          <div className="actions">
            <button className="button light" onClick={() => setAskRemove(false)}>
              {t('Cancel', 'Abbrechen')}
            </button>
            <button
              className="button dangerButton"
              onClick={() => {
                mutate(
                  (next) => {
                    const root = nameplate(next)!;
                    const mark = lookup(root, 'Markings')!;
                    removeAt(next, root, children(root).indexOf(mark));
                  },
                  t('Removed markings', 'Kennzeichnungen entfernt')
                );
                setAskRemove(false);
              }}
            >
              {t('Remove markings', 'Kennzeichnungen entfernen')}
            </button>
          </div>
        </Modal>
      )}
    </main>
  );
}

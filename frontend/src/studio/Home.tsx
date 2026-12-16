import { useContext, useEffect, useMemo, useRef, useState } from 'react';
import { standalone } from './api';
import { indexIdentities, quickIssues } from './catalogue';
import { Language, useText } from './locale';
import {
  children,
  codeOf,
  definitionConflicts,
  type DefinitionConflict,
  identities,
  langValues,
  lookup,
  nameplate,
  includesTemplate,
  textOf,
  titleFor,
} from './model';
import { titles } from './language';
import { useGuide } from './useGuide';
import { dialogTrigger } from './dialogTrigger';
import { Control, Icon, Modal, Feedback } from './ui';
import type { Buyer, Catalogue, Code, Draft, Guide, Locale } from './types';
import { DefinitionReview } from './DefinitionReview';
import pump from './pump.svg';

import { quickSearch } from './libraryIndex';
import LibraryDialog from './LibraryDialog';

interface Props {
  drafts: Draft[];
  catalogue: Catalogue;
  onEdit: (d: Draft) => void;
  onNew: () => void;
  onBrowse: () => void;
  onExample: () => void;
  onOpen: () => void;
  onImport: () => void;
  onBuyer: () => void;
  onBatch: () => void;
  onDelete: (d: Draft) => void;
}
function when(stamp: number, locale: Locale) {
  const date = new Date(stamp);
  return new Intl.DateTimeFormat(locale, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date);
}

export default function Home({
  drafts,
  catalogue,
  onEdit,
  onNew,
  onBrowse,
  onExample,
  onOpen,
  onImport,
  onBuyer,
  onBatch,
  onDelete,
}: Props) {
  const t = useText();
  const locale = useContext(Language);
  const [query, setQuery] = useState('');
  const [scope, setScope] = useState('all');
  const list = useMemo(() => {
    const owners = indexIdentities(drafts);
    return drafts
      .slice()
      .sort((a, b) => b.updated - a.updated)
      .map((d) => ({
        d,
        issues: quickIssues(d, owners, catalogue),
        pending: d.environment.submodels?.some((sm) => {
          const key = codeOf(catalogue, sm);
          const guide = key && catalogue[key];
          return guide && 'key' in guide && !guide.plan;
        }),
      }));
  }, [drafts, catalogue]);
  const filtered = list.filter(({ d, issues }) => {
    if (scope === 'errors' && !issues.length) return false;
    if (scope === 'own' && d.example) return false;
    return [
      d.label,
      d.buyer?.name,
      ...identities(d),
      textOf(lookup(nameplate(d), 'SerialNumber')),
      textOf(lookup(nameplate(d), 'ArticleNumber')),
      textOf(lookup(nameplate(d), 'ManufacturerName')),
      ...(d.environment.submodels?.flatMap((sm) => {
        const code = codeOf(catalogue, sm);
        if (!code) return [titleFor(catalogue, sm)];
        const terms = ['IDTA ' + catalogue[code].number, ...titles(catalogue[code])];
        if (code === '02034') {
          const material = lookup(sm, 'MaterialSystemProperties');
          terms.push(
            textOf(lookup(material, 'MaterialNumber')),
            ...langValues(lookup(material, 'ProductName')).map((v) => v.text)
          );
        }
        if (code === '02066')
          terms.push(...children(sm).map((group) => textOf(lookup(group, 'key'))));
        return terms;
      }) ?? []),
    ]
      .join(' ')
      .toLowerCase()
      .includes(query.trim().toLowerCase());
  });
  const sample = drafts.find((d) => d.example);
  return (
    <main className="container home">
      <div className="pageHeading">
        <div>
          <div className="overline">{t('Workspace', 'Arbeitsbereich')}</div>
          <h1 id="studio-heading" tabIndex={-1}>
            {t('Products', 'Produkte')}
          </h1>
        </div>
        <div className="row gap-sm wrap">
          <button className="button light browseIdta" onClick={dialogTrigger(onBrowse)}>
            <Icon name="layers" />
            {t('IDTA catalogue', 'IDTA-Katalog')}
          </button>
          <button className="button light" onClick={dialogTrigger(onOpen)}>
            <Icon name="folder" />
            {t('Open file', 'Datei öffnen')}
          </button>
          <button className="button primary" onClick={dialogTrigger(onNew)}>
            <Icon name="plus" />
            {t('New product', 'Neues Produkt')}
          </button>
        </div>
      </div>
      {!drafts.length ? (
        <div className="startGrid">
          <section className="welcome">
            <div className="exampleBadge">
              <span className="tealDot" />
              {t('Working example', 'Übungsbeispiel')}
            </div>
            <div className="heroDrawing">
              <img
                src={pump}
                alt={t('Illustration of the example pump', 'Abbildung der Beispielpumpe')}
              />
              <span className="drawingLine" />
              <span className="illustrationTag">P-402</span>
            </div>
            <div className="welcomeCopy">
              <div className="overline">
                IDTA 02006 <span>·</span> v4.0
              </div>
              <h2>{t('Digital Nameplate', 'Digitales Typenschild')}</h2>
              <p>
                {t(
                  'Check a pump’s address against the supplier sheet, then download its verified package.',
                  'Die Pumpenanschrift mit der Tabelle abgleichen und das geprüfte Paket herunterladen.'
                )}
              </p>
              <button className="button teal" onClick={onExample}>
                {t('Open example', 'Beispiel öffnen')}
                <Icon name="arrow" />
              </button>
            </div>
          </section>
          <section className="card tasks">
            <h2>{t('Start with your data', 'Mit eigenen Daten starten')}</h2>
            {(
              [
                [
                  'shield',
                  t('Check a file', 'Datei prüfen'),
                  t('Inspect an AASX, JSON or XML file', 'AASX, JSON oder XML untersuchen'),
                  onOpen,
                ],
                [
                  'table',
                  t('Import a catalogue', 'Katalog importieren'),
                  t('Map columns from CSV or Excel', 'Spalten aus CSV oder Excel zuordnen'),
                  onImport,
                ],
                [
                  'inbox',
                  t('Respond to a request', 'Anfrage bearbeiten'),
                  t('Set the buyer’s delivery rules', 'Lieferanforderungen festlegen'),
                  onBuyer,
                ],
              ] as const
            ).map(([icon, title, sub, fn]) => (
              <button key={icon} className="task" onClick={dialogTrigger(fn)}>
                <span className="taskIcon">
                  <Icon name={icon} size={21} />
                </span>
                <span className="flex">
                  <strong>{title}</strong>
                  <small>{sub}</small>
                </span>
                <Icon name="right" size={17} />
              </button>
            ))}
          </section>
        </div>
      ) : (
        <>
          <div className="workbar">
            <label className="search">
              <Icon name="search" />
              <input
                type="search"
                aria-label={t('Find a product', 'Produkt suchen')}
                placeholder={t(
                  'Find a product, asset ID or buyer',
                  'Produkt, Anlagen-ID oder Kunde suchen'
                )}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </label>
            <select
              aria-label={t('Filter products', 'Produkte filtern')}
              value={scope}
              onChange={(e) => setScope(e.target.value)}
            >
              <option value="all">
                {t('All products', 'Alle Produkte')} ({drafts.length})
              </option>
              <option value="errors">{t('Needs input', 'Eingabe fehlt')}</option>
              <option value="own">{t('Hide examples', 'Beispiele ausblenden')}</option>
            </select>
            <div className="spacer" />
            <button className="button light" onClick={dialogTrigger(onImport)}>
              <Icon name="table" />
              {t('Import data', 'Daten importieren')}
            </button>
            <button className="button teal" onClick={dialogTrigger(onBatch)}>
              <Icon name="layers" />
              {t('Check catalogue', 'Katalog prüfen')}
            </button>
          </div>
          <section className="card productTable">
            <div className="productHeader">
              <span>{t('Product', 'Produkt')}</span>
              <span>{t('Buyer', 'Kunde')}</span>
              <span>{t('Draft status', 'Entwurfsstatus')}</span>
              <span>{t('Last edit', 'Letzte Änderung')}</span>
              <span />
            </div>
            {filtered.map(({ d, issues, pending }) => {
              const sm = nameplate(d) ?? d.environment.submodels?.[0];
              const code = codeOf(catalogue, sm);
              return (
                <div key={d.id} className="productLine">
                  <button className="productOpen" onClick={() => onEdit(d)}>
                    <span className="row">
                      <span className="thumb">
                        {d.example ? <img src={pump} alt="" /> : <Icon name="cube" size={25} />}
                      </span>
                      <span className="flex">
                        <strong>{d.label}</strong>
                        <small>
                          {code
                            ? titles(catalogue[code])[locale === 'en' ? 0 : 1]
                            : titleFor(catalogue, sm)}
                          {(d.environment.submodels?.length ?? 0) > 1
                            ? ' +' + ((d.environment.submodels?.length ?? 1) - 1)
                            : ''}
                          {d.example ? t(' · Example', ' · Beispiel') : ''}
                        </small>
                      </span>
                    </span>
                    <span>{d.buyer?.name || '—'}</span>
                    <span>
                      {issues.length ? (
                        <span className="badge amber">
                          {issues.length} {t('to fix', 'offen')}
                        </span>
                      ) : pending ? (
                        <span className="badge neutral">
                          {t('Review pending', 'Prüfung ausstehend')}
                        </span>
                      ) : (
                        <span className="badge">{t('Ready to check', 'Prüfbereit')}</span>
                      )}
                    </span>
                    <span className="date">{when(d.updated, locale)}</span>
                  </button>
                  <Control
                    icon="delete"
                    title={t('Remove ', 'Entfernen ') + d.label}
                    onClick={dialogTrigger(() => onDelete(d))}
                  />
                </div>
              );
            })}
            {!filtered.length && (
              <div className="empty">
                {t(
                  'No matching drafts. Try a different name or filter.',
                  'Kein passender Entwurf. Filter oder Suchbegriff ändern.'
                )}
              </div>
            )}
          </section>
        </>
      )}
      <div className="footerLine">
        <span>
          <Icon name="lock" size={15} />
          {standalone
            ? t(
                'This Mac stores your drafts and processes your files locally.',
                'Entwürfe und Dateien werden lokal auf diesem Mac verarbeitet.'
              )
            : t(
                'Drafts stay in this browser. Files are processed by your editor service.',
                'Entwürfe bleiben im Browser. Der Editor-Dienst verarbeitet die Dateien.'
              )}
        </span>
        {drafts.length > 0 && (
          <div className="row wrap gap-md">
            <button className="textButton" onClick={dialogTrigger(onBuyer)}>
              <Icon name="inbox" size={16} />
              {t('Respond to a request', 'Anfrage bearbeiten')}
            </button>
            <button className="textButton" onClick={sample ? () => onEdit(sample) : onExample}>
              {t('Open example', 'Beispiel öffnen')}
              <Icon name="arrow" size={15} />
            </button>
          </div>
        )}
      </div>
    </main>
  );
}

export function CreateDialog({
  catalogue,
  close,
  submit,
  original,
  addTo,
  browse = false,
  preferred,
  buyer,
}: {
  catalogue: Catalogue;
  close: () => void;
  submit: (guide: Guide, label: string, kind: string, keep: DefinitionConflict[]) => void;
  original?: Draft;
  addTo?: Draft;
  browse?: boolean;
  preferred?: Code;
  buyer: Buyer | null;
}) {
  const t = useText();
  const lang = useContext(Language);
  const [query, setQuery] = useState('');
  const choices = (Object.keys(catalogue) as Code[])
    .sort((a, b) => (a === '02006' ? -1 : b === '02006' ? 1 : a.localeCompare(b)))
    .filter((code) => !includesTemplate(addTo?.environment.submodels, catalogue[code]));
  const [code, setCode] = useState<Code | undefined>(
    preferred && choices.includes(preferred)
      ? preferred
      : choices.find((k) => !('key' in catalogue[k]))
  );
  const [browsing, setBrowsing] = useState(browse);
  const form = useRef<HTMLFormElement>(null);
  const returning = useRef(false);
  useEffect(() => {
    if (browsing) returning.current = true;
    if (!browsing && returning.current) {
      const field = form.current?.querySelector<HTMLElement>(
        addTo ? 'button.choice[aria-pressed="true"]' : 'input'
      );
      field?.focus();
      field?.scrollIntoView({ block: 'center' });
      returning.current = false;
    }
  }, [browsing, addTo]);
  const [kind, setKind] = useState('Instance');
  const [name, setName] = useState(original ? original.label + t(' copy', ' Kopie') : '');
  const [all, setAll] = useState(false);
  const visible = query.trim()
    ? choices.filter(quickSearch(catalogue, query))
    : choices.filter((key) => all || !code || key === code || !('key' in catalogue[key]));
  // A partial number such as 02031 matches several parts. Waiting for an
  // explicit choice prevents fetching a plan for the wrong part mid-search.
  const selected =
    code && visible.includes(code) ? code : visible.length === 1 ? visible[0] : undefined;
  const choice = selected && catalogue[selected];
  const { ready, error, retry } = useGuide(
    browsing ? undefined : choice,
    selected !== code ? query.trim() : ''
  );
  const conflicts = useMemo(
    () => (addTo && ready ? definitionConflicts(addTo, ready) : []),
    [addTo, ready]
  );
  return (
    <Modal
      wide={browsing}
      title={
        browsing
          ? t('IDTA catalogue', 'IDTA-Katalog')
          : addTo
            ? t('Add a submodel', 'Teilmodell hinzufügen')
            : original
              ? t('Duplicate product', 'Produkt duplizieren')
              : t('New product', 'Neues Produkt')
      }
      eyebrow={buyer ? buyer.name + ' · v' + buyer.version : undefined}
      onClose={close}
    >
      {browsing ? (
        <LibraryDialog
          catalogue={catalogue}
          choices={choices}
          initialQuery={query}
          onBack={() => setBrowsing(false)}
          onChoose={(choice) => {
            setCode(choice);
            setQuery('');
            setBrowsing(false);
          }}
        />
      ) : (
        <form
          ref={form}
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            if (ready && (addTo || name.trim()) && e.currentTarget.reportValidity())
              submit(ready, name.trim(), kind, conflicts);
          }}
        >
          {!addTo && (
            <>
              <label className="field">
                <span>{t('Product label', 'Produktbezeichnung')}</span>
                <input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  maxLength={100}
                  required
                  placeholder={t('e.g. Drive unit 17', 'z. B. Antrieb 17')}
                />
              </label>
              <div className="cols2">
                {(['Instance', 'Type'] as const).map((k) => (
                  <button
                    type="button"
                    key={k}
                    className={'choice ' + (kind === k ? 'selected' : '')}
                    aria-pressed={kind === k}
                    onClick={() => setKind(k)}
                  >
                    <Icon name={k === 'Instance' ? 'cube' : 'layers'} />
                    <span>
                      {k === 'Instance'
                        ? t('Individual unit', 'Einzelprodukt')
                        : t('Product type', 'Produkttyp')}
                      <small>
                        {k === 'Instance'
                          ? t('One physical asset', 'Ein physisches Objekt')
                          : t('A shared design', 'Gemeinsame Bauart')}
                      </small>
                    </span>
                  </button>
                ))}
              </div>
            </>
          )}
          {original ? (
            <Feedback
              kind="hint"
              message={t(
                'The copy gets new IDs and keeps shared values and files. Review any product-specific attachments before delivery.',
                'Die Kopie erhält neue IDs und behält gemeinsame Werte und Dateien. Produktspezifische Anhänge prüfen.'
              )}
            />
          ) : (
            <>
              <label className="field">
                <span>{t('Choose a template', 'Vorlage auswählen')}</span>
                <span className="search">
                  <Icon name="search" />
                  <input
                    type="search"
                    placeholder={t(
                      'Title, 02017@1.2.2 or semantic ID',
                      'Titel, 02017@1.2.2 oder semantische ID'
                    )}
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                  />
                </span>
              </label>
              {!query.trim() && (all || visible.length < choices.length) && (
                <button
                  className="textButton guideToggle"
                  type="button"
                  aria-expanded={all}
                  onClick={() => setAll(!all)}
                >
                  <Icon name={all ? 'up' : 'down'} size={15} />
                  {all
                    ? t('Show quick starts', 'Schnellstart anzeigen')
                    : t('Show all guided templates', 'Alle geführten Vorlagen') +
                      ' · ' +
                      choices.length}
                </button>
              )}
              {!selected && visible.length > 1 && (
                <small role="status">
                  {t(
                    'Select a matching template to load its fields.',
                    'Passende Vorlage auswählen, um die Felder zu laden.'
                  )}
                </small>
              )}
              <div className="templateChoices">
                {visible.map((key) => {
                  const item = catalogue[key];
                  return (
                    <button
                      key={key}
                      type="button"
                      aria-pressed={selected === key}
                      className={'choice ' + (selected === key ? 'selected' : '')}
                      onClick={() => setCode(key)}
                    >
                      <Icon
                        name={
                          key === '02006'
                            ? 'cube'
                            : key === '02003'
                              ? 'filters'
                              : key === '02034'
                                ? 'layers'
                                : key === '02066'
                                  ? 'table'
                                  : 'file'
                        }
                        size={20}
                      />
                      <span className="flex">
                        {titles(item)[lang === 'en' ? 0 : 1]}
                        <small>
                          IDTA {item.number} · v{item.version}
                        </small>
                      </span>
                      {selected === key && <Icon name="check" />}
                    </button>
                  );
                })}
              </div>
              {choice && 'key' in choice && (
                <p className="caption">{choice.start[lang === 'en' ? 0 : 1]}</p>
              )}
              {choice && 'key' in choice && choice.notes && (
                <Feedback kind="hint" message={choice.notes[lang === 'en' ? 0 : 1]} />
              )}
              {conflicts.length > 0 && (
                <DefinitionReview key={String(selected) + '-' + addTo?.rev} conflicts={conflicts} />
              )}
              {error ? (
                <div role="alert" className="stack gap-sm">
                  <Feedback message={error} />
                  <button type="button" className="button light" onClick={retry}>
                    {t('Retry', 'Erneut versuchen')}
                  </button>
                </div>
              ) : (
                selected &&
                !ready && (
                  <span role="status">{t('Loading fields…', 'Felder werden geladen…')}</span>
                )
              )}
              {!visible.length && (
                <Feedback
                  kind="hint"
                  message={
                    choices.length
                      ? t(
                          'No matching local templates. Try another ID.',
                          'Keine lokale Vorlage gefunden. Andere ID versuchen.'
                        )
                      : t(
                          'All guided templates are already included.',
                          'Alle geführten Vorlagen sind bereits enthalten.'
                        )
                  }
                />
              )}
              <button type="button" className="textButton" onClick={() => setBrowsing(true)}>
                <Icon name="layers" size={16} />
                {t('Browse all IDTA templates', 'Alle IDTA-Vorlagen ansehen')}
                <Icon name="right" size={15} />
              </button>
            </>
          )}
          <div className="actions">
            <button type="button" className="button light" onClick={close}>
              {t('Cancel', 'Abbrechen')}
            </button>
            <button className="button primary" disabled={!ready || (!addTo && !name.trim())}>
              {addTo
                ? t('Add submodel', 'Hinzufügen')
                : original
                  ? t('Create copy', 'Kopie erstellen')
                  : t('Create product', 'Produkt erstellen')}
              <Icon name="arrow" />
            </button>
          </div>
        </form>
      )}
    </Modal>
  );
}

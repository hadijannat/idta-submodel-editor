import { useCallback, useEffect, useRef, useState } from 'react';
import { getCatalogue, persistenceStatus, standalone } from './api';
import BuyerDialog from './BuyerDialog';
import { fitsModel } from './backup';
import { fieldTarget } from './guided';
import { useProductGuides } from './useGuide';
import { makeExamples } from './catalogue';
import Editor from './Editor';
import Home, { CreateDialog } from './Home';
import ImportData, { Datasheet } from './ImportData';
import { BackupButton, History, Inspector, OpenDialog } from './Inspect';
import { Language } from './locale';
import {
  attachTemplate,
  codeOf,
  createDraft,
  currentCitations,
  duplicate,
  fields,
  nameplate,
  keyFor,
  resolve,
} from './model';
import Review, { BatchDialog } from './Review';
import {
  assertCurrent,
  createWriteQueue,
  defaults,
  mergePreferences,
  recover,
  RevisionConflict,
  PreferenceConflict,
  UpgradeBlocked,
} from './storage';
import { dialogTrigger } from './dialogTrigger';
import { Control, Feedback, Icon, Loading, Modal } from './ui';
import type { Buyer, Catalogue, Code, Draft, Issue, Mutate, Preferences, Screen } from './types';
import './studio.css';

type Dialog =
  | 'new'
  | 'catalogue'
  | 'open'
  | 'sheet'
  | 'buyer'
  | 'review'
  | 'history'
  | 'inspect'
  | 'definitions'
  | 'add'
  | 'copy'
  | 'datasheet'
  | 'delete'
  | 'batch'
  | 'help'
  | null;
type SaveState = 'saved' | 'saving' | 'error';
const urlId = () => location.hash.replace(/^#product\//, '');
const listLimit = 30;

function stamp(d: Draft, action: string): Draft {
  const now = Date.now();
  const previous = d.history[d.history.length - 1];
  const recent = previous?.action === action && now - previous.at < 3000;
  return {
    ...d,
    updated: now,
    rev: d.rev + 1,
    history: [...(recent ? d.history.slice(0, -1) : d.history), { action, at: now }].slice(-150),
  };
}

export default function Studio() {
  const [catalogue, setCatalogue] = useState<Catalogue>();
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [prefs, setPrefs] = useState<Preferences>(defaults);
  const [active, setActive] = useState(urlId);
  const [dialog, setDialog] = useState<Dialog>(null);
  const [preferred, setPreferred] = useState<Code>();
  const [pendingBuyer, setPendingBuyer] = useState<Buyer | null>(null);
  const [removing, setRemoving] = useState<Draft>();
  const [index, setIndex] = useState(0);
  const [screen, setScreen] = useState<Screen>('maker');
  const [focus, setFocus] = useState({ key: '', sequence: 0 });
  const [writeStatus, setStatus] = useState<SaveState>('saved');
  const [failure, setFailed] = useState('');
  const [conflicts, setConflicts] = useState<Record<string, string>>({});
  const [deleting, setDeleting] = useState(false);
  const [deleteWarnings, setDeleteWarnings] = useState<Record<string, string>>({});
  const [error, setError] = useState('');
  const [startup, setStartup] = useState('');
  const [busy, setBusy] = useState('');
  const [retry, setRetry] = useState(0);
  const [historyStep, setHistoryStep] = useState(0);
  const [back, setBack] = useState<Draft[]>([]);
  const [forward, setForward] = useState<Draft[]>([]);
  const [writes] = useState(() => createWriteQueue());
  const queued = useRef(0);
  // Imports and deletions publish only after IndexedDB commits. Keep those drafts
  // reserved across hash navigation, including callbacks from an earlier render.
  const reserved = useRef(new Set<string>());
  const navigation = useRef(0);
  const storageFailed = useRef(false);
  const current = useRef(drafts);
  current.current = drafts;
  const draft = drafts.find((d) => d.id === active);
  const {
    needed,
    error: guideError,
    retry: retryGuide,
  } = useProductGuides(draft, catalogue, setCatalogue);
  const failed = failure || conflicts[active] || (!draft ? Object.values(conflicts)[0] : '');
  const status = failed ? 'error' : writeStatus;
  const t = (en: string, de: string) => (prefs.locale === 'de' ? de : en);
  useEffect(() => {
    if (!window.isSecureContext || !globalThis.crypto?.randomUUID || !globalThis.crypto?.subtle) {
      setStartup(
        'Open Supplier Studio over HTTPS or on localhost to create product IDs and verify downloads.'
      );
      return;
    }
    let cancelled = false;
    (async () => {
      try {
        const [templates, recovered] = await Promise.all([
          getCatalogue(),
          recover().catch((e: unknown) => {
            storageFailed.current = true;
            if (!cancelled) {
              persistenceStatus('error');
              setFailed(
                e instanceof UpgradeBlocked
                  ? e.message + ' This workspace is temporary. Back up any changes before leaving.'
                  : 'Browser storage is unavailable. Work is temporary. Download before leaving.'
              );
              setStatus('error');
            }
            return [[], defaults] as [Draft[], Preferences];
          }),
        ]);
        if (cancelled) return;
        setCatalogue(templates);
        setDrafts(recovered[0]);
        setPrefs(recovered[1]);
        if (!storageFailed.current) persistenceStatus('saved');
      } catch (e) {
        if (!cancelled) setStartup((e as Error).message);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [retry]);
  useEffect(() => {
    document.documentElement.lang = prefs.locale;
    document.title = (draft?.label ? draft.label + ' · ' : '') + 'Supplier Studio';
  }, [prefs.locale, draft?.label]);
  useEffect(() => {
    const sync = () => {
      navigation.current++;
      setActive(urlId());
      // Back and Forward change the destination, but a pending save still owns its modal.
      if (!reserved.current.size) setDialog(null);
      setIndex(0);
      setScreen('maker');
      setFocus({ key: '', sequence: 0 });
      setBack([]);
      setForward([]);
    };
    window.addEventListener('hashchange', sync);
    return () => window.removeEventListener('hashchange', sync);
  }, []);
  useEffect(() => {
    const guard = (e: BeforeUnloadEvent) => {
      if (queued.current > 0 || storageFailed.current || writes.hasConflict()) {
        e.preventDefault();
        e.returnValue = true;
      }
    };
    window.addEventListener('beforeunload', guard);
    return () => window.removeEventListener('beforeunload', guard);
  }, [writes]);
  const save = useCallback(
    async (
      products: Draft[],
      remove?: Draft[],
      preferences?: Preferences
    ): Promise<'saved' | 'conflict' | 'settings' | 'unavailable'> => {
      if (storageFailed.current) return 'unavailable';
      if (!queued.current) persistenceStatus('saving');
      setStatus('saving');
      queued.current++;
      try {
        await writes.enqueue({ save: products, remove, prefs: preferences, previous: prefs });
        return 'saved';
      } catch (e) {
        if (e instanceof PreferenceConflict) return 'settings';
        if (e instanceof RevisionConflict) {
          const affected = [...products, ...(remove ?? [])].filter(
            (d) => !e.productId || d.id === e.productId
          );
          setConflicts((old) => ({
            ...old,
            ...Object.fromEntries(affected.map((d) => [d.id, e.message])),
          }));
          if (!affected.length) setError(e.message);
          return 'conflict';
        }
        storageFailed.current = true;
        persistenceStatus('error');
        setStatus('error');
        setFailed((e as Error).message);
        return 'unavailable';
      } finally {
        queued.current--;
        if (!queued.current && !storageFailed.current) {
          persistenceStatus(writes.hasConflict() ? 'error' : 'saved');
          setStatus('saved');
        }
      }
    },
    [writes, prefs]
  );
  const verifyCatalogue = useCallback(
    async (products: Draft[]) => {
      await writes.settled();
      if (storageFailed.current || writes.hasConflict())
        throw new Error('Cannot verify the local catalogue. Back up your work before reloading.');
      await assertCurrent(products);
    },
    [writes]
  );
  function settings(next: Preferences) {
    setPrefs(next);
    save([], undefined, next);
  }
  function close() {
    setDialog(null);
    setError('');
  }
  function open(next: Dialog, code?: Code) {
    setPreferred(code);
    setError('');
    setDialog(next);
  }
  function visit(next?: Draft) {
    navigation.current++;
    const id = next?.id || '';
    if (urlId() !== id)
      history.pushState(
        null,
        '',
        location.pathname + location.search + (id ? '#product/' + id : '')
      );
    setActive(id);
    setIndex(0);
    // Opening a replacement can reuse the same draft ID and submodel index.
    // Always discard local editor inputs from the previous visit.
    setFocus((last) => ({ key: '', sequence: last.sequence + 1 }));
    setScreen('maker');
    setPendingBuyer(null);
    setBack([]);
    setForward([]);
    close();
    window.scrollTo(0, 0);
  }
  function go(next: Screen, key = '') {
    setScreen(next);
    // A repeated Fix still needs to clear any search hiding the requested input.
    setFocus((last) => ({ key, sequence: last.sequence + 1 }));
    if (window.innerWidth < 900)
      document.querySelector('.workspaceGrid')?.scrollIntoView({ block: 'start' });
  }
  function update(next: Draft, action: string) {
    const newer = stamp(next, action);
    const result = current.current.map((d) => (d.id === newer.id ? newer : d));
    current.current = result;
    setDrafts(result);
    save([newer]);
  }
  const mutate: Mutate = (change, action) => {
    const previous = current.current.find((d) => d.id === active);
    if (
      !previous ||
      reserved.current.has(active) ||
      previous.rev !== draft?.rev ||
      urlId() !== active
    ) {
      setError(
        t(
          'The draft changed during this action. Check the current product and try again.',
          'Der Entwurf wurde inzwischen geändert. Produkt prüfen und erneut versuchen.'
        )
      );
      return false;
    }
    try {
      // Attachments are immutable. Reuse their byte strings and concept descriptions.
      const environment = {
        ...previous.environment,
        assetAdministrationShells: structuredClone(previous.environment.assetAdministrationShells),
        submodels: structuredClone(previous.environment.submodels),
      };
      const next = {
        ...previous,
        environment,
        files: previous.files.slice(),
        citations: previous.citations.slice(),
      };
      change(next);
      if (!fitsModel(next.environment, previous.environment)) {
        setError(
          t(
            'The model would exceed 6 MiB. Reduce inline data. Your draft is unchanged.',
            'Das Modell würde 6 MiB überschreiten. Eingebettete Daten verkleinern. Der Entwurf bleibt unverändert.'
          )
        );
        return false;
      }
      next.citations = currentCitations(next);
      setError('');
      setForward([]);
      setBack((stack) => [...stack.slice(1 - listLimit), previous]);
      update(next, action);
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    }
  };
  function move(undo: boolean) {
    if (!draft || reserved.current.has(draft.id)) return;
    const source = undo ? back : forward;
    const value = source[source.length - 1];
    if (!value) return;
    setHistoryStep((step) => step + 1);
    if (undo) {
      setBack(source.slice(0, -1));
      setForward([...forward, draft]);
    } else {
      setForward(source.slice(0, -1));
      setBack([...back, draft]);
    }
    if (index >= (value.environment.submodels?.length ?? 0)) {
      setIndex(0);
      go('maker');
    }
    update(
      { ...value, history: draft.history, rev: draft.rev },
      undo ? t('Undid edit', 'Änderung rückgängig') : t('Redid edit', 'Änderung wiederholt')
    );
  }
  function publish(saved: Draft[]) {
    const ids = new Set(saved.map((item) => item.id));
    const merged = [...saved, ...current.current.filter((item) => !ids.has(item.id))];
    current.current = merged;
    setDrafts(merged);
  }
  function insert(items: Draft[], reason: string) {
    const saved = items.map((d) => stamp(d, reason));
    publish(saved);
    save(saved);
    visit(saved[0]);
  }
  async function importProducts(items: Draft[], mapping?: Preferences['mappings'][number]) {
    if (reserved.current.size)
      throw new Error(
        t('Wait for the current save to finish.', 'Bitte den laufenden Speichervorgang abwarten.')
      );
    reserved.current = new Set(items.map((item) => item.id));
    try {
      const saved = items.map((d) =>
        stamp(d, t('Imported from spreadsheet', 'Aus Tabelle importiert'))
      );
      const preferences = mapping
        ? { ...prefs, mappings: [...prefs.mappings, mapping] }
        : undefined;
      // The preview owns these edits until the products and optional mapping commit together.
      const result = await save(saved, undefined, preferences);
      if (result === 'settings')
        throw new Error(
          t(
            'Another tab saved a different mapping with this name. Edit the mapping to rename it or turn off saving, then try again.',
            'Ein anderer Tab hat eine andere Zuordnung mit diesem Namen gespeichert. Namen bearbeiten oder Speichern abwählen und erneut versuchen.'
          )
        );
      if (result === 'conflict')
        throw new Error(
          t(
            'A product changed in another tab. No rows were imported. Reload before updating that product.',
            'Ein Produkt wurde in einem anderen Tab geändert. Keine Zeilen importiert. Vor dem Aktualisieren neu laden.'
          )
        );
      if (result !== 'saved')
        throw new Error(
          t(
            'No rows were imported. Check browser storage and back up your work before reloading.',
            'Keine Zeilen importiert. Browserspeicher prüfen und die Arbeit vor dem Neuladen sichern.'
          )
        );
      publish(saved);
      if (preferences) setPrefs((latest) => mergePreferences(latest, prefs, preferences));
      close();
    } finally {
      reserved.current.clear();
    }
  }
  async function deleteDraft(item: Draft) {
    if (reserved.current.size) return;
    reserved.current.add(item.id);
    setDeleting(true);
    try {
      const result = await save([], [item]);
      if (result === 'conflict') {
        // A rejected delete outlives the dialog, even if the user has switched products.
        setDeleteWarnings((current) => ({ ...current, [item.id]: item.label }));
      }
      if (result === 'saved') {
        const list = current.current.filter((d) => d.id !== item.id);
        current.current = list;
        setDrafts(list);
        if (urlId() === item.id) {
          history.replaceState(null, '', location.pathname + location.search);
          setActive('');
        }
      }
    } finally {
      reserved.current.clear();
      setDeleting(false);
      setRemoving(undefined);
      setDialog((openDialog) => (openDialog === 'delete' ? null : openDialog));
    }
  }
  async function examples() {
    if (!catalogue || busy) return;
    setBusy(t('Preparing two example products…', 'Zwei Beispielprodukte vorbereiten…'));
    setError('');
    try {
      insert(await makeExamples(catalogue), t('Opened example', 'Beispiel geöffnet'));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy('');
    }
  }
  async function chooseBuyer(profile: Buyer | null, store: boolean) {
    const started = navigation.current;
    if (store && profile) {
      // A concurrent tab may already have reserved this name and version.
      // Keep both the selector and the product unchanged until the transaction commits.
      const next = { ...prefs, buyers: [...prefs.buyers, profile] };
      if ((await save([], undefined, next)) !== 'saved')
        throw new Error(
          t(
            'Could not save this buyer request. Check browser storage or reload to see requests saved in another tab.',
            'Kundenanfrage konnte nicht gespeichert werden. Browserspeicher prüfen oder Anfragen aus anderen Tabs neu laden.'
          )
        );
      setPrefs((latest) => mergePreferences(latest, prefs, next));
    }
    // Returning to the same URL with Forward does not restore the original dialog.
    if (started !== navigation.current || urlId() !== active) return;
    if (draft) {
      const updated = mutate(
        (next) => {
          next.buyer = profile;
        },
        t('Changed buyer request', 'Kundenanfrage geändert')
      );
      if (updated) close();
      else
        throw new Error(
          t('Reopen this product and try again.', 'Produkt erneut öffnen und wiederholen.')
        );
    } else {
      setPendingBuyer(profile);
      open('new');
    }
  }
  function fix(item: Issue) {
    close();
    if (!draft || !catalogue) return;
    const missing = Object.values(catalogue).find((template) => template.number === item.path);
    if (missing) {
      open('add', keyFor(missing));
      return;
    }
    if (item.path === 'definitions') {
      open('definitions');
      return;
    }
    if (
      item.group === 'reader' ||
      item.path.endsWith('administration.templateId') ||
      item.path.startsWith('$.') ||
      item.path.startsWith('/')
    ) {
      open('inspect');
      return;
    }
    if (item.group === 'identity') {
      go('identity', item.path);
      return;
    }
    if (item.group === 'input') {
      setIndex(0);
      go('maker');
      return;
    }
    const idx = Number(
      item.path.match(/submodels\[(\d+)\]/)?.[1] ??
        draft.environment.submodels?.indexOf(nameplate(draft)!) ??
        0
    );
    const i = Math.max(0, idx);
    setIndex(i);
    const sm = draft.environment.submodels?.[i];
    const code = codeOf(catalogue, sm);
    if (sm && code && 'key' in catalogue[code]) {
      go('fields', item.path);
      return;
    }
    if (sm && (code === '02034' || code === '02066')) {
      go('fields', fieldTarget(sm, i, item.path));
      return;
    }
    const indices = Array.from(
      item.path.matchAll(/(?:submodelElements|submodel_elements|value)\[(\d+)\]/g),
      (match) => Number(match[1])
    );
    const el = indices.length ? resolve(sm, indices) : undefined;
    const last = item.path.split('.').pop() || '';
    const name = el?.idShort ?? (item.path.startsWith('TypeNameOfProduct.') ? item.path : last);
    if (codeOf(catalogue, sm) === '02006') {
      if (/Markings\[[1-9]\d*\]/.test(item.path)) {
        go('fields', 'Markings');
        return;
      }
      if (['CountryCode', 'ManufacturerName', 'PostalCode', 'CityName'].includes(name)) {
        go('maker', name);
        return;
      }
      if (
        ['CompanyLogo', 'MarkingFile', 'TypeOfConformityRegulation', 'Markings'].includes(name) ||
        item.group === 'files'
      ) {
        go('files', name);
        return;
      }
      if (
        name.startsWith('TypeNameOfProduct') ||
        ['SerialNumber', 'UniqueProductIdentifier'].includes(name)
      ) {
        go('product', name);
        return;
      }
    }
    if (item.group === 'buyer' && !name) {
      open('buyer');
      return;
    }
    go('fields', fields(sm).some((f) => f.node.idShort === name) ? name : '');
  }
  if (!catalogue)
    return (
      <div className="boot">
        <img src="/studio-assets/mark.svg" alt="" width="42" />
        <h2>Supplier Studio</h2>
        {startup ? (
          <>
            <Feedback message={startup} />
            <button
              className="button primary"
              onClick={() => {
                setStartup('');
                setRetry(retry + 1);
              }}
            >
              Retry
            </button>
          </>
        ) : (
          <Loading label="Opening workspace…" />
        )}
      </div>
    );
  const isCreate =
    dialog === 'catalogue' || dialog === 'new' || dialog === 'copy' || dialog === 'add';
  return (
    <Language.Provider value={prefs.locale}>
      <div className="studio">
        <header className="top">
          <div className="container topInner">
            <button
              className="brand"
              onClick={() => visit()}
              aria-label={t('Supplier Studio home', 'Supplier Studio Startseite')}
            >
              <img src="/studio-assets/mark.svg" width="30" height="30" alt="" />
              <span>Supplier Studio</span>
            </button>
            {draft && (
              <>
                <span className="separator" />
                <button className="textButton backHome" onClick={() => visit()}>
                  <Icon name="grid" size={16} />
                  <span className="desktopOnly">{t('Products', 'Produkte')}</span>
                </button>
              </>
            )}
            <span className="spacer" />
            {draft && (
              <span className={'saveLabel ' + status} role="status">
                <Icon
                  name={status === 'saving' ? 'clock' : status === 'error' ? 'alert' : 'check'}
                  size={15}
                />
                <span>
                  {status === 'saving'
                    ? t('Saving…', 'Speichern…')
                    : status === 'error'
                      ? t('Not saved', 'Nicht gespeichert')
                      : t('Saved on this device', 'Lokal gespeichert')}
                </span>
              </span>
            )}
            <button
              className="locale"
              title={t('Switch language', 'Sprache wechseln')}
              aria-label={t('Switch to German', 'Auf Englisch wechseln')}
              onClick={() => settings({ ...prefs, locale: prefs.locale === 'en' ? 'de' : 'en' })}
            >
              <Icon name="globe" size={16} />
              {prefs.locale.toUpperCase()}
            </button>
            <Control
              icon="help"
              title={t('Help and sources', 'Hilfe und Quellen')}
              onClick={dialogTrigger(() => open('help'))}
            />
            {draft ? (
              <>
                <button
                  className="button light openTop"
                  onClick={dialogTrigger(() => open('open'))}
                >
                  <Icon name="folder" />
                  {t('Open file', 'Datei öffnen')}
                </button>
                <button
                  className="button primary reviewTop"
                  disabled={!!needed}
                  onClick={dialogTrigger(() => open('review'))}
                >
                  <span className="wideLabel">{t('Review package', 'Paket prüfen')}</span>
                  <span className="tinyLabel">{t('Review', 'Prüfen')}</span>
                  <Icon name="arrow" size={17} />
                </button>
              </>
            ) : standalone ? (
              <span className="badge neutral localMode">
                <Icon name="lock" size={14} />
                {t('On this Mac', 'Auf diesem Mac')}
              </span>
            ) : (
              <a className="button light fullLink" href="/">
                {t('Full editor', 'Vollständiger Editor')}
                <Icon name="external" size={15} />
              </a>
            )}
          </div>
        </header>
        {Object.entries(deleteWarnings).map(([id, label]) => (
          <div className="container mainAlert" key={id}>
            <div className="feedback error" role="alert">
              <Icon name="alert" size={17} />
              <span className="flex">
                {t(
                  'Could not delete “' + label + '”. Reload before trying again.',
                  '„' +
                    label +
                    '“ konnte nicht gelöscht werden. Vor dem nächsten Versuch neu laden.'
                )}
              </span>
              <Control
                icon="close"
                title={t('Dismiss deletion warning for ', 'Löschwarnung ausblenden für ') + label}
                onClick={() => {
                  setDeleteWarnings((current) => {
                    const remaining = { ...current };
                    delete remaining[id];
                    return remaining;
                  });
                  document.getElementById('studio-heading')?.focus();
                }}
              />
            </div>
          </div>
        ))}
        {(failed || error) && (
          <div className="container mainAlert">
            <Feedback message={failed} />
            {error !== failed && <Feedback message={error} />}
            {failed && draft && <BackupButton draft={draft} />}
          </div>
        )}
        {needed && draft ? (
          <section className="container mainAlert stack">
            {guideError ? (
              <>
                <Feedback message={guideError} />
                <div className="row gap-sm wrap">
                  <button className="button primary" onClick={retryGuide}>
                    {t('Retry', 'Erneut versuchen')}
                  </button>
                  <BackupButton draft={draft} />
                  <button className="button light" onClick={() => visit()}>
                    {t('Products', 'Produkte')}
                  </button>
                </div>
              </>
            ) : (
              <Loading label={t('Opening guide…', 'Vorlage wird geladen…')} />
            )}
          </section>
        ) : busy ? (
          <Loading label={busy} />
        ) : draft ? (
          <Editor
            key={draft.id}
            draft={draft}
            drafts={drafts}
            catalogue={catalogue}
            mutate={mutate}
            index={index}
            setIndex={setIndex}
            screen={screen}
            go={go}
            focus={focus}
            onAdd={(code) => open('add', code)}
            onBuyer={() => open('buyer')}
            onSource={() => open('datasheet')}
            onInspect={() => open('inspect')}
            onReview={() => open('review')}
            onHistory={() => open('history')}
            onCopy={() => open('copy')}
            onEdit={(d) => visit(d)}
            historyStep={historyStep}
            undo={back.length ? () => move(true) : undefined}
            redo={forward.length ? () => move(false) : undefined}
          />
        ) : (
          <Home
            catalogue={catalogue}
            drafts={drafts}
            onEdit={(d) => visit(d)}
            onBrowse={() => {
              setPendingBuyer(null);
              open('catalogue');
            }}
            onNew={() => {
              setPendingBuyer(null);
              open('new');
            }}
            onExample={() => void examples()}
            onOpen={() => open('open')}
            onImport={() => open('sheet')}
            onBuyer={() => open('buyer')}
            onBatch={() => open('batch')}
            onDelete={(d) => {
              setRemoving(d);
              open('delete');
            }}
          />
        )}
        {isCreate && (
          <CreateDialog
            catalogue={catalogue}
            close={close}
            browse={dialog === 'catalogue'}
            preferred={preferred}
            original={dialog === 'copy' ? draft : undefined}
            addTo={dialog === 'add' ? draft : undefined}
            buyer={pendingBuyer}
            submit={(guide, name, kind, keep) => {
              const code = keyFor(guide);
              if ('key' in guide) setCatalogue({ ...catalogue, [guide.key]: guide });
              if (dialog === 'add' && draft) {
                const idx = draft.environment.submodels?.length ?? 0;
                setDialog(null);
                if (
                  mutate(
                    (next) => attachTemplate(next, guide, keep),
                    t('Added ', 'Ergänzt ') + guide.title
                  )
                ) {
                  setIndex(idx);
                  go(code === '02006' ? 'maker' : 'fields');
                }
              } else if (dialog === 'copy' && draft)
                insert([duplicate(draft, name, kind)], t('Duplicated ', 'Kopiert ') + draft.label);
              else
                insert(
                  [createDraft(guide, name, kind, pendingBuyer)],
                  t('Created product', 'Produkt erstellt')
                );
            }}
          />
        )}
        {dialog === 'buyer' && (
          <BuyerDialog
            active={draft?.buyer ?? null}
            profiles={prefs.buyers}
            close={close}
            apply={chooseBuyer}
            start={!draft}
          />
        )}
        {dialog === 'open' && (
          <OpenDialog
            catalogue={catalogue}
            drafts={drafts}
            close={close}
            submit={(next, replaced, guide) => {
              if (guide && 'key' in guide) setCatalogue({ ...catalogue, [guide.key]: guide });
              if (replaced) {
                if (reserved.current.has(replaced.id)) return;
                next.citations = currentCitations(next);
                update(next, t('Reopened ', 'Erneut geöffnet ') + next.origin?.name);
                visit(next);
              } else
                insert(
                  [next],
                  next.restoredFrom
                    ? t('Restored backup · ', 'Sicherung wiederhergestellt · ') +
                        next.restoredFrom.name
                    : t('Opened ', 'Geöffnet ') + (next.origin?.name ?? next.label)
                );
            }}
          />
        )}
        {dialog === 'sheet' && (
          <ImportData
            catalogue={catalogue}
            drafts={drafts}
            prefs={prefs}
            close={close}
            apply={importProducts}
          />
        )}
        {dialog === 'batch' && (
          <BatchDialog
            drafts={drafts}
            verifyCatalogue={verifyCatalogue}
            close={close}
            open={(d) => visit(d)}
          />
        )}
        {dialog === 'delete' && removing && (
          <Modal
            title={t('Delete local draft?', 'Lokalen Entwurf löschen?')}
            onClose={() => {
              if (!deleting) close();
            }}
          >
            <p>
              {t(
                'Delete this product and its local history on this device? Downloaded files are unaffected.',
                'Produkt und lokalen Verlauf löschen? Heruntergeladene Dateien bleiben erhalten.'
              )}
            </p>
            <strong>{removing.label}</strong>
            <div className="actions">
              <button className="button light" disabled={deleting} onClick={close}>
                {t('Cancel', 'Abbrechen')}
              </button>
              <button
                className="button dangerButton"
                disabled={deleting}
                onClick={() => void deleteDraft(removing)}
              >
                {t('Delete draft', 'Entwurf löschen')}
              </button>
            </div>
          </Modal>
        )}
        {draft && dialog === 'review' && (
          <Review
            draft={draft}
            drafts={drafts}
            verifyCatalogue={verifyCatalogue}
            close={close}
            fix={fix}
            definitions={() => open('definitions')}
            buyer={() => open('buyer')}
            mutate={mutate}
          />
        )}
        {draft && dialog === 'history' && <History draft={draft} close={close} />}
        {draft && (dialog === 'inspect' || dialog === 'definitions') && (
          <Inspector
            draft={draft}
            catalogue={catalogue}
            mutate={mutate}
            showDefinitions={dialog === 'definitions'}
            close={close}
          />
        )}
        {draft && dialog === 'datasheet' && (
          <Datasheet d={draft} catalogue={catalogue} close={close} mutate={mutate} />
        )}
        {dialog === 'help' && (
          <Modal
            title={t('Help and sources', 'Hilfe und Quellen')}
            onClose={close}
            eyebrow="Supplier Studio"
          >
            <h3>{t('Create, check and deliver', 'Erstellen, prüfen und ausliefern')}</h3>
            <p>
              {t(
                'Start a new unit, open an existing file or map a spreadsheet. Select a buyer request only when you have one. Use the review panel to fix missing fields and download the checked file.',
                'Produkt anlegen, Datei öffnen oder Tabelle zuordnen. Optional eine Kundenanfrage auswählen. Im Prüfbereich fehlende Felder korrigieren und geprüfte Datei herunterladen.'
              )}
            </p>
            <p>
              {standalone
                ? t(
                    'Drafts and history are stored on this Mac. Files and checks are processed here. Export important work before removing the app’s site data.',
                    'Entwürfe und Verlauf bleiben auf diesem Mac. Dateien werden hier verarbeitet. Vor dem Löschen der App-Daten wichtige Arbeit exportieren.'
                  )
                : t(
                    'Drafts and history are stored in this browser on this device. Uploads and checks are processed by your configured editor service. Clearing site data removes drafts. Download important work before leaving.',
                    'Entwürfe und Verlauf bleiben in diesem Browser. Dateien und Prüfungen verarbeitet der konfigurierte Editor-Dienst. Beim Löschen der Websitedaten gehen Entwürfe verloren. Wichtige Arbeit herunterladen.'
                  )}
            </p>
            <h3>{t('Model and template sources', 'Modell und Vorlagen')}</h3>
            <div className="stack gap-sm">
              {[
                [
                  'AAS 3.1.2 · ' + t('Metamodel', 'Metamodell'),
                  'https://industrialdigitaltwin.io/aas-specifications/IDTA-01001/v3.1.2/index.html',
                ],
                [
                  'AASX · ' + t('Package format', 'Paketformat'),
                  'https://industrialdigitaltwin.io/aas-specifications/IDTA-01005/v3.1/aasx.html',
                ],
                [
                  'IDTA · ' + t('Submodel templates', 'Teilmodellvorlagen') + ' · CC BY 4.0',
                  'https://github.com/admin-shell-io/submodel-templates',
                ],
                [
                  t('CC BY 4.0 licence', 'Lizenz CC BY 4.0'),
                  'https://creativecommons.org/licenses/by/4.0/',
                ],
                ...(standalone
                  ? []
                  : [
                      [t('Full template editor', 'Vollständiger Vorlageneditor'), '/'],
                      [
                        t('Inter font licence', 'Schriftlizenz Inter'),
                        '/studio-assets/Inter-LICENSE.txt',
                      ],
                    ]),
              ].map(([label, url]) => (
                <a key={url} className="textButton" target="_blank" rel="noreferrer" href={url}>
                  {label}
                  <Icon name="external" size={15} />
                </a>
              ))}
            </div>
            <p className="caption">
              {t(
                'Templates and field notes come from the Industrial Digital Twin Association. The studio creates instances and adapts field labels and guidance.',
                'Vorlagen und Hinweise stammen von der Industrial Digital Twin Association. Studio erstellt Instanzen und passt Feldnamen und Erläuterungen an.'
              )}
            </p>
            <p className="caption">
              {t(
                'The local checks are not a certification or legal assessment. The example uses fictional data.',
                'Lokale Prüfungen sind keine Zertifizierung oder rechtliche Bewertung. Die Beispieldaten sind fiktiv.'
              )}
            </p>
          </Modal>
        )}
      </div>
    </Language.Provider>
  );
}

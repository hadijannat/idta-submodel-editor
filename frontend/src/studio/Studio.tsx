import { useEffect, useRef, useState } from 'react';
import { managed, standalone, studioOnly } from './runtime';
import { can, lockWorkspace } from './webSession';
import StudioWeb from './StudioWeb';
import { useProductNavigation } from './useProductNavigation';
import { useWorkspace } from './useWorkspace';
import BuyerDialog from './BuyerDialog';
import AgreementDesigner from './AgreementDesigner';
import BuyerDesigner from './BuyerDesigner';
import IncomingInspection from './IncomingInspection';
import { editDraft, emptyHistory, moveEdit, remember, stamp } from './draftHistory';
import { reviewTarget } from './issueTarget';
import { useProductGuides } from './useGuide';
import { makeExamples } from './catalogueExamples';
import Editor from './Editor';
import Home from './Home';
import CreateDialog from './CreateDialog';
import ImportData from './ImportData';
import UndoImportDialog from './UndoImportDialog';
import ProductBackupDialog from './ProductBackupDialog';
import { Datasheet } from './Datasheet';
import { BackupButton, History, Inspector } from './Inspect';
import { OpenDialog } from './OpenDialog';
import { Language } from './locale';
import { attachTemplate, createDraft, currentCitations, duplicate, keyFor } from './model';
import Review from './Review';
import Exchange, { type Candidate } from './exchange/Exchange';
import { useLogin } from './exchange/useExchange';
import { BatchDialog } from './BatchDialog';
import { dialogTrigger } from './dialogTrigger';
import { Control, Feedback, Icon, Loading, Modal } from './ui';
import type { Buyer, Code, Draft, Issue, Mutate, Preferences, Screen } from './types';
import './studio.css';

type Dialog =
  | 'new'
  | 'guides'
  | 'catalogue'
  | 'open'
  | 'sheet'
  | 'undoImport'
  | 'productBackup'
  | 'buyer'
  | 'designer'
  | 'agreement'
  | 'incoming'
  | 'review'
  | 'history'
  | 'inspect'
  | 'definitions'
  | 'add'
  | 'copy'
  | 'datasheet'
  | 'delete'
  | 'batch'
  | 'exchange'
  | 'help'
  | null;

export default function Studio() {
  return managed ? <StudioWeb Editor={Workspace} /> : <Workspace locked={false} />;
}

function Workspace({ locked }: { locked: boolean }) {
  const [dialog, setDialog] = useState<Dialog>(null);
  const access = useLogin();
  const [candidate, setCandidate] = useState<Candidate>();
  const [batchIds, setBatchIds] = useState<ReadonlySet<string>>();
  const [preferred, setPreferred] = useState<Code>();
  const [pendingBuyer, setPendingBuyer] = useState<Buyer | null>(null);
  const [removing, setRemoving] = useState<Draft>();
  const [index, setIndex] = useState(0);
  const [screen, setScreen] = useState<Screen>('maker');
  const [focus, setFocus] = useState({ key: '', sequence: 0 });
  const [deleting, setDeleting] = useState(false);
  const [deleteWarnings, setDeleteWarnings] = useState<Record<string, string>>({});
  const [error, setError] = useState('');
  const [busy, setBusy] = useState('');
  const [historyStep, setHistoryStep] = useState(0);
  const [edits, setEdits] = useState(emptyHistory);
  // Imports and deletions publish only after IndexedDB commits. Keep those drafts
  // reserved across hash navigation, including callbacks from an earlier render.
  const reserved = useRef(new Set<string>());
  const navigation = useProductNavigation(() => {
    // Back and Forward change the destination, but a pending save still owns its modal.
    // Keep unsaved buyer terms open over the destination. A hash change
    // must never turn a new-product action into an edit of that product.
    if (!reserved.current.size)
      setDialog((value) => (value === 'designer' || value === 'agreement' ? value : null));
    setIndex(0);
    setScreen('maker');
    setFocus({ key: '', sequence: 0 });
    setEdits(emptyHistory);
  });
  const active = can('author') ? navigation.active : '';
  const {
    catalogue,
    setCatalogue,
    startup,
    retry,
    draft,
    drafts,
    latest,
    updateDraft,
    addDrafts,
    removeDraft,
    commit,
    importDrafts,
    restoreProducts,
    lastImport,
    finishImport,
    status,
    failed,
    verifyCatalogue,
    prefs,
    settings,
  } = useWorkspace(active, setError);
  const {
    needed,
    error: guideError,
    retry: retryGuide,
  } = useProductGuides(draft, catalogue, setCatalogue);
  const t = (en: string, de: string) => (prefs.locale === 'de' ? de : en);
  useEffect(() => {
    document.documentElement.lang = prefs.locale;
    document.title = (!locked && draft?.label ? draft.label + ' · ' : '') + 'Supplier Studio';
  }, [prefs.locale, draft?.label, locked]);
  // A product change can unmount the opener. Keep an existing field or dialog
  // focused, and give the keyboard a starting point if focus fell back to the page.
  const visibleDraft = locked || busy || needed ? undefined : draft?.id;
  useEffect(() => {
    if (
      visibleDraft &&
      document.activeElement === document.body &&
      !document.querySelector('dialog[open]')
    )
      document.getElementById('studio-heading')?.focus();
  }, [visibleDraft]);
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
    navigation.show(next?.id || '');
    setIndex(0);
    // Opening a replacement can reuse the same draft ID and submodel index.
    // Always discard local editor inputs from the previous visit.
    setFocus((last) => ({ key: '', sequence: last.sequence + 1 }));
    setScreen('maker');
    setPendingBuyer(null);
    setEdits(emptyHistory);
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
    updateDraft(stamp(next, action, Date.now()));
  }
  function editableDraft() {
    const previous = latest(active);
    if (
      !previous ||
      reserved.current.has(active) ||
      previous.rev !== draft?.rev ||
      !navigation.settled()
    ) {
      setError(
        t(
          'The draft changed during this action. Check the current product and try again.',
          'Der Entwurf wurde inzwischen geändert. Produkt prüfen und erneut versuchen.'
        )
      );
      return;
    }
    return previous;
  }
  const mutate: Mutate = (change, action) => {
    const previous = editableDraft();
    if (!previous) return false;
    try {
      const next = editDraft(previous, change);
      if (!next) {
        setError(
          t(
            'The model would exceed 6 MiB. Reduce inline data. Your draft is unchanged.',
            'Das Modell würde 6 MiB überschreiten. Eingebettete Daten verkleinern. Der Entwurf bleibt unverändert.'
          )
        );
        return false;
      }
      setError('');
      setEdits((history) => remember(history, previous));
      update(next, action);
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    }
  };
  function move(direction: 'undo' | 'redo') {
    const previous = editableDraft();
    if (!previous) return;
    const result = moveEdit(edits, previous, direction);
    if (!result) return;
    setHistoryStep((step) => step + 1);
    setEdits(result.history);
    if (index >= (result.next.environment.submodels?.length ?? 0)) {
      setIndex(0);
      go('maker');
    }
    update(
      result.next,
      direction === 'undo'
        ? t('Undid edit', 'Änderung rückgängig')
        : t('Redid edit', 'Änderung wiederholt')
    );
  }
  function insert(items: Draft[], reason: string, openFirst = true) {
    const saved = items.map((d) => stamp(d, reason, Date.now()));
    addDrafts(saved);
    if (openFirst) visit(saved[0]);
  }
  async function importProducts(items: Draft[], mapping?: Preferences['mappings'][number]) {
    if (reserved.current.size)
      throw new Error(
        t('Wait for the current save to finish.', 'Bitte den laufenden Speichervorgang abwarten.')
      );
    reserved.current = new Set(items.map((item) => item.id));
    try {
      const importedAt = Date.now();
      const saved = items.map((d) =>
        stamp(d, t('Imported from spreadsheet', 'Aus Tabelle importiert'), importedAt)
      );
      const preferences = mapping
        ? { ...prefs, mappings: [...prefs.mappings, mapping] }
        : undefined;
      // The preview owns these edits until the products and optional mapping commit together.
      const result = await importDrafts(saved, preferences);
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
      close();
    } finally {
      reserved.current.clear();
    }
  }
  async function completeImport(undo: boolean) {
    if (!lastImport || reserved.current.size || !navigation.settled()) {
      throw new Error(
        t('Wait for the current operation to finish.', 'Bitte den laufenden Vorgang abwarten.')
      );
    }
    reserved.current = new Set(lastImport.rows.map(({ id }) => id));
    try {
      const result = await finishImport(
        lastImport,
        undo ? t('Spreadsheet import undone', 'Tabellenimport rückgängig gemacht') : undefined
      );
      if (result !== 'saved') {
        throw new Error(
          result === 'unavailable'
            ? t(
                'Storage error. No changes were made. Back up your work before reloading.',
                'Speicherfehler. Keine Änderungen. Arbeit vor dem Neuladen sichern.'
              )
            : t(
                'The import or a product changed. No changes were made. Reload to see the latest state.',
                'Der Import oder ein Produkt wurde geändert. Keine Änderungen vorgenommen. Zum Aktualisieren neu laden.'
              )
        );
      }
      if (undo) for (const row of lastImport.rows) if (row.rev === 1) navigation.leave(row.id);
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
      const result = await removeDraft(item);
      if (result === 'conflict') {
        // A rejected delete outlives the dialog, even if the user has switched products.
        setDeleteWarnings((current) => ({ ...current, [item.id]: item.label }));
      }
      if (result === 'saved') navigation.leave(item.id);
    } finally {
      reserved.current.clear();
      setDeleting(false);
      setRemoving(undefined);
      setDialog((openDialog) => (openDialog === 'delete' ? null : openDialog));
    }
  }
  async function examples() {
    if (!catalogue || busy) return;
    const current = navigation.mark();
    setBusy(t('Preparing two example products…', 'Zwei Beispielprodukte vorbereiten…'));
    setError('');
    try {
      const products = await makeExamples(catalogue);
      // A user who already returned Home should see the two saved examples there.
      insert(products, t('Opened example', 'Beispiel geöffnet'), current());
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy('');
    }
  }
  async function saveBuyer(profile: Buyer) {
    // A concurrent tab may already have reserved this name and version.
    // Keep both the selector and the product unchanged until the transaction commits.
    const next = { ...prefs, buyers: [...prefs.buyers, profile] };
    if ((await commit([], next)) !== 'saved')
      throw new Error(
        t(
          'Could not save this buyer request. Check browser storage or reload to see requests saved in another tab.',
          'Kundenanfrage konnte nicht gespeichert werden. Browserspeicher prüfen oder Anfragen aus anderen Tabs neu laden.'
        )
      );
  }
  async function chooseBuyer(profile: Buyer | null, store: boolean) {
    const current = navigation.mark();
    if (store && profile) await saveBuyer(profile);
    // Returning to the same URL with Forward does not restore the original dialog.
    if (!current()) return;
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
      open('new', profile?.schemaVersion === 2 ? profile.guides[0].guide : undefined);
    }
  }
  function fix(item: Issue) {
    close();
    if (!draft || !catalogue) return;
    const target = reviewTarget(draft, catalogue, item);
    if ('dialog' in target) {
      open(target.dialog, target.code);
      return;
    }
    if (target.index !== undefined) setIndex(target.index);
    go(target.screen, target.key);
  }
  if (!catalogue)
    return (
      <div className="boot">
        <img src="/studio-assets/mark.svg" alt="" width="42" />
        <h2>Supplier Studio</h2>
        {startup ? (
          <>
            <Feedback message={startup} />
            <button className="button primary" onClick={retry}>
              Retry
            </button>
          </>
        ) : (
          <Loading label="Opening workspace…" />
        )}
      </div>
    );
  const isCreate =
    dialog === 'catalogue' ||
    dialog === 'guides' ||
    dialog === 'new' ||
    dialog === 'copy' ||
    dialog === 'add';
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
                <button
                  className="textButton backHome"
                  aria-label={t('Products', 'Produkte')}
                  onClick={() => visit()}
                >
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
              onClick={() =>
                settings({
                  ...prefs,
                  locale: prefs.locale === 'en' ? 'de' : 'en',
                })
              }
            >
              <Icon name="globe" size={16} />
              <span>{t('German', 'Englisch')}</span>
            </button>
            {managed && (
              <Control
                icon="lock"
                title={t('Lock workspace', 'Arbeitsbereich sperren')}
                onClick={lockWorkspace}
              />
            )}
            {access.login && (
              <Control
                icon="link"
                title={t('Exchange with a buyer', 'Austausch mit einem Kunden')}
                onClick={dialogTrigger(() => {
                  setCandidate(undefined);
                  open('exchange');
                })}
              />
            )}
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
                  id="studio-review"
                  className="button primary reviewTop"
                  disabled={!!needed}
                  onClick={dialogTrigger(() => open('review'))}
                >
                  <span className="wideLabel">{t('Review package', 'Paket prüfen')}</span>
                  <span className="tinyLabel">{t('Review', 'Prüfen')}</span>
                  <Icon name="arrow" size={17} />
                </button>
              </>
            ) : managed ? null : standalone ? (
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
            undo={edits.back.length ? () => move('undo') : undefined}
            redo={edits.forward.length ? () => move('redo') : undefined}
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
            onNew={(code) => {
              setPendingBuyer(null);
              if (code === 'all') open('guides');
              else open('new', code);
            }}
            onExample={() => void examples()}
            onOpen={() => open('open')}
            onImport={() => open('sheet')}
            lastImport={lastImport}
            onUndoImport={() => open('undoImport')}
            onBackup={() => open('productBackup')}
            onBuyer={() => open('buyer')}
            onDesign={() => open('designer')}
            onAgreement={() => open('agreement')}
            onInspect={() => open('incoming')}
            onBatch={(visible) => {
              setBatchIds(visible);
              open('batch');
            }}
            onDelete={(d) => {
              setRemoving(d);
              open('delete');
            }}
          />
        )}
        {!locked && dialog === 'productBackup' && can('author') && (
          <ProductBackupDialog drafts={drafts} verify={verifyCatalogue} restore={restoreProducts} close={close} />
        )}
        {isCreate && (
          <CreateDialog
            catalogue={catalogue}
            close={close}
            browse={dialog === 'catalogue'}
            showAll={dialog === 'guides'}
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
        {dialog === 'agreement' && can('issue') && <AgreementDesigner close={close} />}
        {dialog === 'incoming' && (
          <IncomingInspection profiles={prefs.buyers} catalogue={catalogue} close={close} />
        )}
        {dialog === 'designer' && (
          <BuyerDesigner
            catalogue={catalogue}
            profiles={prefs.buyers}
            close={close}
            save={saveBuyer}
            start={(profile) => {
              setPendingBuyer(profile);
              open('new', profile.guides[0].guide);
            }}
          />
        )}
        {dialog === 'buyer' && (
          <BuyerDialog
            catalogue={catalogue}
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
            visibleIds={batchIds}
            verifyCatalogue={verifyCatalogue}
            close={close}
            open={(d) => visit(d)}
          />
        )}
        {dialog === 'undoImport' && lastImport && (
          <UndoImportDialog snapshot={lastImport} close={close} finish={completeImport} />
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
            catalogue={catalogue}
            draft={draft}
            drafts={drafts}
            verifyCatalogue={verifyCatalogue}
            close={close}
            fix={fix}
            definitions={() => open('definitions')}
            buyer={() => open('buyer')}
            mutate={mutate}
            exchange={
              access.login
                ? (checked) => {
                    setCandidate(checked);
                    open('exchange');
                  }
                : undefined
            }
          />
        )}
        {dialog === 'exchange' && access.login && (
          <Exchange access={access} candidate={candidate} close={close} />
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
                ...(studioOnly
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

import { useEffect, useRef, useState } from 'react';
import { download, filename, size, upload, validateBuyer, designPending } from './api';
import { buyerFeedback, ruleCount, sameRequest } from './buyerRequest';
import {
  byteLength,
  copyTerms,
  designProblem,
  emptyRequest,
  firstRuleProblem,
  nextRevision,
  packageProblem,
} from './designer';
import { useText } from './locale';
import { examples } from './model';
import { Feedback, FilePicker, Icon, Modal } from './ui';
import BuyerSummary from './BuyerSummary';
import PackageControls from './PackageControls';
import DesignerGuides from './DesignerGuides';
import DesignerFields from './DesignerFields';
import TermChanges from './TermChanges';
import type { Buyer, BuyerRequest, Catalogue, Code } from './types';
import './designer.css';

type Props = {
  catalogue: Catalogue;
  profiles: Buyer[];
  currentBuyers: () => Promise<Buyer[]>;
  close: () => void;
  save: (buyer: BuyerRequest) => Promise<void>;
  start: (buyer: BuyerRequest) => void;
};

type Step = 'guides' | 'fields' | 'delivery' | 'review';
type Checked = Awaited<ReturnType<typeof validateBuyer>>;
type Task = 'import' | 'validate' | 'save' | 'download';
type Selection = { code: Code; field?: string };

export default function BuyerDesigner({
  catalogue,
  profiles,
  currentBuyers,
  save,
  close,
  start,
}: Props) {
  const t = useText();
  const [buyer, setBuyer] = useState(emptyRequest);
  const [view, setView] = useState<Step>('guides');
  const [selection, select] = useState<Selection>();
  const [base, setBase] = useState<Buyer>();
  const [downloads, remember] = useState<Buyer[]>([]);

  const [source, sourceIndex] = useState('');
  const [langs, setLangs] = useState('');
  const [checked, verify] = useState<Checked>();
  const [error, setError] = useState('');
  const [feedback, notify] = useState('');
  const [rejected, reject] = useState(false);
  const [busy, working] = useState<Task>();
  const [dirty, mark] = useState(false);
  const [pending, confirm] = useState<() => void>();
  const job = useRef<AbortController | null>(null);
  const stepHeading = useRef<HTMLHeadingElement>(null);
  const options = [...examples, ...profiles];
  const originals = [...options, ...downloads, ...(base ? [base] : [])];
  const group = buyer.guides.find((g) => g.guide === selection?.code) ?? buyer.guides[0];
  const labels: Record<Step, string> = {
    guides: t('Guides', 'Vorlagen'),
    fields: t('Field rules', 'Feldregeln'),
    delivery: t('Delivery', 'Lieferung'),
    review: t('Review and share', 'Prüfen und teilen'),
  };
  const problem = designProblem(buyer, originals, t);
  const counts = ruleCount(buyer);
  const isStored = profiles.some(
    (p) => p.name === buyer.name && p.version === buyer.version && sameRequest(p, buyer)
  );
  const issued = checked && sameRequest(checked.buyer, buyer);
  const sizeText = size(byteLength(buyer)) + ' / 64 KiB';
  useEffect(
    () => () => {
      job.current?.abort();
    },
    []
  );
  useEffect(() => {
    if (!dirty) return;
    designPending(true);
    const warn = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = true;
    };
    window.addEventListener('beforeunload', warn);
    return () => {
      window.removeEventListener('beforeunload', warn);
      designPending(false);
    };
  }, [dirty]);

  function clear() {
    verify(undefined);
    setError('');
    notify('');
  }
  function change(patch: Partial<BuyerRequest>) {
    clear();
    setBuyer((old) => ({ ...old, ...patch }));
    mark(true);
  }
  function guard(action: () => void) {
    if (dirty) confirm(() => action);
    else action();
  }
  function cancelRead() {
    if (!job.current || busy === 'save' || busy === 'download') return;
    if (busy === 'import') reject(true);
    job.current.abort();
    job.current = null;
    working(undefined);
  }
  function leave() {
    if (busy === 'save' || busy === 'download') return;
    guard(() => {
      cancelRead();
      close();
    });
  }
  function move(step: Step) {
    setView(step);
    setError('');
    notify('');
    if (stepHeading.current) {
      stepHeading.current.focus({ preventScroll: true });
      stepHeading.current.closest('dialog')?.scrollTo(0, 0);
    }
  }
  function edit(code: Code, field?: string) {
    select({ code, field });
    move('fields');
  }
  function openCopy(original: Buyer | undefined, index: string) {
    const value = original ? copyTerms(original, catalogue) : emptyRequest();
    const converted = original?.schemaVersion === 1;
    if (converted) value.version = nextRevision(original, originals);
    sourceIndex(index);
    setBase(original);

    setBuyer(value);
    setLangs(value.languages.join(', '));
    select(undefined);
    mark(!!converted);
    reject(false);
    clear();
    move('guides');
  }
  function revision() {
    const original = checked?.buyer ?? buyer;
    const index = options.findIndex((p) => sameRequest(p, original));
    sourceIndex(index < 0 ? 'current' : String(index));
    setBase(original);

    change({ version: nextRevision(original, originals) });
    move('guides');
  }
  async function run(task: Task, action: (signal: AbortSignal) => Promise<void>) {
    if (job.current) return;
    const controller = new AbortController();
    job.current = controller;
    working(task);
    setError('');
    notify('');
    try {
      await action(controller.signal);
    } catch (e) {
      if (controller.signal.aborted) return;
      if (task === 'import') reject(true);
      if (task === 'save' || task === 'download') verify(undefined);
      setError(buyerFeedback(e, t));
    } finally {
      if (job.current === controller) {
        job.current = null;
        if (!controller.signal.aborted) working(undefined);
      }
    }
  }
  function load(file: File) {
    guard(
      () =>
        void run('import', async (signal) => {
          const original = await upload(file, 'request', undefined, signal);
          if (!signal.aborted) openCopy(original, 'file');
        })
    );
  }
  function review() {
    move('review');
    if (problem || rejected || checked) return;
    void run('validate', async (signal) => {
      const result = await validateBuyer(buyer, signal);
      if (!signal.aborted) verify(result);
    });
  }
  function persist(action: 'download' | 'save' | 'start') {
    if (!checked || !issued || problem || rejected) return;
    void run(action === 'download' ? 'download' : 'save', async (signal) => {
      const value = checked.buyer;
      if (action === 'download') {
        // Download need not create a persistent record. Still honour any
        // revision another tab committed since this workspace loaded.
        if (!isStored) {
          const conflict = designProblem(value, await currentBuyers(), t);
          if (conflict) throw new Error(conflict);
          if (signal.aborted) return;
        }
        const ok = await download(
          filename(value.name + '-' + value.version) + '.request.json',
          checked.data,
          'application/json'
        );
        if (!signal.aborted && ok) {
          if (
            !isStored &&
            !downloads.some((p) => p.name === value.name && p.version === value.version)
          )
            remember((issued) => [...issued, value]);
          mark(false);
          notify(
            t(
              'Request download prepared. Keep this copy to inspect the delivery.',
              'Anfrage zum Download bereit. Diese Kopie für die Wareneingangsprüfung aufbewahren.'
            )
          );
        }
        return;
      }
      if (!isStored) await save(value);
      if (signal.aborted) return;

      mark(false);
      if (action === 'start') start(value);
      else
        notify(
          t(
            'Saved on this device. The original revision stays available.',
            'Auf diesem Gerät gespeichert. Die ursprüngliche Version bleibt verfügbar.'
          )
        );
    });
  }
  const route = Object.keys(labels) as Step[];
  const next = route[route.indexOf(view) + 1];
  const previous = route[route.indexOf(view) - 1];
  const validationIssue = error.match(/^([^,]+), rule (\d+)\./);
  const localIssue = view === 'review' && problem ? firstRuleProblem(buyer, t) : undefined;
  const invalid =
    localIssue?.group ??
    (validationIssue && buyer.guides.find((g) => g.guide === validationIssue[1]));
  const badField =
    localIssue?.field ?? (invalid && invalid.rules[Number(validationIssue?.[2]) - 1]?.field);
  return (
    <Modal
      title={t('Buyer Requirements Designer', 'Anforderungen gestalten')}
      eyebrow={t('Procurement · Request schema v2', 'Einkauf · Anfrageschema v2')}
      wide
      onClose={leave}
    >
      <div className="designer">
        {pending && (
          <Modal
            title={t('Discard unsaved request changes?', 'Ungespeicherte Änderungen verwerfen?')}
            onClose={() => confirm(undefined)}
          >
            <p className="intro">
              {t(
                'Your saved requests and downloaded files will stay unchanged.',
                'Gespeicherte Anfragen und heruntergeladene Dateien bleiben unverändert.'
              )}
            </p>
            <div className="actions">
              <button type="button" className="button light" onClick={() => confirm(undefined)}>
                {t('Keep editing', 'Weiter bearbeiten')}
              </button>
              <button
                type="button"
                className="button dangerButton"
                onClick={() => {
                  confirm(undefined);
                  pending();
                }}
              >
                {t('Discard changes', 'Änderungen verwerfen')}
              </button>
            </div>
          </Modal>
        )}
        <fieldset disabled={!!busy}>
          <nav className="designSteps" aria-label={t('Design steps', 'Entwurfsschritte')}>
            {route.map((step, i) => (
              <button
                type="button"
                key={step}
                disabled={(step === 'fields' && !group) || (rejected && step !== 'guides')}
                aria-current={view === step ? 'step' : undefined}
                onClick={() => (step === 'review' ? review() : move(step))}
              >
                <span>{i + 1}</span>
                {labels[step]}
              </button>
            ))}
          </nav>
          <h3 ref={stepHeading} tabIndex={-1} className="designStepTitle">
            {labels[view]}
          </h3>
          {view === 'guides' && (
            <>
              <div className="designIdentity">
                <label className="field">
                  <span>{t('Request name', 'Name der Anfrage')}</span>
                  <input
                    disabled={rejected}
                    value={buyer.name}
                    placeholder={t('e.g. Process pumps', 'z. B. Prozesspumpen')}
                    onChange={(e) => change({ name: e.target.value })}
                  />
                </label>
                <label className="field">
                  <span>{t('Revision', 'Version')}</span>
                  <input
                    disabled={rejected}
                    value={buyer.version}
                    onChange={(e) => change({ version: e.target.value })}
                  />
                </label>
                <label className="field">
                  <span>{t('Start from', 'Ausgangsbasis')}</span>
                  <select
                    value={source}
                    onChange={(e) => {
                      const choice = e.target.value;
                      guard(() =>
                        openCopy(choice === '' ? undefined : options[Number(choice)], choice)
                      );
                    }}
                  >
                    <option value="">{t('Blank request', 'Leere Anfrage')}</option>
                    {source === 'current' && (
                      <option value="current" disabled>
                        {t('Current request', 'Aktuelle Anfrage')}
                      </option>
                    )}
                    {source === 'file' && (
                      <option value="file" disabled>
                        {t('Imported request', 'Importierte Anfrage')}
                      </option>
                    )}
                    {options.map((p, i) => (
                      <option key={i} value={i}>
                        {p.name} · v{p.version}
                        {p.schemaVersion === 1 ? ' (v1)' : ''}
                      </option>
                    ))}
                  </select>
                </label>
                <FilePicker
                  accept=".json,application/json"
                  label={t('Import JSON', 'JSON importieren')}
                  onFiles={(files) => load(files[0])}
                />
              </div>
              {base && (
                <div className="designBase">
                  <span>
                    {base.schemaVersion === 1
                      ? t(
                          'Copied the original v1 terms into a separate v2 request.',
                          'Die v1-Vorgaben wurden in eine eigene v2-Anfrage kopiert.'
                        )
                      : t('Based on', 'Ausgangsbasis')}{' '}
                    <b>
                      {base.name} · v{base.version}
                    </b>
                  </span>
                  {base.schemaVersion === 2 && (
                    <button
                      type="button"
                      className="textButton"
                      onClick={() => change({ version: nextRevision(base, originals) })}
                    >
                      {t('Suggest next revision', 'Nächste Version vorschlagen')}
                    </button>
                  )}
                </div>
              )}
              {rejected ? (
                <button
                  type="button"
                  className="button light"
                  onClick={() => {
                    reject(false);
                    setError('');
                  }}
                >
                  {t('Return to previous request', 'Zur bisherigen Anfrage zurückkehren')}
                </button>
              ) : (
                <DesignerGuides buyer={buyer} catalogue={catalogue} change={change} edit={edit} />
              )}
            </>
          )}
          {view === 'fields' && group && (
            <DesignerFields
              buyer={buyer}
              group={group}
              catalogue={catalogue}
              change={change}
              choose={(code) => select({ code })}
              initialField={selection?.code === group.guide ? selection?.field : undefined}
            />
          )}
          {view === 'delivery' && (
            <div className="designColumns">
              <section className="designPane">
                <h3>{t('Delivery conditions', 'Lieferbedingungen')}</h3>
                <PackageControls
                  buyer={buyer}
                  patch={change}
                  langs={langs}
                  setLangs={(value) => {
                    setLangs(value);
                    change({ languages: value.split(/[,\s]+/).filter(Boolean) });
                  }}
                />
                <Feedback message={packageProblem(buyer, t)} />
              </section>
              <aside className="designPane designExplanation">
                <Icon name="shield" size={27} />
                <h3>{t('What the supplier must meet', 'Was der Lieferant erfüllen muss')}</h3>
                <p>
                  {t(
                    'Each selected guide and its template checks apply. Required rules block a delivery. Recommendations remain visible as advice.',
                    'Alle gewählten Vorlagen und deren Prüfungen gelten. Pflichtregeln blockieren die Lieferung. Empfehlungen erscheinen als Hinweise.'
                  )}
                </p>
                <p>
                  {t(
                    'The product name languages, serial number, product link, logo and marking options require exactly one Digital Nameplate 4.0.',
                    'Sprachen für Produktnamen, Seriennummer, Produktlink, Logo und Kennzeichnung verlangen genau ein digitales Typenschild 4.0.'
                  )}
                </p>
                <p>
                  {t(
                    'Use AASX to include attachments or require a second reading with BaSyx. The checks apply to the exported product.',
                    'AASX für eingebettete Dateien oder eine zweite Prüfung mit BaSyx verwenden. Geprüft wird das exportierte Produkt.'
                  )}
                </p>
              </aside>
            </div>
          )}
          {view === 'review' && (
            <>
              {base && <TermChanges source={base} current={buyer} />}
              <BuyerSummary
                buyer={buyer}
                catalogue={catalogue}
                digest={checked?.digest}
                edit={edit}
              />
              {issued && !problem && (
                <Feedback
                  kind="ok"
                  message={t(
                    'Request checked. Keep the original file for incoming inspection. Product checks run separately.',
                    'Anfrage geprüft. Originaldatei für die Wareneingangsprüfung aufbewahren. Die Produktprüfung erfolgt separat.'
                  )}
                />
              )}
              {problem && <Feedback message={problem} />}
              {invalid && badField && (
                <button className="textButton" onClick={() => edit(invalid.guide, badField)}>
                  {t('Edit field', 'Feld bearbeiten')} · {badField}
                </button>
              )}
            </>
          )}
        </fieldset>
        {busy && (
          <div className="designProgress" role="status">
            {t('Working…', 'In Bearbeitung…')}
            {(busy === 'import' || busy === 'validate') && (
              <button type="button" className="textButton" onClick={cancelRead}>
                {t('Cancel', 'Abbrechen')}
              </button>
            )}
          </div>
        )}
        <Feedback message={error} />
        <Feedback message={feedback} kind="ok" />
        <div className="designFoot">
          <div className="designStats">
            <strong>
              {buyer.guides.length}{' '}
              {buyer.guides.length === 1 ? t('guide', 'Vorlage') : t('guides', 'Vorlagen')} ·{' '}
              {counts} {counts === 1 ? t('rule', 'Regel') : t('rules', 'Regeln')}
            </strong>
            <small>
              {sizeText}
              {isStored
                ? ' · ' + t('Saved', 'Gespeichert')
                : dirty
                  ? ' · ' + t('Unsaved', 'Ungespeichert')
                  : ''}
            </small>
          </div>
          {previous && (
            <button className="button light" disabled={!!busy} onClick={() => move(previous)}>
              {t('Back', 'Zurück')}
            </button>
          )}
          {next ? (
            <button
              className="button primary"
              disabled={!!busy || rejected || (!group && next === 'fields')}
              onClick={() => (next === 'review' ? review() : move(next))}
            >
              {next === 'review' ? t('Check request', 'Anfrage prüfen') : labels[next]}
              <Icon name="arrow" size={16} />
            </button>
          ) : issued && !problem ? (
            <>
              <button className="button light" disabled={!!busy} onClick={revision}>
                {t('New revision', 'Neue Version')}
              </button>
              <button
                className="button light"
                disabled={!!busy || isStored}
                onClick={() => persist('save')}
              >
                {isStored
                  ? t('Saved locally', 'Lokal gespeichert')
                  : t('Save locally', 'Lokal speichern')}
              </button>
              <button className="button light" disabled={!!busy} onClick={() => persist('start')}>
                {t('Start product', 'Produkt anlegen')}
              </button>
              <button className="button teal" disabled={!!busy} onClick={() => persist('download')}>
                <Icon name="download" />
                {t('Download request', 'Anfrage herunterladen')}
              </button>
            </>
          ) : (
            <button
              className="button primary"
              disabled={!!busy}
              onClick={() =>
                problem ? move(packageProblem(buyer, t) ? 'delivery' : 'guides') : review()
              }
            >
              {problem
                ? t('Edit request', 'Anfrage bearbeiten')
                : t('Check again', 'Erneut prüfen')}
            </button>
          )}
        </div>
      </div>
    </Modal>
  );
}

import { requestSize } from './buyerContract';
import { useEffect, useMemo, useRef, useState } from 'react';
import { confirmsFileSave, designPending } from './desktop';
import { download } from './downloads';
import { filename, size } from './fileData';
import { upload, validateBuyer } from './api';
import { buyerFeedback, sameRequest } from './buyerRequest';
import {
  measureRequest,
  copyTerms,
  designProblem,
  emptyRequest,
  firstRuleProblem,
  nextRevision,
} from './designer';
import { useText } from './locale';
import { examples } from './model';
import { savedBuyers } from './storage';
import type { Buyer, BuyerRequest, Catalogue, Code } from './types';

// Recovery files keep the exact checked bytes. The non-JSON prefix prevents
// an unverified draft from being accepted as an issued supplier request.
const recoveryHeader = 'Supplier Studio buyer draft v1\n';

export type DesignerProps = {
  catalogue: Catalogue;
  profiles: Buyer[];
  close: () => void;
  save: (buyer: BuyerRequest) => Promise<void>;
  start: (buyer: BuyerRequest) => void;
};

type Step = 'guides' | 'fields' | 'delivery' | 'review';
type Checked = Awaited<ReturnType<typeof validateBuyer>>;
type Task = 'import' | 'validate' | 'save' | 'download';
type Selection = { code: Code; field?: string };

export function useBuyerDesign({ catalogue, profiles, save, close, start }: DesignerProps) {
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
  const [recovery, allowRecovery] = useState(false);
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
  const measure = useMemo(() => measureRequest(buyer), [buyer]);
  const problem = designProblem(buyer, originals, t, measure);
  const counts = measure.rules;
  const isStored = profiles.some(
    (p) => p.name === buyer.name && p.version === buyer.version && sameRequest(p, buyer)
  );
  const issued = checked && sameRequest(checked.buyer, buyer);
  const sizeText = size(measure.bytes) + ' / ' + requestSize;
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
    allowRecovery(false);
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
          const draft = (await file.slice(0, recoveryHeader.length).text()) === recoveryHeader;
          if (signal.aborted) return;
          const json = draft ? new File([file.slice(recoveryHeader.length)], 'request.json') : file;
          const original = await upload(json, 'request', undefined, signal);
          if (signal.aborted) return;
          openCopy(original, 'file');
          if (draft) mark(true);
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
        // A failed write does not imply a failed read. A stale copy of
        // preferences cannot establish that this revision is free.
        let current: Buyer[];
        try {
          current = await savedBuyers();
        } catch {
          if (signal.aborted) return;
          allowRecovery(true);
          setError(
            t(
              'Cannot check saved revisions. Keep a recovery copy for yourself. Reopen it in the Designer using Import JSON when storage is available. Do not send it to a supplier.',
              'Gespeicherte Versionen können nicht geprüft werden. Eine Sicherungskopie behalten und bei verfügbarem Speicher über „JSON importieren“ im Designer öffnen. Nicht an Lieferanten senden.'
            )
          );
          return;
        }
        if (signal.aborted) return;
        allowRecovery(false);
        const conflict = designProblem(value, current, t);
        if (conflict) throw new Error(conflict);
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
          if (confirmsFileSave || isStored) mark(false);
          notify(
            confirmsFileSave
              ? t(
                  'Request saved. Keep this copy to inspect the delivery.',
                  'Anfrage gespeichert. Diese Kopie für die Wareneingangsprüfung aufbewahren.'
                )
              : t(
                  'Download requested. Check that the file is on disk before closing. Save locally to keep a copy in this browser.',
                  'Download angefordert. Vor dem Schließen prüfen, ob die Datei gespeichert wurde. „Lokal speichern“ behält eine Kopie in diesem Browser.'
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
  function recover() {
    if (!recovery || !checked || !issued || problem || rejected) return;
    void run('download', async () => {
      await download(
        filename(buyer.name + '-' + buyer.version) + '.request-draft',
        recoveryHeader + checked.data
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
  return {
    t,
    catalogue,
    leave,
    pending,
    confirm,
    busy,
    route,
    group,
    rejected,
    view,
    review,
    move,
    labels,
    stepHeading,
    buyer,
    change,
    source,
    guard,
    openCopy,
    options,
    load,
    base,
    originals,
    reject,
    setError,
    edit,
    select,
    selection,
    langs,
    setLangs,
    checked,
    issued,
    problem,
    invalid,
    badField,
    cancelRead,
    error,
    feedback,
    counts,
    sizeText,
    isStored,
    dirty,
    previous,
    next,
    revision,
    persist,
    recovery,
    recover,
  };
}

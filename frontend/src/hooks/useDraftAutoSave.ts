// SPDX-License-Identifier: MPL-2.0
/** Recoverable Classic form values, scoped to one template and one release. */

import { useCallback, useEffect, useRef, useState } from 'react';
import { useFormState, type UseFormReturn } from 'react-hook-form';
import localforage from 'localforage';
import type { SubmodelFormData } from '../types/aas-elements';
import { newInstanceId } from '../utils/instance-id';
import { modeMismatch, type DraftMode } from '../utils/draftMode';

const INTERVAL = 30_000;
const LIFETIME = 7 * 24 * 60 * 60 * 1000;

interface Source {
  templateName: string;
  templateVersion?: string | null;
  templateSha256?: string | null;
  exportMode?: DraftMode;
}

interface DraftData extends Source {
  data: SubmodelFormData;
  timestamp: number;
  revision?: string;
}

interface Options extends Source {
  enabled: boolean;
  onRecover: (data: SubmodelFormData) => void;
}

export interface DraftInfo {
  pending: boolean;
  compatible: boolean;
  modeMismatch?: boolean;
  timestamp?: number;
  message?: string;
  busy: boolean;
  dirty: boolean;
}

interface Session {
  scope: string;
  ready: boolean;
  pending: boolean;
  busy: boolean;
  saved: DraftData | null;
  edits: number;
  persisted: number;
}

export function getDraftKey(templateName: string, templateVersion?: string | null): string {
  return 'draft:' + templateName + (templateVersion ? '@' + templateVersion : '');
}

function valuesOnly(values: SubmodelFormData): SubmodelFormData {
  // File handles and base64 submissions never belong to an autosave or restore.
  return structuredClone({
    elements: values.elements,
    ...(values.metadata ? { metadata: values.metadata } : {}),
  });
}

function compatible(draft: DraftData | null, source: Source) {
  return !!draft && !modeMismatch(source.exportMode, draft) && !!draft.data?.elements && typeof draft.data.elements === 'object' &&
    !Array.isArray(draft.data.elements) && draft.templateName === source.templateName &&
    (draft.templateVersion ?? null) === (source.templateVersion ?? null) &&
    !!source.templateSha256 && draft.templateSha256 === source.templateSha256;
}

function identity(record: DraftData | null) {
  // Legacy saves predate revision identifiers.
  return record?.revision ?? JSON.stringify(record);
}

async function exclusive<T>(key: string, run: () => Promise<T>): Promise<T> {
  // Web Locks serialize read/check/write across same-origin tabs where available.
  // Else compare the observed revision immediately before every change.
  return navigator.locks ? navigator.locks.request('classic:' + key, run) : run();
}

export function useDraftAutoSave(form: UseFormReturn<SubmodelFormData>, options: Options) {
  const { templateName, templateVersion, templateSha256, exportMode, enabled, onRecover } = options;
  const key = getDraftKey(templateName, templateVersion);
  const scope = JSON.stringify([key, templateSha256, exportMode, enabled]);
  const active = useRef<Session | null>(null);
  const [view, setView] = useState<(DraftInfo & { scope: string }) | null>(null);
  // Subscribe during render. Reading an unsubscribed formState from a later
  // timer misses the first edit and can leave the recovery store empty.
  const { isDirty } = useFormState({ control: form.control });

  const show = useCallback((session: Session, message?: string) => {
    if (active.current !== session) return;
    setView({
      scope: session.scope,
      pending: session.pending,
      timestamp: session.saved?.timestamp,
      compatible: compatible(session.saved, { templateName, templateVersion, templateSha256, exportMode }),
      modeMismatch: modeMismatch(exportMode, session.saved),
      busy: session.busy,
      dirty: session.edits !== session.persisted,
      message,
    });
  }, [templateName, templateVersion, templateSha256, exportMode]);

  const perform = useCallback(async (action: 'open' | 'save' | 'recover' | 'discard') => {
    const session = active.current;
    if (!session || session.scope !== scope || session.busy) return false;
    if (action !== 'open' && !session.ready) return false;
    if (action === 'save' && (session.pending || session.edits === session.persisted)) return false;
    const startingEdit = session.edits;
    session.busy = true;
    let message: string | undefined;
    if (action !== 'open') show(session);
    try {
      return await exclusive(key, async () => {
        let saved = await localforage.getItem<DraftData>(key);
        if (active.current !== session) return false;
        if (action === 'open') {
          if (saved && Date.now() - saved.timestamp > LIFETIME) {
            await localforage.removeItem(key);
            saved = null;
          }
          session.ready = true;
          session.saved = saved;
          session.pending = !!saved;
          return true;
        }
        if (identity(session.saved) !== identity(saved)) {
          session.saved = saved;
          session.pending = true;
          message = 'Another tab changed the saved copy. Review it before continuing.';
          return false;
        }
        if (action === 'discard') {
          if (saved) await localforage.removeItem(key);
          session.saved = null;
          session.pending = false;
          return true;
        }
        if (action === 'recover') {
          if (!saved || !compatible(saved, { templateName, templateVersion, templateSha256, exportMode })) {
            message = 'Choose the exact source template before restoring this copy.';
            return false;
          }
          if (session.edits !== startingEdit) {
            message = 'The form changed. Review your edits before restoring.';
            return false;
          }
          onRecover(valuesOnly(saved.data));
          session.persisted = session.edits;
          session.pending = false;
          // Keep the recovery copy until its next successful save or explicit deletion.
          return true;
        }
        const edited = session.edits;
        const next: DraftData = {
          templateName, templateVersion, templateSha256, exportMode, timestamp: Date.now(),
          revision: newInstanceId(), data: valuesOnly(form.getValues()),
        };
        await localforage.setItem(key, next);
        session.saved = next;
        session.persisted = edited;
        return true;
      });
    } catch {
      message = 'Browser storage is unavailable or full. Keep this page open and export your work.';
      return false;
    } finally {
      session.busy = false;
      show(session, message);
    }
  }, [scope, key, form, templateName, templateVersion, templateSha256, exportMode, onRecover, show]);

  useEffect(() => {
    if (!enabled) return;
    const session: Session = {
      scope, ready: false, pending: false, busy: false, saved: null, edits: 0, persisted: 0,
    };
    active.current = session;
    void perform('open');
    const subscription = form.watch((_, change) => {
      // Reset and schema activation are not user edits. A change back to the
      // original value still needs to update a previously persisted revision.
      if (!change.name) return;
      session.edits++;
      if (session.edits === session.persisted + 1 && session.ready) {
        setView(old => old && old.scope === scope ? { ...old, dirty: true } : old);
      }
    });
    const timer = window.setInterval(() => { void perform('save'); }, INTERVAL);
    return () => {
      active.current = null;
      subscription.unsubscribe();
      window.clearInterval(timer);
    };
  }, [enabled, scope, form, perform]);

  useEffect(() => {
    if (!enabled || !isDirty) return;
    const warn = (event: BeforeUnloadEvent) => {
      const session = active.current;
      if (session && session.edits !== session.persisted) {
        event.preventDefault();
        event.returnValue = '';
      }
    };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [enabled, isDirty]);

  function downloadDraft() {
    const saved = active.current?.saved;
    if (!saved?.data?.elements || active.current?.scope !== scope) return;
    const data = JSON.stringify({ ...saved, data: valuesOnly(saved.data) }, null, 2);
    const url = URL.createObjectURL(new Blob([data], { type: 'application/json' }));
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = 'classic-draft.json';
    anchor.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return {
    draftInfo: enabled && view?.scope === scope ? view : null,
    saveDraft: () => perform(active.current?.ready ? 'save' : 'open'),
    recoverDraft: () => perform('recover'),
    dismissDraft: () => perform('discard'),
    downloadDraft,
  };
}

export default useDraftAutoSave;

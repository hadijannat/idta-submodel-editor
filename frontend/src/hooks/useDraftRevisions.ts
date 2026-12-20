// SPDX-License-Identifier: MPL-2.0
import { useCallback, useEffect, useRef, useState } from 'react';
import localforage from 'localforage';
import type { UseFormReturn } from 'react-hook-form';
import type { SubmodelFormData } from '../types/aas-elements';
import type { SubmodelUISchema } from '../types/ui-schema';
import type { FormDataMigrationResult } from '../services/templateOpsApi';
import { getTemplateSchema } from '../services/api';
import { newInstanceId } from '../utils/instance-id';
import { getDraftKey } from './useDraftAutoSave';

interface Revision {
  key: string;
  version: string;
  sha256: string;
  timestamp: number;
  data: SubmodelFormData;
}

export type ApplyMigration = (
  result: FormDataMigrationResult, snapshot: string, signal: AbortSignal
) => Promise<void>;

export function useDraftRevisions(
  form: UseFormReturn<SubmodelFormData>,
  schema: SubmodelUISchema | null,
  activate: (schema: SubmodelUISchema, data: SubmodelFormData) => void,
) {
  const [revisions, setRevisions] = useState<Revision[]>([]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const generation = useRef(0);
  const source = schema?.template;
  const prefix = source && schema.templateSha256
    ? `migration:${source.status}:${encodeURIComponent(source.name)}:`
    : '';

  useEffect(() => {
    const id = ++generation.current;
    setRevisions([]);
    setError('');
    if (!prefix) return;
    async function read() {
      const keys = (await localforage.keys()).filter((key) => key.startsWith(prefix));
      const saved = await Promise.all(keys.map((key) => localforage.getItem<Revision>(key)));
      if (id === generation.current) {
        setRevisions(saved.filter((r): r is Revision => !!r).sort((a, b) => b.timestamp - a.timestamp));
      }
    }
    void read().catch(() => {
      if (id === generation.current) setError('Saved migration revisions could not be loaded.');
    });
    return () => { generation.current = id + 1; };
  }, [prefix, schema]);

  const open = useCallback(async (
    version: string, sha256: string, data: SubmodelFormData, snapshot: string, signal?: AbortSignal
  ) => {
    const id = generation.current;
    function guard() {
      if (signal?.aborted || id !== generation.current || JSON.stringify(form.getValues()) !== snapshot) {
        throw new Error('The active draft changed. Preview the migration again.');
      }
    }
    guard();
    if (!prefix || !schema?.templateSha256 || !source?.version ||
        (source.status !== 'published' && source.status !== 'deprecated')) {
      throw new Error('Select an indexed release before changing drafts.');
    }
    const target = await getTemplateSchema(source.name, source.status, version);
    guard();
    if (target.template?.name !== source.name || target.template.status !== source.status ||
        target.template.version !== version || target.templateSha256 !== sha256) {
      throw new Error('The target release changed. Preview the migration again.');
    }

    // Keep an independent revision. A regular, mutable auto-save is never our rollback copy.
    const save = async (revision: Omit<Revision, 'key' | 'timestamp'>) => {
      const key = prefix + newInstanceId();
      await localforage.setItem(key, { ...revision, key, timestamp: Date.now() });
      guard();
    };
    const previous = await localforage.getItem<{ data: SubmodelFormData; templateSha256?: string }>(
      getDraftKey(source.name, version)
    );
    guard();
    if (previous?.data && version !== source.version) {
      if (previous.templateSha256 !== sha256) {
        throw new Error('An existing draft for this release has a different or unknown source. Review it before switching.');
      }
      await save({ version, sha256, data: previous.data });
    }
    if (signal) await save({ version, sha256, data });
    await save({ version: source.version, sha256: schema.templateSha256, data: JSON.parse(snapshot) });
    guard();
    activate(target, data);
  }, [activate, form, prefix, schema, source]);

  const apply: ApplyMigration = useCallback(async (result, snapshot, signal) => {
    if (result.can_apply !== true || result.target_verified !== true ||
        result.migration_coverage !== 1 || result.warnings.length ||
        !result.migrated_form_data?.elements || !result.target_version ||
        !result.source_sha256 || !result.target_sha256 ||
        result.source_sha256 !== schema?.templateSha256 || result.target_version === source?.version) {
      throw new Error('This preview does not match the active release. Compute a new preview.');
    }
    await open(result.target_version, result.target_sha256,
      result.migrated_form_data as unknown as SubmodelFormData, snapshot, signal);
  }, [open, schema, source]);

  async function restore(revision: Revision) {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await open(revision.version, revision.sha256, revision.data, JSON.stringify(form.getValues()));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not restore the saved draft.');
    } finally {
      setBusy(false);
    }
  }

  async function remove(key: string) {
    try {
      await localforage.removeItem(key);
      setRevisions((current) => current.filter((entry) => entry.key !== key));
    } catch {
      setError('Could not remove the saved revision.');
    }
  }

  return { apply, revisions, restore, remove, error, busy };
}

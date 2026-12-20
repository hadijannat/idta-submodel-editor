// SPDX-License-Identifier: MPL-2.0
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, renderHook, cleanup } from '@testing-library/react';
import type { UseFormReturn } from 'react-hook-form';
import type { SubmodelFormData } from '../../types/aas-elements';
import type { SubmodelUISchema } from '../../types/ui-schema';
import localforage from 'localforage';
import { getTemplateSchema } from '../../services/api';
import { useDraftRevisions } from '../useDraftRevisions';

vi.mock('localforage', () => ({ default: { keys: vi.fn(), getItem: vi.fn(), setItem: vi.fn(), removeItem: vi.fn() } }));
vi.mock('../../services/api', () => ({ getTemplateSchema: vi.fn() }));
vi.mock('../useDraftAutoSave', () => ({ getDraftKey: (n: string, v: string) => `draft:${n}:${v}` }));

const lf = vi.mocked(localforage);
const getSchema = vi.mocked(getTemplateSchema);
const schema = { template: { name: 'T', status: 'published', version: '1.0' }, templateSha256: 'src' } as SubmodelUISchema;
const target = { template: { name: 'T', status: 'published', version: '2.0' }, templateSha256: 'tgt' } as SubmodelUISchema;
const preview = {
  can_apply: true, target_verified: true, migration_coverage: 1, warnings: [], target_version: '2.0',
  migrated_form_data: { elements: { Title: { value: 'after' } } }, source_sha256: 'src', target_sha256: 'tgt',
  value_migrations: [],
};
let values: SubmodelFormData;

function setup() {
  const activate = vi.fn();
  const form = { getValues: () => values } as unknown as UseFormReturn<SubmodelFormData>;
  const { result } = renderHook(() => useDraftRevisions(form, schema, activate));
  return { apply: result.current.apply, activate, snapshot: JSON.stringify(values), ctrl: new AbortController() };
}

afterEach(cleanup);

beforeEach(() => {
  vi.resetAllMocks();
  values = { elements: { Title: { value: 'before' } } };
  lf.keys.mockResolvedValue([]);
  lf.getItem.mockResolvedValue(null);
  lf.setItem.mockResolvedValue(undefined);
  getSchema.mockResolvedValue(target);
});

describe('useDraftRevisions.apply', () => {
  it('saves the snapshot as a rollback revision, then activates', async () => {
    const { apply, activate, snapshot, ctrl } = setup();
    await act(() => apply(preview, snapshot, ctrl.signal));
    expect(lf.setItem).toHaveBeenCalledWith(expect.stringMatching(/^migration:published:T:/),
      expect.objectContaining({ version: '1.0', sha256: 'src', data: values }));
    expect(activate).toHaveBeenCalledWith(target, preview.migrated_form_data);
  });

  it('rejects mismatched source or target hashes without activating', async () => {
    const { apply, activate, snapshot, ctrl } = setup();
    await expect(apply({ ...preview, source_sha256: 'x' }, snapshot, ctrl.signal)).rejects.toThrow('does not match');
    getSchema.mockResolvedValue({ ...target, templateSha256: 'x' });
    await expect(apply(preview, snapshot, ctrl.signal)).rejects.toThrow('target release changed');
    expect(lf.setItem).not.toHaveBeenCalled();
    expect(activate).not.toHaveBeenCalled();
  });

  it('never changes the active release when the revision write fails', async () => {
    lf.setItem.mockRejectedValueOnce(new Error('quota exceeded'));
    const { apply, activate, snapshot, ctrl } = setup();
    await expect(apply(preview, snapshot, ctrl.signal)).rejects.toThrow('quota exceeded');
    expect(activate).not.toHaveBeenCalled();
  });

  it.each(['change', 'cancel'])('aborts on %s while fetching the target', async (action) => {
    const { apply, activate, snapshot, ctrl } = setup();
    getSchema.mockImplementationOnce(async () => {
      if (action === 'change') values = { elements: { Title: { value: 'later' } } };
      else ctrl.abort();
      return target;
    });
    await expect(apply(preview, snapshot, ctrl.signal)).rejects.toThrow('active draft changed');
    expect(lf.setItem).not.toHaveBeenCalled();
    expect(activate).not.toHaveBeenCalled();
  });

  it('refuses to associate a different target autosave with a new package', async () => {
    const { apply, activate, snapshot, ctrl } = setup();
    lf.getItem.mockResolvedValueOnce({ data: values, templateSha256: 'different' });
    await expect(apply(preview, snapshot, ctrl.signal)).rejects.toThrow('existing draft');
    expect(activate).not.toHaveBeenCalled();
  });
});

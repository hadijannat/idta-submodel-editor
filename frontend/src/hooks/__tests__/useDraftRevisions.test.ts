// SPDX-License-Identifier: MPL-2.0
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, renderHook, cleanup } from '@testing-library/react';
import type { UseFormReturn } from 'react-hook-form';
import type { SubmodelFormData } from '../../types/aas-elements';
import type { SubmodelUISchema } from '../../types/ui-schema';
import localforage from 'localforage';
import { getTemplateSchema } from '../../services/api';
import type { PackageFiles } from '../usePackageFiles';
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

function setup(files?: PackageFiles) {
  const activate = vi.fn();
  const form = { getValues: () => values } as unknown as UseFormReturn<SubmodelFormData>;
  const { result } = renderHook(() => useDraftRevisions(form, schema, activate, files));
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

  it('binds both revisions to checked hashes and keeps the file bytes out of storage', async () => {
    const part = { path: '/aasx/proof.txt', contentType: 'text/plain', sha256: 'a'.repeat(64) };
    const bind = vi.fn();
    const verifyTransfer = vi.fn(async () => bind);
    const { apply, snapshot, ctrl, activate } = setup({ verifyTransfer } as unknown as PackageFiles);
    const response = { ...preview, verified_attachments: [{ ...part, dataBase64: 'dGVzdA==' }] };
    await act(() => apply(response, snapshot, ctrl.signal));
    expect(verifyTransfer).toHaveBeenCalledWith([part]);
    expect(lf.setItem).toHaveBeenCalledTimes(2);
    for (const [, revision] of lf.setItem.mock.calls) {
      expect(revision).toMatchObject({
        review: { from: '1.0', to: '2.0', source: 'src', target: 'tgt', paths: 0, parts: [part] },
      });
      expect(JSON.stringify(revision)).not.toContain('dataBase64');
    }
    expect(bind).toHaveBeenLastCalledWith(target);
    expect(activate).toHaveBeenCalledOnce();
  });

  it('refuses verified parts without live file handles and refuses file content in form data', async () => {
    const { apply, snapshot, ctrl, activate } = setup();
    const part = { path: '/aasx/proof.txt', contentType: 'text/plain', sha256: 'a'.repeat(64) };
    await expect(apply({ ...preview, verified_attachments: [part] }, snapshot, ctrl.signal))
      .rejects.toThrow('verified attachments');
    await expect(apply({ ...preview, migrated_form_data: { elements: {}, attachments: [part] } },
      snapshot, ctrl.signal)).rejects.toThrow('file contents');
    expect(lf.setItem).not.toHaveBeenCalled();
    expect(activate).not.toHaveBeenCalled();
  });

  it('removes only attempted copies when the selection changes during the last write', async () => {
    let changed = false;
    const verifyTransfer = async () => () => {
      if (changed) throw new Error('Attachments changed');
    };
    const { apply, snapshot, ctrl, activate } = setup({ verifyTransfer } as unknown as PackageFiles);
    lf.setItem.mockImplementation(async (_key, value) => {
      if (lf.setItem.mock.calls.length === 2) changed = true;
      return value;
    });
    await expect(apply(preview, snapshot, ctrl.signal)).rejects.toThrow('Attachments changed');
    expect(lf.setItem).toHaveBeenCalledTimes(2);
    expect(lf.removeItem.mock.calls).toEqual(lf.setItem.mock.calls.map(([key]) => [key]));
    expect(activate).not.toHaveBeenCalled();
  });

  it('retains the original draft and reports cleanup failure if storage refuses both writes and removals', async () => {
    const { apply, snapshot, ctrl, activate } = setup();
    lf.setItem.mockResolvedValueOnce(undefined).mockRejectedValueOnce(new Error('quota'));
    lf.removeItem.mockRejectedValueOnce(new Error('busy'));
    await expect(apply(preview, snapshot, ctrl.signal)).rejects.toThrow('could not be removed');
    expect(activate).not.toHaveBeenCalled();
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

describe('Migration draft export mode', () => {
  function editor(instance: boolean) {
    const activate = vi.fn();
    const form = { getValues: () => values } as unknown as UseFormReturn<SubmodelFormData>;
    const active = { ...schema, kind: 'Template', instanceIdentity: instance };
    const { result } = renderHook(() => useDraftRevisions(form, active, activate));
    return { result, activate };
  }

  it.each([true, false])('checks saved revision mode even for a matching file (%s)', async instance => {
    const { result, activate } = editor(instance);
    getSchema.mockResolvedValue({ ...target, kind: 'Template', instanceIdentity: instance });
    const rollback = {
      key: 'other', version: '2.0', sha256: 'tgt', timestamp: Date.now(),
      exportMode: instance ? 'template' as const : 'instance' as const, data: values,
    };
    await act(async () => { await result.current.restore(rollback); });
    expect(activate).not.toHaveBeenCalled();
    expect(lf.setItem).not.toHaveBeenCalled();
    expect(result.current.error).toMatch(/export mode/);
  });

  it('cancels a preview when the target switches export mode during review', async () => {
    const { result, activate } = editor(true);
    getSchema.mockResolvedValue({ ...target, kind: 'Template', instanceIdentity: false });
    await expect(result.current.apply(preview, JSON.stringify(values), new AbortController().signal))
      .rejects.toThrow(/export mode/);
    expect(lf.setItem).not.toHaveBeenCalled();
    expect(activate).not.toHaveBeenCalled();
  });

  it('keeps an existing destination draft in its own mode without copying it to history', async () => {
    const { result, activate } = editor(false);
    getSchema.mockResolvedValue({ ...target, kind: 'Template', instanceIdentity: false });
    lf.getItem.mockResolvedValue({ templateSha256: 'tgt', exportMode: 'instance', data: values });
    await expect(result.current.apply(preview, JSON.stringify(values), new AbortController().signal))
      .rejects.toThrow(/export mode/);
    expect(lf.setItem).not.toHaveBeenCalled();
    expect(lf.removeItem).not.toHaveBeenCalled();
    expect(activate).not.toHaveBeenCalled();
  });

  it.each([true, false])('records the mode on each verified migration copy (%s)', async instance => {
    const { result, activate } = editor(instance);
    getSchema.mockResolvedValue({ ...target, kind: 'Template', instanceIdentity: instance });
    lf.getItem.mockResolvedValue({ templateSha256: 'tgt', data: values });
    await act(() => result.current.apply(preview, JSON.stringify(values), new AbortController().signal));
    expect(activate).toHaveBeenCalledOnce();
    expect(lf.setItem).toHaveBeenCalledTimes(3);
    for (const [, copy] of lf.setItem.mock.calls) {
      expect(copy).toMatchObject({ exportMode: instance ? 'instance' : 'template' });
    }
  });
});

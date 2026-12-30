// SPDX-License-Identifier: MPL-2.0
import { act, renderHook } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import type { SubmodelUISchema } from '../../types/ui-schema';
import { useSubmodelForm } from '../useSubmodelForm';

const template: SubmodelUISchema = {
  submodelId: 'urn:guide:submodel', idShort: 'Drive', kind: 'Template',
  instanceIdentity: true, semanticId: null, description: null, administration: null,
  elements: [], supplementaryFiles: [],
  aas: {
    id: 'urn:guide:aas',
    assetInformation: { globalAssetId: 'urn:guide:asset' },
  },
};

describe('assigning identities in Classic', () => {
  it('proposes three independent identifiers and keeps edits until the user resets the form', () => {
    const { result, rerender } = renderHook(() => useSubmodelForm({ initialSchema: template }));
    const ids = () => {
      const current = result.current.form.getValues().metadata!;
      return [current.aasId, current.globalAssetId, current.submodelId];
    };
    const first = ids();
    expect(new Set(first).size).toBe(3);
    for (const id of first) expect(id).toMatch(/^urn:uuid:/);
    expect(result.current.form.getValues().metadata?.assetKind).toBe('Instance');
    act(() => {
      result.current.form.setValue('metadata.aasId', 'urn:customer:aas');
      result.current.form.setValue('metadata.assetKind', 'Type');
    });
    rerender();
    expect(ids()).toEqual(['urn:customer:aas', ...first.slice(1)]);
    expect(result.current.form.getValues().metadata?.assetKind).toBe('Type');
    act(() => result.current.resetForm());
    for (const id of ids()) expect(first).not.toContain(id);
    expect(ids()[0]).not.toBe('urn:customer:aas');
  });

  it('preserves the supplier identity and proposes missing fields on an older draft', () => {
    const { result } = renderHook(() => useSubmodelForm({ initialSchema: template }));
    const original = { submodelId: 'urn:edited:sm' };
    act(() => result.current.activateRevision({ ...template }, { elements: {}, metadata: original }));
    const structured = result.current.form.getValues().metadata!;
    expect(structured.submodelId).toBe(original.submodelId);
    expect(structured.aasId).toMatch(/^urn:uuid:/);
    expect(structured.globalAssetId).toMatch(/^urn:uuid:/);
    act(() => result.current.activateRevision({ ...template }, { elements: {}, metadata: structured }));
    expect(result.current.form.getValues().metadata).toEqual(structured);
    expect(original).toEqual({ submodelId: 'urn:edited:sm' });
  });

  it('keeps the existing submodel ID when the server exports templates', () => {
    const source = { ...template, instanceIdentity: false };
    const { result } = renderHook(() => useSubmodelForm({ initialSchema: source }));
    expect(result.current.form.getValues().metadata?.submodelId).toBe(source.submodelId);
    expect(result.current.templateExport).toBe(true);
  });

  it('does not make the template its own parent when none is supplied', () => {
    const source = { ...template, instanceIdentity: false };
    const { result } = renderHook(() => useSubmodelForm({ initialSchema: source }));
    expect(result.current.form.getValues().metadata?.administration).toMatchObject({ templateId: '' });
  });

  it('restores the original ID and explicit parent on reset in template mode', () => {
    const source = {
      ...template,
      instanceIdentity: false,
      administration: { version: '2', revision: '1', creator: null, templateId: 'urn:guide:parent' },
    };
    const { result } = renderHook(() => useSubmodelForm({ initialSchema: source }));
    act(() => result.current.form.setValue('metadata.submodelId', 'urn:customer:copy'));
    expect(result.current.form.getValues().metadata?.submodelId).toBe('urn:customer:copy');
    act(() => result.current.resetForm());
    const saved = result.current.form.getValues().metadata!;
    expect(saved.submodelId).toBe(source.submodelId);
    expect(saved.administration).toEqual({ version: '2', revision: '1', templateId: 'urn:guide:parent' });
    expect(saved).not.toHaveProperty('aasId');
  });

  it('keeps the explicit template ID from a saved draft', () => {
    const source = { ...template, instanceIdentity: false };
    const { result } = renderHook(() => useSubmodelForm({ initialSchema: source }));
    const saved = { submodelId: 'urn:customer:approved-copy' };
    act(() => result.current.activateRevision(source, { elements: {}, metadata: saved }));
    expect(result.current.form.getValues().metadata).toEqual(saved);
  });

  it('keeps the previous instance defaults when an older server omits the flag', () => {
    const source = { ...template, instanceIdentity: undefined };
    const { result } = renderHook(() => useSubmodelForm({ initialSchema: source }));
    const saved = result.current.form.getValues().metadata!;
    expect(saved.submodelId).toMatch(/^urn:uuid:/);
    expect(saved.administration).toMatchObject({ templateId: source.submodelId });
    expect(saved).not.toHaveProperty('aasId');
  });

  it('keeps shell metadata out of requests to servers without explicit identity support', () => {
    const { result } = renderHook(() => useSubmodelForm({
      initialSchema: { ...template, instanceIdentity: false },
    }));
    expect(result.current.form.getValues().metadata).not.toHaveProperty('aasId');
  });
});

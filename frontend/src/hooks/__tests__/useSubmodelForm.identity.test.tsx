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

  it('keeps shell metadata out of requests to servers without explicit identity support', () => {
    const { result } = renderHook(() => useSubmodelForm({
      initialSchema: { ...template, instanceIdentity: false },
    }));
    expect(result.current.form.getValues().metadata).not.toHaveProperty('aasId');
  });
});

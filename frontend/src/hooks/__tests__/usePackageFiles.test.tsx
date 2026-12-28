// SPDX-License-Identifier: MPL-2.0
import { act, cleanup, fireEvent, render, renderHook, screen } from '@testing-library/react';
import { FormProvider } from 'react-hook-form';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import FileField from '../../components/AASRenderer/FileField';
import { PackageFilesPanel } from '../../components/PackageFiles';
import * as api from '../../services/api';
import type { SubmodelUISchema, UIElementSchema } from '../../types/ui-schema';
import { PackageFilesContext, selectPart } from '../usePackageFiles';
import { useSubmodelForm } from '../useSubmodelForm';

const document: UIElementSchema = {
  idShort: 'Document', modelType: 'File', cardinality: '[0..1]',
  description: null, semanticId: null, semanticLabel: null, category: null,
  qualifiers: [], contentType: 'text/plain', value: '/aasx/files/Original.txt',
};
const template: SubmodelUISchema = {
  idShort: 'Files', submodelId: 'urn:test:files', kind: 'Template',
  semanticId: null, description: null, administration: null,
  elements: [document], supplementaryFiles: ['/aasx/files/Original.txt'],
  fileIssues: [{ path: '/aasx/files/Needed.txt', expectedTypes: ['text/plain'], storedType: null }],
};

function makeFile(content = 'confidential', name = 'supplier.txt') {
  const bytes = new TextEncoder().encode(content);
  const file = new File([bytes], name, { type: 'text/plain' });
  file.arrayBuffer = vi.fn(async () => bytes.buffer);
  return file;
}

function useDocument() {
  return useSubmodelForm({ templateName: 'Files', initialSchema: template });
}

let editor: ReturnType<typeof useDocument>;
function Editor() {
  editor = useDocument();
  return <FormProvider {...editor.form}>
    <PackageFilesContext.Provider value={editor.packageFiles}>
      <FileField schema={document} path="elements.Document" label="Manual" required={false} />
    </PackageFilesContext.Provider>
    <PackageFilesPanel schema={template} store={editor.packageFiles} />
  </FormProvider>;
}

function supply(file: File, label = 'Attach a file for Manual') {
  fireEvent.change(screen.getByLabelText(label), { target: { files: [file] } });
}

beforeEach(() => {
  vi.spyOn(api, 'exportAsAasx').mockResolvedValue();
  vi.spyOn(api, 'exportAsJson').mockResolvedValue();
  vi.spyOn(api, 'exportAsPdf').mockResolvedValue();
  vi.spyOn(api, 'checkConformanceForTemplate').mockResolvedValue({
    format: 'aasx-xml', passed: true, errors: [], warnings: [], duration_ms: 10, engine_version: 'test',
  });
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe('Classic package files', () => {
  it('keeps content and local names out of drafts, JSON and PDF, encoding only on demand', async () => {
    render(<Editor />);
    const value = 'ü'.repeat(25001) + '✔';
    const file = makeFile(value);
    supply(file);
    expect(screen.getByText('supplier.txt')).toBeInTheDocument();
    const data = editor.form.getValues();
    expect(data.elements.Document.value).toMatch(/^\/aasx\/files\/attachment-.+\.txt$/);
    expect(JSON.stringify(data)).not.toContain('supplier.txt');
    expect(data).not.toHaveProperty('attachments');
    await act(async () => {
      await editor.exportJson();
      await editor.exportPdf();
    });
    expect(file.arrayBuffer).not.toHaveBeenCalled();
    for (const fn of [api.exportAsJson, api.exportAsPdf]) {
      expect(vi.mocked(fn).mock.calls[0][1]).not.toHaveProperty('attachments');
    }
    await act(async () => {
      await editor.verifyExport('aasx-xml');
      await editor.exportAasx();
    });
    const expected = [{
      path: data.elements.Document.value, contentType: 'text/plain',
      sha256: 'fa13706a3c18f47ba9fb757798716f1a4180dbcea202f7da286d04167cc5720d',
      dataBase64: btoa(String.fromCharCode(...new TextEncoder().encode(value))),
    }];
    for (const fn of [api.exportAsAasx, api.checkConformanceForTemplate]) {
      expect(vi.mocked(fn).mock.calls[0][1]).toHaveProperty('attachments', expected);
    }
    expect(editor.conformanceResult?.passed).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Remove attachment for Manual' }));
    expect(editor.packageFiles.files).toHaveLength(0);
    expect(editor.conformanceResult).toBeNull();
    expect(editor.form.getValues()).not.toHaveProperty('attachments');
    expect(editor.form.getValues().elements.Document.value).toBe(data.elements.Document.value);
  });

  it('handles a missing source attachment and discards handles on reset and revision switch', async () => {
    render(<Editor />);
    supply(makeFile(), 'Supply Needed.txt');
    expect(editor.packageFiles.files[0].path).toBe('/aasx/files/Needed.txt');
    act(() => editor.resetForm());
    expect(editor.packageFiles.files).toHaveLength(0);
    supply(makeFile(), 'Supply Needed.txt');
    await act(async () => editor.activateRevision({ ...template, idShort: 'Other' }, { elements: {} }));
    expect(editor.packageFiles.files).toHaveLength(0);
  });

  it('retains a verified selection for one explicit revision switch only', async () => {
    render(<Editor />);
    supply(makeFile());
    const data = editor.form.getValues();
    const target = { ...template, idShort: 'NewRelease' };
    const store = editor.packageFiles;
    const expected = await store.selectedParts();
    const transfer = await store.verifyTransfer(expected);
    transfer(target);
    await act(async () => editor.activateRevision(target, data));
    expect(editor.packageFiles.files).toHaveLength(1);
    expect(await editor.packageFiles.selectedParts()).toEqual(expected);
    await act(async () => editor.activateRevision(template, data));
    expect(editor.packageFiles.files).toHaveLength(0);
  });

  it('refuses changed file digests, paths, types, counts and late replacement', async () => {
    render(<Editor />);
    supply(makeFile());
    const store = editor.packageFiles;
    const [part] = await store.selectedParts();
    const check = await store.verifyTransfer([part]);
    for (const expected of [[], [part, part], [{ ...part, sha256: '0'.repeat(64) }],
      [{ ...part, path: '/aasx/somewhere-else.txt' }], [{ ...part, contentType: 'text/csv' }]]) {
      await expect(store.verifyTransfer(expected)).rejects.toThrow('Attachments changed');
    }
    act(() => store.clear());
    supply(makeFile('other'));
    expect(() => check(template)).toThrow('Attachments changed');
    await expect(store.verifyTransfer([part])).rejects.toThrow('Attachments changed');
  });

  it('drops a selection after removal of its occurrence', () => {
    render(<Editor />);
    supply(makeFile());
    expect(editor.packageFiles.files).toHaveLength(1);
    act(() => editor.form.setValue('elements', {}));
    expect(editor.packageFiles.files).toHaveLength(0);
  });

  it('does not send a file whose selection changed during a read', async () => {
    const { result } = renderHook(useDocument);
    const file = makeFile();
    let finish!: (value: ArrayBuffer) => void;
    file.arrayBuffer = () => new Promise(resolve => { finish = resolve; });
    act(() => {
      result.current.packageFiles.stage(file, { source: true, path: '/aasx/files/Needed.txt' });
    });
    const attempt = result.current.exportAasx();
    act(() => result.current.packageFiles.clear());
    finish(new ArrayBuffer(file.size));
    await expect(attempt).rejects.toThrow('Attachments changed');
    expect(api.exportAsAasx).not.toHaveBeenCalled();
  });

  it('accepts a source only at the declared path with matching type and rejects excessive sizes', () => {
    const target = { path: '/aasx/files/Drawing.pdf', contentType: 'application/pdf', source: true };
    expect(() => selectPart(makeFile(), target, [])).toThrow('matching');
    expect(() => selectPart(makeFile(''), {}, [])).toThrow('non-empty');
    expect(() => selectPart(makeFile('a', 'unknown.exe'), {}, [])).toThrow('Choose');
    expect(() => selectPart(makeFile('a', 'unknown.constructor'), {}, [])).toThrow('Choose');
    expect(() => selectPart(makeFile('a', 'x.pdf'), target, [target.path.toLowerCase()])).toThrow('matching');
    const { result } = renderHook(useDocument);
    const large = makeFile();
    Object.defineProperty(large, 'size', { value: 8 * 1024 * 1024 });
    act(() => {
      result.current.packageFiles.stage(large, {});
      result.current.packageFiles.stage(large, {});
    });
    expect(() => result.current.packageFiles.stage(large, {})).toThrow('20 MiB');
    expect(result.current.packageFiles.files).toHaveLength(2);
  });
});

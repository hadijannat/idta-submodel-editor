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

function useDocument(source = template) {
  return useSubmodelForm({ templateName: 'Files', initialSchema: source });
}

let editor: ReturnType<typeof useDocument>;
function Editor({ source = template }: { source?: SubmodelUISchema } = {}) {
  editor = useDocument(source);
  return <FormProvider {...editor.form}>
    <PackageFilesContext.Provider value={editor.packageFiles}>
      <FileField schema={document} path="elements.Document" label="Manual" required={false} />
    </PackageFilesContext.Provider>
    <PackageFilesPanel schema={source} store={editor.packageFiles}
      thumbnailDecision={editor.form.watch('metadata.acceptThumbnailTypeFor')}
      onThumbnailChange={digest => editor.form.setValue('metadata.acceptThumbnailTypeFor', digest)}
    />
  </FormProvider>;
}

function supply(file: File, label = 'Attach a file for Manual') {
  fireEvent.change(screen.getByLabelText(label), { target: { files: [file] } });
}

function acceptReview() {
  fireEvent.click(screen.getByRole('button', { name: 'Use new reference' }));
}

beforeEach(() => {
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
    this.querySelector('button')!.focus();
  };
  HTMLDialogElement.prototype.close = function () { this.open = false; };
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
  Reflect.deleteProperty(HTMLDialogElement.prototype, 'showModal');
  Reflect.deleteProperty(HTMLDialogElement.prototype, 'close');
});

describe('Classic package files', () => {
  it.each(['pass', 'failure'])('ignores a late %s after an edit and stops the pending action', async (outcome) => {
    let finish!: () => void;
    const pending = new Promise<Awaited<ReturnType<typeof api.validateFormData>>>((resolve, reject) => {
      finish = () => outcome === 'pass'
        ? resolve({ valid: true, errors: [], warnings: [] })
        : reject(new Error('Outdated response'));
    });
    vi.spyOn(api, 'validateFormData').mockReturnValueOnce(pending);
    const { result } = renderHook(() => useDocument());
    let answer!: Promise<boolean>;
    act(() => { answer = result.current.validate(); });
    expect(result.current.validating).toBe(true);
    act(() => result.current.form.setValue('elements.Document.value', 'https://supplier.example/new'));
    await act(async () => { finish(); expect(await answer).toBe(false); });
    expect(result.current.validationResult).toBeNull();
    expect(result.current.error).toBeNull();
    expect(result.current.validating).toBe(false);
  });

  it('keeps the form usable after a source refusal and permits a fresh check', async () => {
    const refusal = 'The source package changed. Review the current template.';
    vi.spyOn(api, 'validateFormData').mockRejectedValueOnce(new Error(refusal))
      .mockResolvedValueOnce({ valid: true, errors: [], warnings: [] });
    const { result } = renderHook(() => useDocument());
    act(() => result.current.form.setValue('elements.Document.value', 'https://supplier.example/manual'));
    await act(async () => { expect(await result.current.validate()).toBe(false); });
    expect(result.current.error).toBeNull();
    expect(result.current.validationResult).toEqual({ valid: false, errors: [refusal], warnings: [] });
    expect(result.current.form.getValues('elements.Document.value')).toBe('https://supplier.example/manual');
    await act(async () => { expect(await result.current.validate()).toBe(true); });
    expect(result.current.validationResult?.valid).toBe(true);
  });

  it('clears a completed result when a draft is edited', async () => {
    vi.spyOn(api, 'validateFormData').mockResolvedValue({ valid: true, errors: [], warnings: [] });
    const { result } = renderHook(() => useDocument());
    await act(async () => { expect(await result.current.validate()).toBe(true); });
    expect(result.current.validationResult?.valid).toBe(true);
    act(() => result.current.form.setValue('elements.Document.value', 'https://supplier.example/updated'));
    expect(result.current.validationResult).toBeNull();
  });

  it.each(['first', 'second'])('only applies the latest validation when %s finishes first', async (order) => {
    const checks: Array<() => void> = [];
    vi.spyOn(api, 'validateFormData').mockImplementation(() => new Promise(resolve => {
      const first = !checks.length;
      checks.push(() => resolve({ valid: first, errors: [], warnings: [] }));
    }));
    const { result } = renderHook(() => useDocument());
    let earlier!: Promise<boolean>;
    let later!: Promise<boolean>;
    act(() => { earlier = result.current.validate(); later = result.current.validate(); });
    if (order === 'first') {
      await act(async () => { checks[0](); expect(await earlier).toBe(false); });
      expect(result.current.validating).toBe(true);
      expect(result.current.validationResult).toBeNull();
      await act(async () => { checks[1](); expect(await later).toBe(false); });
    } else {
      await act(async () => { checks[1](); expect(await later).toBe(false); });
      await act(async () => { checks[0](); expect(await earlier).toBe(false); });
    }
    expect(result.current.validating).toBe(false);
    expect(result.current.validationResult?.valid).toBe(false);
  });

  it.each(['first', 'second'])('keeps only the latest package check when %s finishes first', async order => {
    const { result } = renderHook(() => useDocument());
    const callbacks: Array<() => void> = [];
    vi.mocked(api.checkConformanceForTemplate).mockImplementation((_, __, format) =>
      new Promise(resolve => callbacks.push(() => resolve({
        format: format ?? 'aasx', passed: format === 'aasx-xml',
        errors: [], warnings: [], duration_ms: 10, engine_version: 'test',
      }))));
    let earlier!: Promise<void>;
    let later!: Promise<void>;
    await act(async () => { earlier = result.current.verifyExport('aasx'); });
    await act(async () => { later = result.current.verifyExport('aasx-xml'); });
    expect(callbacks).toHaveLength(2);
    if (order === 'first') {
      await act(async () => { callbacks[0](); await earlier; });
      expect(result.current.conformanceChecking).toBe(true);
      expect(result.current.conformanceResult).toBeNull();
      await act(async () => { callbacks[1](); await later; });
    } else {
      await act(async () => { callbacks[1](); await later; });
      await act(async () => { callbacks[0](); await earlier; });
    }
    expect(result.current.conformanceChecking).toBe(false);
    expect(result.current.conformanceResult).toMatchObject({ format: 'aasx-xml', passed: true });
  });

  it('ignores a late package failure after an edit and a new successful check', async () => {
    const { result } = renderHook(() => useDocument());
    let refuse!: () => void;
    vi.mocked(api.checkConformanceForTemplate).mockImplementationOnce(() =>
      new Promise((_, reject) => { refuse = () => reject(new Error('Previous package failed')); }));
    let earlier!: Promise<void>;
    await act(async () => { earlier = result.current.verifyExport('aasx'); });
    act(() => result.current.form.setValue('elements.Document.value', 'https://supplier.example/new'));
    await act(async () => { await result.current.verifyExport('aasx-xml'); });
    await act(async () => { refuse(); await earlier; });
    expect(result.current.conformanceResult?.passed).toBe(true);
    expect(result.current.conformanceChecking).toBe(false);
  });

  it('still surfaces a failure for the current package', async () => {
    const { result } = renderHook(() => useDocument());
    vi.mocked(api.checkConformanceForTemplate).mockRejectedValueOnce(new Error('Current package failed'));
    await act(async () => { await expect(result.current.verifyExport()).rejects.toThrow('Current package failed'); });
    expect(result.current.conformanceResult).toBeNull();
    expect(result.current.conformanceChecking).toBe(false);
  });

  it('pins validation and all export requests to the reviewed bytes without changing the draft', async () => {
    const digest = '2'.repeat(64);
    const validate = vi.spyOn(api, 'validateFormData').mockResolvedValue({
      valid: true, errors: [], warnings: [],
    });
    const { result } = renderHook(() => useDocument({ ...template, templateSha256: digest }));
    const saved = structuredClone(result.current.form.getValues());
    await act(async () => {
      await result.current.validate();
      await result.current.exportAasx(undefined, 'aasx-xml');
      await result.current.exportJson(undefined, 'json-3.1');
      await result.current.exportPdf();
      await result.current.verifyExport();
    });
    for (const fn of [
      validate, api.exportAsAasx, api.exportAsJson, api.exportAsPdf, api.checkConformanceForTemplate,
    ]) {
      expect(fn).toHaveBeenCalledOnce();
      expect(vi.mocked(fn).mock.calls[0][1]).toEqual({ ...saved, templateSha256: digest });
    }
    expect(result.current.form.getValues()).toEqual(saved);
    expect(result.current.form.getValues()).not.toHaveProperty('templateSha256');
  });

  it('does not rebind a draft explicitly pinned to a different source', async () => {
    const { result } = renderHook(() => useDocument({ ...template, templateSha256: '3'.repeat(64) }));
    act(() => result.current.form.reset({ ...result.current.form.getValues(), templateSha256: '4'.repeat(64) }));
    await expect(result.current.exportJson()).rejects.toThrow('different source package');
    expect(api.exportAsJson).not.toHaveBeenCalled();
  });

  it('previews both references, keeps the file out of form data and discards a cancelled choice', async () => {
    render(<Editor />);
    const file = makeFile('private bytes', 'personal-name.pdf');
    const before = JSON.stringify(editor.form.getValues());
    const input = screen.getByLabelText('Attach a file for Manual');
    input.focus();
    supply(file);
    const dialog = screen.getByRole('dialog', { name: 'Change the file reference for Manual?' });
    expect(dialog).toHaveTextContent('/aasx/files/Original.txt');
    expect(dialog).toHaveTextContent('text/plain');
    expect(dialog).toHaveTextContent('application/pdf');
    expect(dialog).toHaveTextContent(/\/aasx\/files\/attachment-[\w-]+\.pdf/);
    expect(screen.getByRole('button', { name: 'Keep current reference' })).toHaveFocus();
    expect(JSON.stringify(editor.form.getValues())).toBe(before);
    expect(editor.packageFiles.files).toHaveLength(0);
    expect(await editor.packageFiles.selectedParts()).toEqual([]);
    expect(file.arrayBuffer).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Keep current reference' }));
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(input).toHaveFocus();
    expect(JSON.stringify(editor.form.getValues())).toBe(before);
    expect(editor.packageFiles.files).toHaveLength(0);
    expect(file.arrayBuffer).not.toHaveBeenCalled();
  });

  it('commits exactly the reviewed replacement for a URL and preserves the local file name only in memory', () => {
    render(<Editor />);
    const url = 'https://example.test/guide.pdf';
    act(() => editor.form.setValue('elements.Document.value', url));
    const file = makeFile('restricted', 'internal-part.txt');
    supply(file);
    expect(screen.getByRole('dialog')).toHaveTextContent(url);
    const shown = screen.getByText(/^\/aasx\/files\/attachment-.*\.txt$/).textContent;
    acceptReview();
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(editor.packageFiles.files[0]).toMatchObject({ file, path: shown, contentType: 'text/plain' });
    expect(editor.form.getValues().elements.Document).toMatchObject({ value: shown, contentType: 'text/plain' });
    expect(JSON.stringify(editor.form.getValues())).not.toContain('internal-part');
    expect(file.arrayBuffer).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Remove attachment for Manual' })).toHaveFocus();
  });

  it('separates changed media from the original path even when the suffix is compatible', () => {
    render(<Editor />);
    act(() => {
      editor.form.setValue('elements.Document.value', '/drawing.pdf');
      editor.form.setValue('elements.Document.contentType', 'image/svg+xml');
    });
    supply(makeFile('restricted', 'selected.pdf'));
    expect(screen.getByRole('dialog')).toHaveTextContent('image/svg+xml');
    expect(editor.packageFiles.files).toHaveLength(0);
    acceptReview();
    expect(editor.form.getValues().elements.Document).toMatchObject({
      value: expect.stringMatching(/^\/aasx\/files\/attachment-.*\.pdf$/), contentType: 'application/pdf',
    });
  });

  it.each(['cancel', 'edit', 'reset', 'revision', 'unmount'] as const)(
    'drops an unconfirmed file on %s', async mode => {
      const ui = render(<Editor />);
      const file = makeFile();
      supply(file);
      const dialog = screen.getByRole('dialog');
      const old = screen.getByRole('button', { name: 'Use new reference' });
      if (mode === 'cancel') fireEvent(dialog, new Event('cancel', { cancelable: true }));
      if (mode === 'edit') act(() => editor.form.setValue('elements.Document.contentType', 'application/pdf'));
      if (mode === 'reset') act(() => editor.resetForm());
      if (mode === 'revision') {
        await act(async () => editor.activateRevision({ ...template, idShort: 'Other' }, { elements: {} }));
      }
      if (mode === 'unmount') ui.unmount();
      expect(screen.queryByRole('dialog')).toBeNull();
      fireEvent.click(old);
      expect(editor.packageFiles.files).toHaveLength(0);
      expect(file.arrayBuffer).not.toHaveBeenCalled();
      expect(JSON.stringify(editor.form.getValues())).not.toContain('attachment-');
    }
  );

  it('attaches directly to an empty field or an unchanged compatible path', () => {
    render(<Editor />);
    for (const path of ['/guide.txt', '']) {
      act(() => editor.form.setValue('elements.Document.value', path));
      supply(makeFile());
      expect(screen.queryByRole('dialog')).toBeNull();
      expect(editor.packageFiles.files).toHaveLength(1);
      expect(editor.packageFiles.files[0].path).toEqual(path || expect.stringMatching(/^\/aasx\/files\//));
      act(() => editor.packageFiles.clear());
    }
  });

  it.each([
    { referenceCount: 2, fromEditedSubmodel: true },
    { referenceCount: 1, fromEditedSubmodel: false },
    { fromEditedSubmodel: true },
    { referenceCount: 1, fromEditedSubmodel: true, uploadBlock: 'alias' as const },
  ])('does not reuse a shared, external, ambiguous or blocked path (%o)', details => {
    const source = { ...template, supplementaryFiles: [], fileIssues: [{
      path: document.value as string, expectedTypes: ['text/plain'], storedType: null, ...details,
    }] };
    render(<Editor source={source} />);
    supply(makeFile());
    expect(screen.getByRole('dialog')).toHaveTextContent('/aasx/files/Original.txt');
    acceptReview();
    expect(editor.packageFiles.files[0].path).not.toBe(document.value);
  });

  it('keeps an unchanged type and path when the missing part belongs only to this field', () => {
    const source = { ...template, supplementaryFiles: [], fileIssues: [{
      path: document.value as string, expectedTypes: ['text/plain'], storedType: null,
      fromEditedSubmodel: true, referenceCount: 1,
    }] };
    render(<Editor source={source} />);
    supply(makeFile());
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(editor.packageFiles.files[0].path).toBe(document.value);
  });

  it('also detects another reference added to the draft after parsing', () => {
    render(<Editor />);
    act(() => {
      editor.form.setValue('elements.Document.value', '/new.txt');
      editor.form.setValue('elements.Other', { value: '/NEW.txt', contentType: 'text/plain' });
    });
    supply(makeFile());
    expect(screen.getByRole('dialog')).toHaveTextContent('/new.txt');
    acceptReview();
    expect(editor.form.getValues().elements.Other.value).toBe('/NEW.txt');
    expect(editor.packageFiles.files[0].path).not.toBe('/new.txt');
  });

  it('describes shared references on a package-wide selection and keeps its exact path', () => {
    const [issue] = template.fileIssues!;
    render(<Editor source={{ ...template, fileIssues: [{ ...issue, referenceCount: 3 }] }} />);
    expect(screen.getByText('This file supplies all 3 references to this path.')).toBeInTheDocument();
    supply(makeFile(), 'Supply Needed.txt');
    expect(editor.packageFiles.files[0].path).toBe(issue.path);
  });

  it.each([
    ['/job.aml', 'data.xml', 'application/xml'],
    ['/table.csv', 'notes.txt', 'text/plain'],
    ['/memo.txt', 'table.csv', 'text/plain'],
  ])('does not silently relabel a different format as %s even with the same media type', (path, name, contentType) => {
    const file = makeFile('synthetic', name);
    expect(() => selectPart(file, { path, contentType, source: true }, [])).toThrow('matching');
    const proposed = selectPart(file, { path, contentType }, []);
    expect(proposed.path).not.toBe(path);
    expect(proposed.path.endsWith(name.slice(name.lastIndexOf('.')))).toBe(true);
  });

  it('discards a pending decision if another attachment is selected', () => {
    render(<Editor />);
    supply(makeFile());
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    act(() => {
      editor.packageFiles.stage(makeFile(), { source: true, path: '/aasx/files/Needed.txt' });
    });
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(editor.packageFiles.files.map(x => x.path)).toEqual(['/aasx/files/Needed.txt']);
    expect(editor.form.getValues().elements.Document.value).toBe(document.value);
  });

  it.each([
    ['media', '/Example.aml', 'application/mtp', 'media type'],
    ['extension', '/drawing.svg', 'application/pdf', 'extension'],
    ['path', 'drawing.png', 'image/png', 'absolute package path'],
    ['conflict', '/photo.png', 'image/png', 'conflicting'],
    ['alias', '/duplicate.txt', 'text/plain', 'another package path'],
  ] as const)('explains a source %s hold without an unusable picker', (uploadBlock, path, media, hint) => {
    const source = { ...template, fileIssues: [{ path, expectedTypes: [media], storedType: null, uploadBlock }] };
    render(<Editor source={source} />);
    expect(screen.queryByLabelText(/^Supply /)).toBeNull();
    expect(screen.getByText(path)).toBeInTheDocument();
    expect(screen.getByText(new RegExp(hint, 'i'))).toBeInTheDocument();
    expect(screen.getByText(media)).toBeInTheDocument();
  });

  const mutableSource = {
    ...template, templateSha256: 'e'.repeat(64),
    fileIssues: [{ ...template.fileIssues![0], fromEditedSubmodel: true }],
  };
  const reviewed = (issues = template.fileIssues!, digest = mutableSource.templateSha256) => ({
    valid: true, errors: [], warnings: [], fileReview: { templateSha256: digest, issues },
  });

  it('checks editable references without file bytes and hides ones removed by the current draft', async () => {
    const validate = vi.spyOn(api, 'validateFormData').mockResolvedValue(reviewed([]));
    render(<Editor source={mutableSource} />);
    supply(makeFile());
    acceptReview();
    expect(screen.queryByLabelText('Supply Needed.txt')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Check current references' }));
    expect(await screen.findByText(/no unresolved file references/i)).toBeInTheDocument();
    expect(screen.queryByLabelText('Supply Needed.txt')).toBeNull();
    expect(validate.mock.calls[0][4]).toBe(mutableSource.templateSha256);
    expect(validate.mock.calls[0][1]).not.toHaveProperty('attachments');
    expect(JSON.stringify(validate.mock.calls[0])).not.toContain('confidential');
  });

  it('offers the current path, then expires the result when the form changes', async () => {
    vi.spyOn(api, 'validateFormData').mockResolvedValue(reviewed([
      { path: '/current.pdf', expectedTypes: ['application/pdf'], storedType: null },
    ]));
    render(<Editor source={mutableSource} />);
    fireEvent.click(screen.getByRole('button', { name: 'Check current references' }));
    expect(await screen.findByLabelText('Supply current.pdf')).toHaveAttribute('accept', '.pdf');
    expect(screen.queryByLabelText('Supply Needed.txt')).toBeNull();
    act(() => editor.form.setValue('elements.Document.value', '/different.pdf'));
    expect(screen.queryByLabelText('Supply current.pdf')).toBeNull();
    expect(screen.getByText(/form changed/i)).toBeInTheDocument();
  });

  it('discards a response for an earlier edit even after a newer check finishes', async () => {
    let finish!: (data: ReturnType<typeof reviewed>) => void;
    vi.spyOn(api, 'validateFormData')
      .mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }))
      .mockResolvedValueOnce(reviewed([]));
    render(<Editor source={mutableSource} />);
    const request = () => fireEvent.click(screen.getByRole('button', { name: 'Check current references' }));
    request();
    act(() => editor.form.setValue('elements.Document.value', '/different.pdf'));
    request();
    await screen.findByText(/no unresolved file references/i);
    await act(async () => finish(reviewed()));
    expect(screen.queryByLabelText('Supply Needed.txt')).toBeNull();
    expect(screen.getByText(/no unresolved file references/i)).toBeInTheDocument();
  });

  it.each([
    { valid: false, warnings: [], errors: [{ field: 'a', message: 'missing', code: 'required' }] },
    { valid: true, warnings: [], errors: [] },
    reviewed(template.fileIssues!, '0'.repeat(64)),
  ])('does not present an invalid check as a successful review', async result => {
    vi.spyOn(api, 'validateFormData').mockResolvedValue(result);
    render(<Editor source={mutableSource} />);
    fireEvent.click(screen.getByRole('button', { name: 'Check current references' }));
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    expect(screen.queryByLabelText('Supply Needed.txt')).toBeNull();
  });

  const sourceThumbnail = {
    ...template, templateSha256: 'a'.repeat(64),
    fileIssues: [{ path: '/Thumbnail.jpg', expectedTypes: ['image/png'], storedType: 'image/jpeg' }],
    thumbnailProposal: {
      path: '/Thumbnail.jpg', expectedType: 'image/png', storedType: 'image/jpeg',
      sha256: 'b'.repeat(64), bytes: 107948,
    },
  };

  it('retains the original image by default and binds the choice to the exact source', () => {
    render(<Editor source={sourceThumbnail} />);
    const label = /use image\/jpeg for this thumbnail/i;
    expect(screen.getByRole('checkbox', { name: label })).not.toBeChecked();
    expect(screen.queryByLabelText(/^Supply /)).toBeNull();
    expect(screen.getByText('b'.repeat(64))).toBeInTheDocument();
    fireEvent.click(screen.getByRole('checkbox', { name: label }));
    expect(editor.form.getValues('metadata.acceptThumbnailTypeFor')).toBe('a'.repeat(64));
    expect(screen.getByRole('checkbox', { name: label })).toBeChecked();
    expect(editor.packageFiles.files).toHaveLength(0);
    fireEvent.click(screen.getByRole('checkbox', { name: label }));
    expect(editor.form.getValues('metadata.acceptThumbnailTypeFor')).toBeUndefined();
  });

  it.each([true, false])('lets a draft clear an old choice even when the new repair option is %s', visible => {
    const { rerender } = render(<Editor source={sourceThumbnail} />);
    fireEvent.click(screen.getByRole('checkbox', { name: /use image\/jpeg for this thumbnail/i }));
    const replacement = visible ? sourceThumbnail : { ...template, fileIssues: [] };
    rerender(<Editor source={{ ...replacement, templateSha256: 'd'.repeat(64) }} />);
    expect(screen.getByRole('alert')).toHaveTextContent(/old thumbnail/i);
    fireEvent.click(screen.getByRole('button', { name: /clear thumbnail decision/i }));
    expect(editor.form.getValues('metadata.acceptThumbnailTypeFor')).toBeUndefined();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('offers no correction when only a stored type is known', () => {
    render(<Editor source={{ ...sourceThumbnail, thumbnailProposal: undefined }} />);
    expect(screen.getByText(/package stores image\/jpeg/i)).toBeInTheDocument();
    expect(screen.queryByRole('checkbox', { name: /thumbnail/i })).toBeNull();
  });

  it('accepts both JPEG suffixes when the referenced path is mixed case', () => {
    const fileIssues = [{ path: '/Photo.JPG', expectedTypes: ['image/jpeg'], storedType: null }];
    render(<Editor source={{ ...template, fileIssues }} />);
    expect(screen.getByLabelText('Supply Photo.JPG')).toHaveAttribute('accept', '.jpg,.jpeg');
    supply(makeFile('checked on export', 'selected.jpeg'), 'Supply Photo.JPG');
    expect(editor.packageFiles.files[0]).toMatchObject({ path: '/Photo.JPG', contentType: 'image/jpeg' });
  });

  it('keeps older cached schemas from offering incompatible files', () => {
    const fileIssues = ['/Example.aml', '/unsupported.constructor', '/unavailable.svg'].map(path => ({
      path, expectedTypes: ['application/mtp'], storedType: null,
    }));
    render(<Editor source={{ ...template, fileIssues }} />);
    expect(screen.queryAllByLabelText(/^Supply /)).toHaveLength(0);
    expect(screen.getByText('Source file issues (3)')).toBeInTheDocument();
  });

  it('offers compatible file types and distinguishes a selection from verification', () => {
    render(<Editor />);
    expect(screen.getByLabelText('Supply Needed.txt')).toHaveAttribute('accept', '.txt');
    supply(makeFile(), 'Supply Needed.txt');
    expect(screen.getByText(/selected.*verify/i)).toBeInTheDocument();
    expect(screen.queryByLabelText('Supply Needed.txt')).toBeNull();
    fireEvent.click(screen.getByLabelText('Remove selected file /aasx/files/Needed.txt'));
    expect(screen.getByLabelText('Supply Needed.txt')).toBeInTheDocument();
  });

  it('keeps content and local names out of drafts, JSON and PDF, encoding only on demand', async () => {
    render(<Editor />);
    const value = 'ü'.repeat(25001) + '✔';
    const file = makeFile(value);
    supply(file);
    acceptReview();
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

  it.each([true, false])(
    'checks file transfer on every cached revision (verified %s)',
    async (verified) => {
      render(<Editor />);
      supply(makeFile());
      acceptReview();
      const data = editor.form.getValues();
      const store = editor.packageFiles;
      const expected = await store.selectedParts();
      expect(expected).toHaveLength(1);
      if (verified) {
        const transfer = await store.verifyTransfer(expected);
        transfer(template);
      }
      await act(async () => editor.activateRevision(template, data));
      expect(await editor.packageFiles.selectedParts()).toEqual(verified ? expected : []);
      await act(async () => editor.activateRevision(template, data));
      expect(editor.packageFiles.files).toHaveLength(0);
    }
  );

  it('retains a verified selection for one explicit revision switch only', async () => {
    render(<Editor />);
    supply(makeFile());
    acceptReview();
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
    acceptReview();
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
    acceptReview();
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

describe('late Classic downloads', () => {
  function pendingBody(ok = true) {
    // Exercise the real service boundary. Hold the body after the headers arrived.
    vi.restoreAllMocks();
    let release!: () => void;
    const wait = new Promise<void>(resolve => { release = resolve; });
    let begin!: () => void;
    const reading = new Promise<void>(resolve => { begin = resolve; });
    const blob = vi.fn(async () => { begin(); await wait; return new Blob(['fixture']); });
    const json = vi.fn(async () => { begin(); await wait; return { message: 'Previous draft failed' }; });

    async function start(send: () => Promise<void>) {
      let previous!: Promise<void>;
      await act(async () => {
        previous = send();
        // An attachment digest can finish after act flushes. Wait for the body
        // reader itself, and surface any earlier request failure immediately.
        await Promise.race([reading, previous]);
      });
      return { previous };
    }

    vi.stubGlobal('fetch', vi.fn(async () => ({
      ok, status: ok ? 200 : 422, headers: new Headers({
        'Content-Type': 'application/json',
        ...(ok ? { 'Classic-Form-Version': '1' } : {}),
      }),
      blob, json,
    })));
    const create = vi.fn(() => 'blob:example');
    const revoke = vi.fn();
    vi.stubGlobal('URL', class extends URL {
      static createObjectURL = create;
      static revokeObjectURL = revoke;
    });
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    return { start, release, blob, json, create, revoke, click };
  }

  it.each(['aasx', 'aasx-json-3.1', 'aasx-xml', 'json', 'json-3.1', 'pdf'] as const)(
    'blocks a late %s body after an edit and accepts the next request',
    async format => {
      const io = pendingBody();
      const { result } = renderHook(() => useDocument());
      const save = () => {
        if (format === 'pdf') return result.current.exportPdf();
        if (format === 'json' || format === 'json-3.1') {
          return result.current.exportJson(undefined, format);
        }
        return result.current.exportAasx(undefined, format);
      };
      const { previous } = await io.start(save);
      expect(io.blob).toHaveBeenCalledOnce();
      act(() => result.current.form.setValue('elements.Document.value', 'https://supplier.example/new'));
      io.release();
      await expect(previous).rejects.toThrow('The form changed');
      expect(io.create).not.toHaveBeenCalled();
      expect(io.click).not.toHaveBeenCalled();
      await act(async () => { await save(); });
      expect(io.click).toHaveBeenCalledOnce();
      expect(io.revoke).toHaveBeenCalledWith('blob:example');
    },
  );

  it.each(['leave', 'switch'])('blocks a late download on %s', async mode => {
    const io = pendingBody();
    const { result, unmount } = renderHook(() => useDocument());
    const { previous } = await io.start(() => result.current.exportJson());
    expect(io.blob).toHaveBeenCalledOnce();
    if (mode === 'leave') unmount();
    else act(() => result.current.activateRevision({ ...template, idShort: 'Other' }, { elements: {} }));
    io.release();
    await expect(previous).rejects.toThrow('The form changed');
    expect(io.create).not.toHaveBeenCalled();
    expect(io.click).not.toHaveBeenCalled();
  });

  it.each(['attach', 'remove', 'replace'] as const)(
    'stops delivery on a same-turn file change before React renders (%s)',
    async action => {
      const io = pendingBody();
      const { result } = renderHook(() => useDocument());
      const target = { path: '/aasx/files/Needed.txt', contentType: 'text/plain', source: true };
      if (action !== 'attach') {
        act(() => { result.current.packageFiles.stage(makeFile('first'), target); });
      }
      const { previous } = await io.start(() => result.current.exportAasx());
      expect(io.blob).toHaveBeenCalledOnce();
      await act(async () => {
        if (action !== 'attach') result.current.packageFiles.remove(target.path);
        if (action !== 'remove') result.current.packageFiles.stage(makeFile('second'), target);
        io.release();
        await expect(previous).rejects.toThrow('The form changed');
      });
      expect(io.click).not.toHaveBeenCalled();
      expect(io.create).not.toHaveBeenCalled();
      await act(async () => { await result.current.exportAasx(); });
      expect(io.click).toHaveBeenCalledOnce();
    },
  );

  it('stops a prepared download if an attachment is added before the request', async () => {
    const { result } = renderHook(() => useDocument());
    await act(async () => {
      const previous = result.current.exportAasx();
      result.current.packageFiles.stage(makeFile(), {
        path: '/aasx/files/Needed.txt', contentType: 'text/plain', source: true,
      });
      await expect(previous).rejects.toThrow('The form changed');
    });
    expect(api.exportAsAasx).not.toHaveBeenCalled();
  });

  it('invalidates validation synchronously on an attachment change', async () => {
    vi.spyOn(api, 'validateFormData').mockResolvedValue({ valid: true, errors: [], warnings: [] });
    const { result } = renderHook(() => useDocument());
    await act(async () => {
      const previous = result.current.validate();
      result.current.packageFiles.stage(makeFile(), {
        path: '/aasx/files/Needed.txt', contentType: 'text/plain', source: true,
      });
      expect(await previous).toBe(false);
    });
    expect(result.current.validationResult).toBeNull();
    await act(async () => { expect(await result.current.validate()).toBe(true); });
  });

  it('prevents a superseded conformance check from sending a stale package', async () => {
    const { result } = renderHook(() => useDocument());
    await act(async () => {
      const previous = result.current.verifyExport();
      result.current.packageFiles.stage(makeFile(), {
        path: '/aasx/files/Needed.txt', contentType: 'text/plain', source: true,
      });
      await previous;
    });
    expect(api.checkConformanceForTemplate).not.toHaveBeenCalled();
    expect(result.current.conformanceResult).toBeNull();
  });

  it('discards late refusal details while preserving current feedback', async () => {
    const io = pendingBody(false);
    const { result } = renderHook(() => useDocument());
    const { previous } = await io.start(() => result.current.exportPdf());
    expect(io.json).toHaveBeenCalledOnce();
    act(() => result.current.form.setValue('elements.Document.value', 'https://supplier.example/new'));
    io.release();
    await expect(previous).rejects.toThrow('The form changed');
    await expect(result.current.exportPdf()).rejects.toThrow('Previous draft failed');
    expect(io.create).not.toHaveBeenCalled();
  });
});

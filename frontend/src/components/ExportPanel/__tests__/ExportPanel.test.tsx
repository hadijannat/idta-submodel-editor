import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';

import { ExportPanel } from '../index';
import { ApiError } from '../../../services/api';

describe('ExportPanel', () => {
  afterEach(cleanup);

  const legacy = (message: string) => ({
    passed: false, warnings: [], duration_ms: 3, format: 'aasx' as const,
    engine_version: 'aas-test-engines 1.0.3',
    errors: [{ level: 'error', message }],
  });

  it.each([
    ['Missing attribute first @ /submodels/0/value/1', 'both relationship endpoints'],
    ['Missing attribute second @ /submodels/1/value/0', 'both relationship endpoints'],
    ['Missing attribute contentType @ /submodels/0/value/1', 'media type of the file'],
    ['Cannot convert to string: must be a Property @ /ContactInformation/0/AvailableTime', 'Preserve translations'],
    ["'Other' is not a valid RoleOfContactPerson @ /ContactInformation/0/RoleOfContactPerson", 'role code'],
    ['Constraint AASd-002 violated: idShort shall match [a-zA-Z][a-zA-Z0-9_]* @ /submodels/0', 'A hyphen'],
    ["invalid namespace, got '{https://admin-shell.io/aas/3/1}environment' @ /", 'reader for that version'],
  ])('explains a legacy result and keeps the original message for %s', (message, hint) => {
    const test = legacy(message);
    render(<ExportPanel {...baseProps} conformanceResult={{ ...test, errors: [...test.errors, ...test.errors] }} />);
    expect(screen.getAllByText(hint, { exact: false })).toHaveLength(1);
    expect(screen.getAllByText(message)).toHaveLength(2);
    expect(screen.getByText(/conformance check failed/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Model inside AASX'), { target: { value: 'aasx-xml' } });
    expect(screen.queryByText(hint, { exact: false })).toBeNull();
  });

  it('uses only reported errors from the supported reader and format', () => {
    const issue = legacy('Missing attribute first @ /submodels/0/value/1');
    const { rerender } = render(<ExportPanel {...baseProps} conformanceResult={issue} />);
    expect(screen.getByText('What to check for AAS 3.0')).toBeInTheDocument();
    for (const change of [
      { passed: true }, { engine_version: null }, { engine_version: 'other' },
      { errors: [], warnings: issue.errors },
      { errors: legacy('Missing attribute first @ /other').errors },
    ]) {
      rerender(<ExportPanel {...baseProps} conformanceResult={{ ...issue, ...change }} />);
      expect(screen.queryByText('What to check for AAS 3.0')).toBeNull();
    }
  });

  const baseProps = {
    templateName: 'Digital Nameplate',
    onExportAasx: vi.fn(async () => {}),
    onExportJson: vi.fn(async () => {}),
    onExportPdf: vi.fn(async () => {}),
    onVerify: vi.fn(async () => {}),
    onValidate: vi.fn(async () => true),
    onReset: vi.fn(),
  };

  it.each(['Validate', 'Reset Form'])('clears prior server findings on %s', async label => {
    const onExportAasx = vi.fn(async () => {
      throw new ApiError('Rejected', 422, {
        detail: { errors: [{ field: 'MarkingFile', message: 'Old refusal' }], warnings: ['Old note'] },
      });
    });
    const onValidate = vi.fn(async () => true);
    const onReset = vi.fn();
    render(<ExportPanel {...baseProps} {...{ onExportAasx, onValidate, onReset }} />);
    fireEvent.click(screen.getByRole('button', { name: 'Export AASX' }));
    expect(await screen.findByText('MarkingFile: Old refusal')).toBeInTheDocument();
    expect(screen.getByText(/Old note/)).toBeInTheDocument();
    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValue(true);
    try {
      if (label === 'Reset Form') {
        fireEvent.click(screen.getByRole('button', { name: label }));
        expect(onReset).not.toHaveBeenCalled();
        expect(screen.getByText('MarkingFile: Old refusal')).toBeInTheDocument();
      }
      fireEvent.click(screen.getByRole('button', { name: label }));
      if (label === 'Validate') expect(onValidate).toHaveBeenCalledTimes(2);
      else expect(onReset).toHaveBeenCalledOnce();
      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
      expect(screen.queryByText(/Old refusal|Old note/)).not.toBeInTheDocument();
    } finally {
      confirm.mockRestore();
    }
  });

  it.each(['Export JSON', 'Verify'])('asks for a fresh check when %s loses validation', async label => {
    const run = vi.fn(async () => {});
    render(
      <ExportPanel {...baseProps} onValidate={async () => false} onExportJson={run} onVerify={run} />
    );
    fireEvent.click(screen.getByRole('button', { name: label }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Check the current form and validate again.');
    expect(run).not.toHaveBeenCalled();
  });

  it('keeps the submitted filename visible until the response arrives', async () => {
    let finish!: () => void;
    const pending = new Promise<void>(resolve => { finish = resolve; });
    const download = vi.fn(() => pending);
    render(<ExportPanel {...baseProps} onExportJson={download} />);
    const field = screen.getByLabelText(/Custom filename/);
    fireEvent.change(field, { target: { value: 'sample' } });
    fireEvent.click(screen.getByRole('button', { name: 'Export JSON' }));
    await waitFor(() => expect(download).toHaveBeenCalledOnce());
    try {
      expect(field).toBeDisabled();
      expect(field).toHaveValue('sample');
    } finally {
      finish();
    }
    await waitFor(() => expect(field).toBeEnabled());
  });

  it('explains the source compatibility limit without switching formats or renaming fields', () => {
    render(<ExportPanel {...baseProps} singleLetterIdShorts={10} />);
    const format = screen.getByRole('combobox', { name: 'Model inside AASX' });
    expect(format).toHaveValue('aasx');
    expect(screen.getByText(/10 single-letter/)).toHaveTextContent('AASd-002');
    expect(screen.getByText(/10 single-letter/)).toHaveTextContent('AAS 3.0');
    fireEvent.change(format, { target: { value: 'aasx-json-3.1' } });
    expect(format).toHaveValue('aasx-json-3.1');
    expect(screen.getByText(/10 single-letter/)).toHaveTextContent('corrected template');
  });

  it('uses the selected AASX encoding for both actions and hides a report for the other encoding', async () => {
    const download = vi.fn(async () => {});
    const verify = vi.fn(async () => {});
    render(
      <ExportPanel
        {...baseProps}
        onExportAasx={download}
        onVerify={verify}
        conformanceResult={{
          passed: true, errors: [], warnings: [], engine_version: 'default-engine',
          duration_ms: 10, format: 'aasx',
        }}
      />
    );
    const format = screen.getByRole('combobox', { name: 'Model inside AASX' });
    expect(format).toHaveValue('aasx');
    expect(screen.getByText(/default-engine/)).toBeInTheDocument();
    fireEvent.change(format, { target: { value: 'aasx-xml' } });
    expect(screen.queryByText(/default-engine/)).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(/Custom filename/), { target: { value: 'part' } });
    fireEvent.click(screen.getByRole('button', { name: 'Verify' }));
    await waitFor(() => expect(verify).toHaveBeenCalledWith('aasx-xml'));
    fireEvent.click(screen.getByRole('button', { name: 'Export AASX' }));
    await waitFor(() => expect(download).toHaveBeenCalledWith('part', 'aasx-xml'));
  });

  it('checks both JSON downloads when the 3.1 profile is selected', async () => {
    const download = vi.fn(async () => {});
    const json = vi.fn(async () => {});
    const verify = vi.fn(async () => {});
    render(
      <ExportPanel
        {...baseProps}
        onExportAasx={download}
        onExportJson={json}
        onVerify={verify}
        conformanceResult={{
          passed: true, errors: [], warnings: [], engine_version: 'previous-check',
          duration_ms: 10, format: 'aasx',
        }}
      />
    );
    const profile = screen.getByRole('combobox', { name: 'Model inside AASX' });
    fireEvent.change(profile, { target: { value: 'aasx-json-3.1' } });
    expect(profile).toHaveValue('aasx-json-3.1');
    expect(screen.queryByText(/previous-check/)).not.toBeInTheDocument();
    expect(screen.getByText(/Export JSON checks the model alone/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Verify' }));
    await waitFor(() => expect(verify).toHaveBeenCalledWith('aasx-json-3.1'));
    fireEvent.change(screen.getByLabelText(/Custom filename/), { target: { value: 'part' } });
    fireEvent.click(screen.getByRole('button', { name: 'Export AASX' }));
    await waitFor(() => expect(download).toHaveBeenCalledWith('part', 'aasx-json-3.1'));
    fireEvent.click(screen.getByRole('button', { name: 'Export JSON' }));
    await waitFor(() => expect(json).toHaveBeenCalledWith('part', 'json-3.1'));
    fireEvent.change(profile, { target: { value: 'aasx' } });
    fireEvent.click(screen.getByRole('button', { name: 'Export JSON' }));
    await waitFor(() => expect(json).toHaveBeenLastCalledWith('part', 'json'));
  });

  it('does not present a checked JSON package result for XML or the original writer', () => {
    render(
      <ExportPanel
        {...baseProps}
        conformanceResult={{
          passed: false, errors: [{level: 'error', message: 'Rejected identifier'}],
          warnings: [], engine_version: 'checked-json', duration_ms: 8, format: 'aasx-json-3.1',
        }}
      />
    );
    const profile = screen.getByRole('combobox', { name: 'Model inside AASX' });
    expect(screen.queryByText('Rejected identifier')).not.toBeInTheDocument();
    fireEvent.change(profile, { target: { value: 'aasx-json-3.1' } });
    expect(screen.getByText('Rejected identifier')).toBeInTheDocument();
    fireEvent.change(profile, { target: { value: 'aasx-xml' } });
    expect(screen.queryByText('Rejected identifier')).not.toBeInTheDocument();
  });

  it('renders conformance summary when available', () => {
    render(
      <ExportPanel
        {...baseProps}
        conformanceResult={{
          passed: false,
          errors: [{ level: 'error', message: 'Missing AssetInformation.assetKind' }],
          warnings: [{ level: 'warning', message: 'Recommended field missing' }],
          engine_version: '0.3.1',
          duration_ms: 123,
          format: 'aasx',
        }}
      />
    );

    expect(screen.getByText('✗ AAS conformance check failed')).toBeInTheDocument();
    expect(
      screen.getByText(/Missing AssetInformation\.assetKind/)
    ).toBeInTheDocument();
    expect(screen.getByText(/Recommended field missing/)).toBeInTheDocument();
    expect(screen.getByText(/Engine: 0.3.1/)).toBeInTheDocument();
  });

  it('renders passing conformance summary with unknown engine fallback', () => {
    render(
      <ExportPanel
        {...baseProps}
        conformanceResult={{
          passed: true,
          errors: [],
          warnings: [],
          engine_version: null,
          duration_ms: 9,
          format: 'json',
        }}
      />
    );

    expect(screen.getByText('✓ AAS conformance check passed')).toBeInTheDocument();
    expect(screen.getByText(/Engine: unknown \| Duration: 9ms/)).toBeInTheDocument();
  });

  it('disables verify while conformance check is running', () => {
    render(<ExportPanel {...baseProps} conformanceChecking />);
    const verifyButton = screen.getByRole('button', { name: /Verifying\.\.\./i });
    expect(verifyButton).toBeDisabled();
  });
});

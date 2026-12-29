import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';

import { ExportPanel } from '../index';

describe('ExportPanel', () => {
  afterEach(cleanup);
  const baseProps = {
    templateName: 'Digital Nameplate',
    onExportAasx: vi.fn(async () => {}),
    onExportJson: vi.fn(async () => {}),
    onExportPdf: vi.fn(async () => {}),
    onVerify: vi.fn(async () => {}),
    onValidate: vi.fn(async () => true),
    onReset: vi.fn(),
  };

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

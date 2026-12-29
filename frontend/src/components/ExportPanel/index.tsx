/**
 * ExportPanel component for exporting filled submodels.
 */

import React, { useState } from 'react';
import { ApiError } from '../../services/api';
import type { AasxExportFormat, JsonExportFormat, ConformanceCheckResult } from '../../services/api';

import { compatibilityAdvice } from './compatibility';

interface ExportPanelProps {
  /** Template name */
  templateName: string;
  singleLetterIdShorts?: number;
  /** Export as AASX */
  onExportAasx: (filename?: string, format?: AasxExportFormat) => Promise<void>;
  /** Export as JSON */
  onExportJson: (filename?: string, format?: JsonExportFormat) => Promise<void>;
  /** Export as PDF */
  onExportPdf: (filename?: string) => Promise<void>;
  /** Verify export without downloading */
  onVerify: (format?: AasxExportFormat) => Promise<void>;
  /** Whether conformance verification is running */
  conformanceChecking?: boolean;
  /** Last conformance result */
  conformanceResult?: ConformanceCheckResult | null;
  /** Validate the form */
  onValidate: () => Promise<boolean>;
  /** Reset the form */
  onReset: () => void;
  /** Whether validation is in progress */
  validating?: boolean;
  /** Validation result */
  validationResult?: {
    valid: boolean;
    errors: string[];
    warnings: string[];
  } | null;
}

/**
 * Panel with export options and validation.
 */
export const ExportPanel: React.FC<ExportPanelProps> = ({
  templateName,
  singleLetterIdShorts = 0,
  onExportAasx,
  onExportJson,
  onExportPdf,
  onVerify,
  conformanceChecking = false,
  conformanceResult = null,
  onValidate,
  onReset,
  validating = false,
  validationResult,
}) => {
  const [exporting, setExporting] = useState<string | null>(null);
  const [verifying, setVerifying] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [packageFormat, setPackageFormat] = useState<AasxExportFormat>('aasx');
  const [customFilename, setCustomFilename] = useState('');
  const [serverErrors, setServerErrors] = useState<string[]>([]);
  const [serverWarnings, setServerWarnings] = useState<string[]>([]);

  const advice = compatibilityAdvice(conformanceResult);

  const clearFeedback = () => {
    setError(null);
    setServerErrors([]);
    setServerWarnings([]);
  };

  const captureServerIssues = (err: unknown): boolean => {
    if (!(err instanceof ApiError) || !err.details) {
      return false;
    }

    const rawDetails =
      typeof err.details === 'object' && err.details !== null ? err.details : undefined;
    const details =
      rawDetails &&
      'detail' in rawDetails &&
      typeof (rawDetails as Record<string, unknown>).detail !== 'undefined'
        ? (rawDetails as Record<string, unknown>).detail
        : rawDetails;

    if (typeof details !== 'object' || details === null) {
      return false;
    }

    const record = details as Record<string, unknown>;
    const errors = Array.isArray(record.errors) ? record.errors : [];
    const warnings = Array.isArray(record.warnings) ? record.warnings : [];

    if (errors.length === 0 && warnings.length === 0) {
      return false;
    }

    const formatIssue = (issue: unknown) => {
      if (typeof issue === 'object' && issue !== null) {
        const issueRecord = issue as Record<string, unknown>;
        const field = typeof issueRecord.field === 'string' ? issueRecord.field : '';
        const message = typeof issueRecord.message === 'string' ? issueRecord.message : '';
        if (field && message) {
          return `${field}: ${message}`;
        }
        if (message) {
          return message;
        }
      }
      return String(issue);
    };

    setServerErrors(errors.map(formatIssue));
    setServerWarnings(warnings.map(formatIssue));
    return true;
  };

  const handleExport = async (
    format: 'aasx' | 'json' | 'pdf',
    exportFn: (filename?: string) => Promise<void>
  ) => {
    setExporting(format);
    clearFeedback();

    try {
      // Validate first
      const isValid = await onValidate();
      if (!isValid) {
        setError('Export paused. Check the current form and validate again.');
        setExporting(null);
        return;
      }

      const filename = customFilename || undefined;
      await exportFn(filename);
    } catch (err) {
      if (captureServerIssues(err)) {
        setError('Server-side validation failed. Please review the errors below.');
      } else {
        const message = err instanceof Error ? err.message : 'Export failed';
        setError(message);
      }
    } finally {
      setExporting(null);
    }
  };

  const handleVerify = async () => {
    setVerifying(true);
    clearFeedback();

    try {
      const isValid = await onValidate();
      if (!isValid) {
        setError('Verification paused. Check the current form and validate again.');
        return;
      }

      await onVerify(packageFormat);
    } catch (err) {
      if (captureServerIssues(err)) {
        setError('Server-side validation failed. Please review the errors below.');
      } else {
        const message = err instanceof Error ? err.message : 'Verify failed';
        setError(message);
      }
    } finally {
      setVerifying(false);
    }
  };

  return (
    <div className="export-panel">
      <h3>Export Options</h3>

      <div className="export-filename">
        <label htmlFor="export-filename">Custom filename (optional)</label>
        <input
          id="export-filename"
          type="text"
          value={customFilename}
          disabled={!!exporting}
          onChange={(e) => setCustomFilename(e.target.value)}
          placeholder={templateName}
          className="export-filename-input"
        />
      </div>

      <div className="export-filename">
        <label htmlFor="package-format">Model inside AASX</label>
        <select
          id="package-format"
          className="export-filename-input"
          aria-describedby="encoding-scope"
          value={packageFormat}
          disabled={!!exporting || verifying || conformanceChecking}
          onChange={event => {
            const value = event.target.value;
            if (value !== 'aasx' && value !== 'aasx-json-3.1' && value !== 'aasx-xml') return;
            setPackageFormat(value);
            clearFeedback();
          }}
        >
          <option value="aasx">JSON (default)</option>
          <option value="aasx-json-3.1">JSON (AAS 3.1)</option>
          <option value="aasx-xml">XML (AAS 3.1)</option>
        </select>
      </div>
      <p className="export-scope" id="encoding-scope">
        {packageFormat === 'aasx'
          ? 'Verify checks the JSON-based AASX with the AAS 3.0 test engine.'
          : 'Verify and Export AASX check AAS 3.1 and reopen the package to compare the model and its files. Export JSON checks the model alone.'}
      </p>
      {singleLetterIdShorts > 0 && (
        <p className="export-scope" role="status">
          The source contains {singleLetterIdShorts} single-letter idShort {singleLetterIdShorts === 1 ? 'name' : 'names'}.
          AAS 3.1 requires at least two characters under AASd-002. Renaming a field can break references.
          {' '}{packageFormat === 'aasx'
            ? 'Use Verify to check the default JSON package if the receiver accepts AAS 3.0.'
            : 'Request a corrected template if these identifiers must remain in the model.'}
        </p>
      )}
      <p className="export-scope" id="export-scope">
        JSON and AASX include all loaded submodels and concept descriptions. AASX also includes
        their referenced files. Check the full package before sharing.
      </p>

      <div className="export-actions">
        <button
          type="button"
          className="btn btn-primary btn-export"
          aria-describedby="encoding-scope export-scope"
          onClick={() => handleExport('aasx', filename => onExportAasx(filename, packageFormat))}
          disabled={!!exporting || verifying}
        >
          {exporting === 'aasx' ? 'Exporting...' : 'Export AASX'}
        </button>

        <button
          type="button"
          className="btn btn-secondary btn-export"
          aria-describedby="encoding-scope export-scope"
          onClick={() =>
            handleExport('json', filename =>
              onExportJson(filename, packageFormat === 'aasx' ? 'json' : 'json-3.1')
            )
          }
          disabled={!!exporting || verifying}
        >
          {exporting === 'json' ? 'Exporting...' : 'Export JSON'}
        </button>

        <button
          type="button"
          className="btn btn-secondary btn-export"
          onClick={() => handleExport('pdf', onExportPdf)}
          disabled={!!exporting || verifying}
        >
          {exporting === 'pdf' ? 'Exporting...' : 'Export PDF'}
        </button>
      </div>

      <div className="export-utilities">
        <button
          type="button"
          className="btn btn-validate"
          onClick={() => {
            clearFeedback();
            void onValidate();
          }}
          disabled={validating || verifying || !!exporting}
        >
          {validating ? 'Validating...' : 'Validate'}
        </button>

        <button
          type="button"
          className="btn btn-verify"
          onClick={handleVerify}
          aria-describedby="encoding-scope"
          disabled={validating || verifying || !!exporting || conformanceChecking}
        >
          {verifying || conformanceChecking ? 'Verifying...' : 'Verify'}
        </button>

        <button
          type="button"
          className="btn btn-reset"
          onClick={() => {
            if (window.confirm('Are you sure you want to reset all fields?')) {
              clearFeedback();
              onReset();
            }
          }}
          disabled={!!exporting || verifying}
        >
          Reset Form
        </button>
      </div>

      {error && (
        <div className="export-error" role="alert">
          {error}
        </div>
      )}

      {validationResult && (
        <div
          className={`validation-result ${validationResult.valid ? 'valid' : 'invalid'}`}
        >
          {validationResult.valid ? (
            <p className="validation-success">✓ Form is valid</p>
          ) : (
            <>
              <p className="validation-failure">✗ Validation failed</p>
              {validationResult.errors.length > 0 && (
                <ul className="validation-errors">
                  {validationResult.errors.map((err, idx) => (
                    <li key={idx} className="validation-error">
                      {err}
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}

          {validationResult.warnings.length > 0 && (
            <ul className="validation-warnings">
              {validationResult.warnings.map((warn, idx) => (
                <li key={idx} className="validation-warning">
                  ⚠ {warn}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {(serverErrors.length > 0 || serverWarnings.length > 0) && (
        <div className="validation-result invalid">
          <p className="validation-failure">✗ Server-side validation failed</p>
          {serverErrors.length > 0 && (
            <ul className="validation-errors">
              {serverErrors.map((err, idx) => (
                <li key={idx} className="validation-error">
                  {err}
                </li>
              ))}
            </ul>
          )}
          {serverWarnings.length > 0 && (
            <ul className="validation-warnings">
              {serverWarnings.map((warn, idx) => (
                <li key={idx} className="validation-warning">
                  ⚠ {warn}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {conformanceResult &&
        (conformanceResult.format === packageFormat ||
          (packageFormat === 'aasx' && conformanceResult.format === 'json')) && (
        <div
          className={`validation-result ${
            conformanceResult.passed ? 'valid' : 'invalid'
          }`}
          role="status"
          aria-atomic="true"
        >
          <p
            className={
              conformanceResult.passed ? 'validation-success' : 'validation-failure'
            }
          >
            {conformanceResult.passed
              ? '✓ AAS conformance check passed'
              : '✗ AAS conformance check failed'}
          </p>
          <p className="validation-info">
            Engine: {conformanceResult.engine_version || 'unknown'} | Duration:{' '}
            {conformanceResult.duration_ms}ms
          </p>
          {advice.length > 0 && (
            <div className="validation-info">
              <strong>What to check for AAS 3.0</strong>
              {advice.map(message => <p key={message}>{message}</p>)}
            </div>
          )}
          {conformanceResult.errors.length > 0 && (
            <ul className="validation-errors">
              {conformanceResult.errors.map((issue, idx) => (
                <li key={`conformance-error-${idx}`} className="validation-error">
                  {issue.message}
                </li>
              ))}
            </ul>
          )}
          {conformanceResult.warnings.length > 0 && (
            <ul className="validation-warnings">
              {conformanceResult.warnings.map((issue, idx) => (
                <li key={`conformance-warning-${idx}`} className="validation-warning">
                  ⚠ {issue.message}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
};

export default ExportPanel;

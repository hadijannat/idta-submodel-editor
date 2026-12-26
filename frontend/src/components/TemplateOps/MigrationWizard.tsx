/**
 * MigrationWizard - Step-by-step flow for migrating recipes or form data.
 *
 * Steps:
 * 1. Select artifact (recipe from list or current form data)
 * 2. Select target version
 * 3. Preview migration mappings with confidence scores
 * 4. Review/override low-confidence mappings
 * 5. Apply migration
 */

import { useState, useCallback, useMemo, useEffect, useRef, useContext } from 'react';
import type {
  RecipeMigrationRequest,
  RecipeMigrationResult,
  FormDataMigrationRequest,
  FormDataMigrationResult,
  MappingMigrationItem,
} from '../../services/templateOpsApi';
import { migrateRecipe, migrateFormData } from '../../services/templateOpsApi';
import MappingTable from './MappingTable';
import MigrationDecisionPanel from './MigrationDecisionPanel';
import { heldPreview } from './migrationDecision';
import { PackageFilesContext } from '../../hooks/usePackageFiles';
import './TemplateOps.css';

type WizardStep = 'select-artifact' | 'select-target' | 'preview' | 'review' | 'complete';

interface MigrationWizardProps {
  templateName: string;
  templateVersion?: string | null;
  templateStatus?: 'published' | 'deprecated' | 'local';
  availableVersions?: Array<{ version: string; status: string }>;
  recipes?: Array<{ name: string; template: { name: string; version?: string | null } }>;
  currentFormData?: Record<string, unknown>;
  readCurrentFormData?: () => Record<string, unknown>;
  sourceSha256?: string | null;
  onMigrationComplete?: (
    result: RecipeMigrationResult | FormDataMigrationResult, snapshot?: string, signal?: AbortSignal
  ) => void | Promise<void>;
  onClose?: () => void;
}

export default function MigrationWizard({
  templateName,
  templateVersion,
  templateStatus = 'published',
  availableVersions = [],
  recipes = [],
  currentFormData,
  readCurrentFormData,
  sourceSha256,
  onMigrationComplete,
  onClose,
}: MigrationWizardProps) {
  const files = useContext(PackageFilesContext);
  const [step, setStep] = useState<WizardStep>('select-artifact');
  const [artifactType, setArtifactType] = useState<'recipe' | 'form_data' | null>(null);
  const [selectedRecipe, setSelectedRecipe] = useState<Record<string, unknown> | null>(null);
  const [targetVersion, setTargetVersion] = useState<string | null>(null);
  const [targetStatus, setTargetStatus] = useState<'published' | 'deprecated' | 'local'>(
    'published'
  );
  const [migrationResult, setMigrationResult] = useState<
    RecipeMigrationResult | FormDataMigrationResult | null
  >(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [acknowledged, setAcknowledged] = useState(false);
  const preview = useRef('');
  const pending = useRef<AbortController | null>(null);
  useEffect(() => () => pending.current?.abort(), [templateName, templateVersion, templateStatus]);

  // Filter recipes for current template
  const compatibleRecipes = useMemo(
    () => recipes.filter((r) => r.template.name === templateName),
    [recipes, templateName]
  );

  const handleSelectArtifact = useCallback(
    (type: 'recipe' | 'form_data', recipe?: Record<string, unknown>) => {
      setArtifactType(type);
      if (type === 'recipe' && recipe) {
        setSelectedRecipe(recipe);
      }
      setStep('select-target');
    },
    []
  );

  const handleSelectTarget = useCallback((version: string, status: string) => {
    setTargetVersion(version);
    setTargetStatus(status as 'published' | 'deprecated' | 'local');
    setStep('preview');
  }, []);

  const handleRunMigration = useCallback(async () => {
    if (!targetVersion) return;

    setLoading(true);
    setError(null);
    setAcknowledged(false);

    try {
      let result: RecipeMigrationResult | FormDataMigrationResult;

      if (artifactType === 'recipe' && selectedRecipe) {
        const request: RecipeMigrationRequest = {
          recipe: selectedRecipe,
          target_template: templateName,
          target_version: targetVersion,
          target_status: targetStatus,
          min_confidence: 0.5,
          preserve_transforms: true,
        };
        result = await migrateRecipe(request);
      } else if (artifactType === 'form_data' && currentFormData) {
        preview.current = JSON.stringify(readCurrentFormData?.() ?? currentFormData);
        const attachments = await files?.selectedParts();
        const request: FormDataMigrationRequest = {
          form_data: JSON.parse(preview.current),
          ...(attachments?.length ? { attachments } : {}),
          source_template: templateName,
          source_sha256: sourceSha256,
          source_version: templateVersion,
          source_status: templateStatus,
          target_template: templateName,
          target_version: targetVersion,
          target_status: targetStatus,
          min_confidence: 0.5,
        };
        result = await migrateFormData(request);
        if (result.can_apply && files) {
          const checkFiles = await files.verifyTransfer(result.verified_attachments ?? []);
          checkFiles();
        }
      } else {
        throw new Error('No artifact selected');
      }

      setMigrationResult(result);
      setStep('review');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Migration failed');
    } finally {
      setLoading(false);
    }
  }, [
    artifactType,
    selectedRecipe,
    currentFormData,
    readCurrentFormData,
    files,
    sourceSha256,
    templateName,
    templateVersion,
    templateStatus,
    targetVersion,
    targetStatus,
  ]);

  const draft = migrationResult && 'migrated_form_data' in migrationResult ? migrationResult : null;
  const verified = !!draft && !draft.review && templateStatus === targetStatus &&
    draft.can_apply === true && draft.target_verified === true &&
    draft.migration_coverage === 1 && draft.warnings.length === 0 &&
    !!draft.migrated_form_data?.elements && !!draft.source_sha256 && !!draft.target_sha256 &&
    draft.target_version === targetVersion && !!onMigrationComplete;
  const blocked = artifactType === 'form_data' && (!verified || !acknowledged);

  const scope = {
    template: templateName, sourceVersion: templateVersion ?? '', sourceStatus: templateStatus,
    targetVersion: targetVersion ?? '', targetStatus,
  };
  const hold = draft && sourceSha256 && sourceSha256 === draft.source_sha256
    ? heldPreview(scope, draft) : null;

  async function recheckHeldPreview(signal: AbortSignal) {
    const guard = () => {
      signal.throwIfAborted();
      if (JSON.stringify(readCurrentFormData?.() ?? currentFormData) !== preview.current) {
        throw new Error('The draft changed. Compute a new preview.');
      }
    };
    guard();
    const attachments = await files?.selectedParts();
    const checkFiles = files ? await files.verifyTransfer(attachments ?? []) : undefined;
    guard();
    checkFiles?.();
    const result = await migrateFormData({
      form_data: JSON.parse(preview.current),
      ...(attachments?.length ? { attachments } : {}),
      source_template: templateName,
      source_sha256: sourceSha256,
      source_version: templateVersion,
      source_status: templateStatus,
      target_template: templateName,
      target_version: targetVersion,
      target_status: targetStatus,
      min_confidence: 0.5,
    }, signal);
    guard();
    checkFiles?.();
    if (!hold || JSON.stringify(heldPreview(scope, result)) !== JSON.stringify(hold)) {
      throw new Error('The releases, attachments or findings changed. Compute a new preview.');
    }
  }

  const handleApplyMigration = async () => {
    if (!migrationResult || blocked || loading || pending.current) return;
    if (artifactType === 'form_data' && JSON.stringify(readCurrentFormData?.() ?? currentFormData) !== preview.current) {
      setError('The draft changed. Compute a new preview.');
      setAcknowledged(false);
      return;
    }
    const controller = new AbortController();
    pending.current = controller;
    setLoading(true);
    setError(null);
    try {
      if (draft) await onMigrationComplete?.(draft, preview.current, controller.signal);
      else await onMigrationComplete?.(migrationResult);
      if (!controller.signal.aborted) setStep('complete');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Applying migration failed.');
    } finally {
      pending.current = null;
      setLoading(false);
    }
  };

  function downloadReport() {
    if (!draft) return;
    const report = {
      template: templateName, source_version: templateVersion, target_version: targetVersion,
      source_sha256: draft.source_sha256, target_sha256: draft.target_sha256,
      coverage: draft.migration_coverage, target_verified: draft.target_verified === true,
      source_status: templateStatus, target_status: targetStatus,
      ...(hold ? { review_sha256: hold.previewSha256, selected_file_sha256s: hold.selectedFileSha256s } : {}),
      updates_template_id: !!draft.updated_template_id,
      attachment_hashes: (draft.verified_attachments ?? []).map(({ sha256 }) => sha256),
      can_apply: draft.can_apply === true, warnings: draft.warnings,
      paths: draft.value_migrations.map(({ original_path, migrated_path, match_reason }) => ({
        original_path, migrated_path, match_reason,
      })),
    };
    const blob = new Blob([JSON.stringify(report, null, 2)], { type: 'application/json' });
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = 'migration-report.json';
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  }

  const handleBack = useCallback(() => {
    setError(null);
    switch (step) {
      case 'select-target':
        setStep('select-artifact');
        break;
      case 'preview':
        setStep('select-target');
        break;
      case 'review':
        setStep('preview');
        break;
      default:
        break;
    }
  }, [step]);

  const versions = availableVersions.filter(v =>
    v.status === templateStatus || artifactType === 'form_data'
  );

  const renderStepIndicator = () => {
    const steps = [
      { key: 'select-artifact', label: '1. Select' },
      { key: 'select-target', label: '2. Target' },
      { key: 'preview', label: '3. Preview' },
      { key: 'review', label: '4. Review' },
      { key: 'complete', label: '5. Done' },
    ];

    const currentIndex = steps.findIndex((s) => s.key === step);

    return (
      <div className="wizard-steps">
        {steps.map((s, index) => (
          <div
            key={s.key}
            className={`wizard-step ${
              index < currentIndex
                ? 'wizard-step--completed'
                : index === currentIndex
                  ? 'wizard-step--active'
                  : ''
            }`}
          >
            <span className="wizard-step__label">{s.label}</span>
          </div>
        ))}
      </div>
    );
  };

  return (
    <div className="migration-wizard">
      <div className="migration-wizard__header">
        <h3>Migration Wizard</h3>
        {onClose && (
          <button type="button" className="btn btn--icon" onClick={onClose} aria-label="Close">
            ✕
          </button>
        )}
      </div>

      {renderStepIndicator()}

      <div className="migration-wizard__content">
        {error && (
          <div className="migration-wizard__error">
            <p>{error}</p>
            <button type="button" className="btn btn--secondary" onClick={() => setError(null)}>
              Dismiss
            </button>
          </div>
        )}

        {step === 'select-artifact' && (
          <div className="wizard-step-content">
            <h4>Select what to migrate</h4>
            <div className="artifact-options">
              {currentFormData && (
                <button
                  type="button"
                  className="artifact-option"
                  onClick={() => handleSelectArtifact('form_data')}
                >
                  <span className="artifact-option__icon">📄</span>
                  <span className="artifact-option__title">Current Form Data</span>
                  <span className="artifact-option__desc">
                    Migrate the values you&apos;ve entered to the new template version
                  </span>
                </button>
              )}

              {compatibleRecipes.length > 0 && (
                <div className="artifact-option-group">
                  <h5>Saved Recipes</h5>
                  {compatibleRecipes.map((recipe) => (
                    <button
                      type="button"
                      key={recipe.name}
                      className="artifact-option artifact-option--recipe"
                      onClick={() =>
                        handleSelectArtifact('recipe', recipe as unknown as Record<string, unknown>)
                      }
                    >
                      <span className="artifact-option__icon">📋</span>
                      <span className="artifact-option__title">{recipe.name}</span>
                      <span className="artifact-option__desc">
                        Version: {recipe.template.version || 'Latest'}
                      </span>
                    </button>
                  ))}
                </div>
              )}

              {!currentFormData && compatibleRecipes.length === 0 && (
                <p className="no-artifacts">
                  No form data or recipes available for migration.
                </p>
              )}
            </div>
          </div>
        )}

        {step === 'select-target' && (
          <div className="wizard-step-content">
            <h4>Select target version</h4>
            <p className="wizard-step-content__hint">
              Current: {templateName} {templateVersion ? `v${templateVersion}` : '(latest)'}
            </p>
            <div className="version-options">
              {versions.map((v) => (
                <button
                  type="button"
                  key={v.status + v.version}
                  className={`version-option ${v.version === templateVersion && v.status === templateStatus ? 'version-option--current' : ''}`}
                  onClick={() => handleSelectTarget(v.version, v.status)}
                  disabled={v.version === templateVersion && v.status === templateStatus}
                >
                  <span className="version-option__version">v{v.version}</span>
                  <span className="version-option__status">
                    {v.status}{v.status !== templateStatus && ' · review only'}
                  </span>
                  {v.version === templateVersion && v.status === templateStatus && (
                    <span className="version-option__current-tag">Current</span>
                  )}
                </button>
              ))}
              {versions.length === 0 && (
                <p className="no-versions">No other versions available for this template.</p>
              )}
            </div>
          </div>
        )}

        {step === 'preview' && (
          <div className="wizard-step-content">
            <h4>Preview Migration</h4>
            <p className="wizard-step-content__hint">
              Migrating {artifactType === 'recipe' ? 'recipe' : 'form data'} from v
              {templateVersion || 'latest'} to v{targetVersion}
            </p>
            {artifactType === 'form_data' && !!files?.files.length && (
              <p>Computing the preview sends {files.files.length} selected attachment(s) to this
                editor service for verification. The browser keeps file contents out of saved revisions.</p>
            )}
            {loading ? (
              <div className="wizard-loading">
                <div className="wizard-loading__spinner" />
                <p>Computing migration mappings...</p>
              </div>
            ) : (
              <div className="preview-actions">
                <button
                  type="button"
                  className="btn btn--primary"
                  onClick={handleRunMigration}
                  disabled={loading}
                >
                  Compute Migration
                </button>
              </div>
            )}
          </div>
        )}

        {step === 'review' && migrationResult && (
          <div className="wizard-step-content">
            <h4>Review Migration</h4>

            <div className="migration-summary">
              <div className="migration-summary__stat">
                <span className="migration-summary__label">{draft ? 'Matched paths' : 'Coverage'}</span>
                <span className="migration-summary__value">
                  {Math.round(migrationResult.migration_coverage * 100)}%
                </span>
              </div>
              {'breaking_changes' in migrationResult &&
                migrationResult.breaking_changes.length > 0 && (
                  <div className="migration-summary__stat migration-summary__stat--warning">
                    <span className="migration-summary__label">Breaking Changes</span>
                    <span className="migration-summary__value">
                      {migrationResult.breaking_changes.length}
                    </span>
                  </div>
                )}
            </div>

            {draft && (
              <div className="migration-check">
                {verified ? (
                  <>
                    <p role="status">The exported AASX reopened with the submitted values.</p>
                    {!!draft.verified_attachments?.length && (
                      <p>Verified attachments · {draft.verified_attachments.length}. They stay selected
                        during this switch. Keep the originals for a later session.</p>
                    )}
                    {draft.updated_template_id && (
                      <p>The inherited Template ID will change to <code>{draft.updated_template_id}</code>.
                        The instance ID stays the same.</p>
                    )}
                    <label>
                      <input type="checkbox" checked={acknowledged}
                        onChange={(event) => setAcknowledged(event.target.checked)} />
                      Save both revisions in this browser and switch to v{targetVersion}.
                      Saved copies stay here until removed.
                    </label>
                  </>
                ) : (
                  <p role="alert">Preview only. The draft stays on the current release until
                    every path and the exported package have been verified.</p>
                )}
                <button type="button" className="btn btn--secondary" onClick={downloadReport}>
                  Download migration report
                </button>
              </div>
            )}

            {'mapping_migrations' in migrationResult && (
              <MappingTable
                mappings={migrationResult.mapping_migrations as MappingMigrationItem[]}
                readonly
              />
            )}

            {hold && (
              <MigrationDecisionPanel key={hold.previewSha256} preview={hold}
                warnings={migrationResult.warnings} recheck={recheckHeldPreview} />
            )}

            {!hold && migrationResult.warnings.length > 0 && (
              <div className="migration-warnings">
                <h5>Warnings</h5>
                <ul>
                  {migrationResult.warnings.map((warning, i) => (
                    <li key={i}>{warning}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        {step === 'complete' && (
          <div className="wizard-step-content wizard-step-content--complete">
            <div className="complete-icon">✓</div>
            <h4>Migration Complete</h4>
            <p>
              Your {artifactType === 'recipe' ? 'recipe' : 'form data'} has been migrated to v
              {targetVersion}.
            </p>
          </div>
        )}
      </div>

      <div className="migration-wizard__footer">
        {step !== 'select-artifact' && step !== 'complete' && (
          <button type="button" className="btn btn--secondary" onClick={handleBack} disabled={loading}>
            Back
          </button>
        )}
        {step === 'review' && (
          <button type="button" className="btn btn--primary" onClick={handleApplyMigration} disabled={blocked || loading}>
            Apply Migration
          </button>
        )}
        {step === 'complete' && onClose && (
          <button type="button" className="btn btn--primary" onClick={onClose}>
            Done
          </button>
        )}
      </div>
    </div>
  );
}

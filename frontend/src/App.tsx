// Copyright (c) 2024-2025 Hadi Jannatabadi <h.jannatabadi@iat.rwth-aachen.de>
// SPDX-License-Identifier: MPL-2.0
/**
 * Main application component for the IDTA Submodel Editor.
 */

import { useEffect, useState, useCallback, useMemo, Suspense } from 'react';
import { FormProvider, useWatch } from 'react-hook-form';
import { useDraftRevisions } from './hooks/useDraftRevisions';
import type { SpecificationNote, TemplateInfo, SubmodelUISchema } from './types/ui-schema';
import type { SubmodelFormData } from './types/aas-elements';
import { MTP_PART, PackageFilesContext } from './hooks/usePackageFiles';
import { reviewedDefinitions } from './utils/reviewedDefinitions';
import { ConceptReview } from './components/ConceptReview';
import { ClassicRecovery } from './components/ClassicRecovery';
import { PackageFilesPanel } from './components/PackageFiles';
import { SharedMtpReview } from './components/SharedMtpReview';
import { useSubmodelForm } from './hooks/useSubmodelForm';
import { useTemplateSelection } from './hooks/useTemplateSelection';
import { useDataspaceSwitch } from './hooks/useDataspaceSwitch';
import TemplateSelector from './components/TemplateSelector';
import VersionPicker from './components/TemplateSelector/VersionPicker';
import AASRenderer from './components/AASRenderer';
import { AlternativeSummary } from './components/AASRenderer/AlternativeSummary';
import ExportPanel from './components/ExportPanel';
import PCFPanel from './components/PCFPanel';
import { isPCFTemplate } from './components/PCFPanel/pcfUtils';
import { PassportView } from './components/PassportMode';
import { MnestixBrowser } from './components/MnestixBrowser';
import {
  getPublicSettings,
  getSpecificationNotes,
  templateDocumentUrl,
  type PublicSettings,
} from './services/api';
import { FormOptionsContext } from './components/AASRenderer/FormOptionsContext';
import { findExampleFields } from './utils/exampleValues';
import { computeCompletion } from './utils/completion';
import { useTools } from './tools/hooks/useTools';
import { getToolLaunchBlocker, toolRegistry } from './tools';
import { adjacentStep, canOpenStep, openStepIds } from './tools/wizardNavigation';
import type { ToolComponentProps } from './tools/types';
import './App.css';

/**
 * Main application component.
 *
 * Orchestrates the template selection, form rendering, and export flow.
 */
function App() {
  const selection = useTemplateSelection();
  const { selectedTemplate, selectedVersion, templateStatus, selectTemplate } = selection;
  const [wizardStep, setWizardStep] = useState(1);
  const [showAASBrowser, setShowAASBrowser] = useState(false);
  const [publicSettings, setPublicSettings] = useState<PublicSettings | null>(null);
  const [showSemantic, setShowSemantic] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem('idta-editor:show-semantic') === 'true';
    } catch {
      return false;
    }
  });
  const [specNotes, setSpecNotes] = useState<Record<string, SpecificationNote>>({});
  const [specNotesState, setSpecNotesState] = useState<
    'idle' | 'loading' | 'ready' | 'unavailable'
  >('idle');

  // Load tool registry
  const {
    wizardSteps,
    isToolEnabled,
    utilityTools,
    refresh: refreshTools,
    loading: toolsLoading,
  } = useTools();
  const [activeUtilityTool, setActiveUtilityTool] = useState<string | null>(null);
  const dataspaceSwitch = useDataspaceSwitch(refreshTools);
  const activeUtilityToolTitleId = activeUtilityTool
    ? `utility-tool-title-${activeUtilityTool}`
    : undefined;

  // Load public settings on mount
  useEffect(() => {
    getPublicSettings()
      .then(setPublicSettings)
      .catch((err) => console.error('Failed to load public settings:', err));
  }, []);

  const {
    schema,
    templateExport,
    form,
    loading,
    error,
    validating,
    validationResult,
    loadSchema,
    validate,
    exportAasx,
    packageFiles,
    draftInfo, saveDraft, recoverDraft, dismissDraft, downloadDraft,
    exportJson,
    exportPdf,
    verifyExport,
    conformanceChecking,
    conformanceResult,
    resetForm,
    activateRevision,
  } = useSubmodelForm({
    templateName: selectedTemplate?.name,
    templateStatus,
    templateVersion: selectedVersion,
    allowUnindexedVersion: selection.allowUnindexedVersion,
  });

  const { selectVersion } = selection;
  const openRevision = useCallback((target: SubmodelUISchema, data: SubmodelFormData) => {
    activateRevision(target, data);
    selectVersion(target.template?.version ?? null);
    setActiveUtilityTool(null);
  }, [activateRevision, selectVersion]);
  const history = useDraftRevisions(form, schema, openRevision, packageFiles);

  const watchedValues = useWatch({ control: form.control }) as
    | SubmodelFormData
    | undefined;

  const completion = useMemo(
    () => computeCompletion(schema, watchedValues),
    [schema, watchedValues]
  );

  const exampleFields = useMemo(
    () => findExampleFields(schema, watchedValues),
    [schema, watchedValues]
  );

  const clearExampleValues = useCallback(() => {
    for (const field of findExampleFields(schema, form.getValues())) {
      form.setValue(field.path as never, field.emptyValue as never, {
        shouldDirty: true,
        shouldValidate: false,
      });
    }
  }, [schema, form]);

  const toggleSemantic = useCallback(() => {
    setShowSemantic((current) => !current);
  }, []);

  useEffect(() => {
    try {
      window.localStorage.setItem('idta-editor:show-semantic', String(showSemantic));
    } catch {
      // Preference is not persisted when storage is unavailable.
    }
  }, [showSemantic]);

  const templateSource = schema?.template ?? null;
  const configurationTitle = templateExport ? 'Configure Template' : 'Configure Instance';
  const hasSpecification = Boolean(templateSource?.documents?.specification);
  const specificationUrl =
    selectedTemplate && hasSpecification
      ? templateDocumentUrl(
          selectedTemplate.name,
          'specification',
          templateStatus,
          selectedVersion
        )
      : null;

  const templateFile =
    selectedTemplate && templateSource
      ? templateDocumentUrl(selectedTemplate.name, 'aasx', templateStatus, selectedVersion)
      : null;

  // Requirements stated in the specification PDF are loaded in the
  // background: extracting them can take a few seconds the first time.
  const specTemplateName = selectedTemplate?.name;
  useEffect(() => {
    setSpecNotes({});
    if (!specTemplateName || !hasSpecification) {
      setSpecNotesState(specTemplateName ? 'unavailable' : 'idle');
      return;
    }
    let active = true;
    setSpecNotesState('loading');
    getSpecificationNotes(
      specTemplateName,
      templateStatus,
      selectedVersion
    )
      .then((result) => {
        if (!active) return;
        setSpecNotes(result.notes ?? {});
        setSpecNotesState(result.available ? 'ready' : 'unavailable');
      })
      .catch(() => {
        if (active) setSpecNotesState('unavailable');
      });
    return () => {
      active = false;
    };
  }, [specTemplateName, hasSpecification, templateStatus, selectedVersion]);

  const formOptions = useMemo(
    () => ({ showSemantic, specNotes, specificationUrl, templateFile }),
    [showSemantic, specNotes, specificationUrl, templateFile]
  );

  const requiredRemaining = Math.max(completion.required - completion.completed, 0);
  const completionPercent = completion.required
    ? Math.round((completion.completed / completion.required) * 100)
    : 100;

  const visibleUtilityTools = useMemo(
    () =>
      utilityTools.filter((tool) => {
        if (tool.metadata.id === 'pcf-tools') {
          return !!schema && isPCFTemplate(schema);
        }
        return true;
      }),
    [schema, utilityTools]
  );

  const handleTemplateSelect = useCallback((template: TemplateInfo, version?: string) => {
    selectTemplate(template, version);
    setWizardStep(2);
  }, [selectTemplate]);

  const canConfigure = !!selectedTemplate;
  const canEdit = !!schema && !loading && !error;
  const conceptsReady = reviewedDefinitions(schema?.conceptChoices, watchedValues?.metadata?.conceptSelections);
  const proposedLists = Object.entries(schema?.textListProposals ?? {});
  const acceptedLists = Boolean(schema?.templateSha256)
    && watchedValues?.metadata?.acceptTextListsFor === schema?.templateSha256;
  const reviewed = conceptsReady && (!proposedLists.length || acceptedLists);
  const openSteps = useMemo(() => openStepIds(wizardSteps), [wizardSteps]);
  const progress = useMemo(
    () => ({ template: canConfigure, schema: canEdit && reviewed }),
    [canConfigure, canEdit, reviewed]
  );

  const getNextStepId = useCallback(
    (stepId: number) => adjacentStep(openSteps, stepId, 'next'),
    [openSteps]
  );

  const getPreviousStepId = useCallback(
    (stepId: number) => adjacentStep(openSteps, stepId, 'previous'),
    [openSteps]
  );

  const handleStepChange = useCallback(
    (step: number) => {
      if (canOpenStep(step, openSteps, progress)) setWizardStep(step);
    },
    [openSteps, progress]
  );

  useEffect(() => {
    if (!selectedTemplate) {
      setWizardStep(1);
    }
  }, [selectedTemplate]);

  useEffect(() => {
    if (!canEdit && activeUtilityTool) {
      setActiveUtilityTool(null);
    }
  }, [activeUtilityTool, canEdit]);

  useEffect(() => {
    if (
      activeUtilityTool &&
      !visibleUtilityTools.some((tool) => tool.metadata.id === activeUtilityTool)
    ) {
      setActiveUtilityTool(null);
    }
  }, [activeUtilityTool, visibleUtilityTools]);

  useEffect(() => {
    if (!activeUtilityTool) return;

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setActiveUtilityTool(null);
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [activeUtilityTool]);

  // Build tool component props
  const toolProps: ToolComponentProps = useMemo(
    () => ({
      templateName: selectedTemplate?.name ?? '',
      templateStatus,
      templateVersion: selectedVersion,
      form,
      schema,
      onComplete: () => handleStepChange(getNextStepId(wizardStep)),
      onNavigate: handleStepChange,
      onApplyMigration: history.apply,
    }),
    [
      history.apply,
      selectedTemplate,
      templateStatus,
      selectedVersion,
      form,
      schema,
      wizardStep,
      handleStepChange,
      getNextStepId,
    ]
  );

  /**
   * Render a tool step using the registry.
   */
  const renderToolStep = (toolId: string) => {
    const backStep = getPreviousStepId(wizardStep);
    const nextStep = getNextStepId(wizardStep);
    const tool = toolRegistry.getTool(toolId);

    if (!tool) {
      return (
        <div className="wizard-panel">
          <div className="app-error" role="alert">
            <h2>Tool Not Available</h2>
            <p>The tool "{toolId}" is not available.</p>
          </div>
          <div className="wizard-actions">
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => handleStepChange(backStep)}
            >
              Back
            </button>
          </div>
        </div>
      );
    }

    const launchBlocker = getToolLaunchBlocker(tool);
    if (launchBlocker) {
      return (
        <div className="wizard-panel">
          <div className="app-welcome">
            <h2>{tool.metadata.name} is unavailable</h2>
            <p>{tool.metadata.description}</p>
            <p className="wizard-step-disabled-reason">{launchBlocker}</p>
          </div>
          <div className="wizard-actions">
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => handleStepChange(backStep)}
            >
              Back
            </button>
            {nextStep !== wizardStep && (
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => handleStepChange(nextStep)}
              >
                Skip
              </button>
            )}
          </div>
        </div>
      );
    }

    const ToolComponent = tool.component;

    return (
      <div className="wizard-panel">
        <Suspense
          fallback={
            <div className="app-loading">
              <span className="spinner" />
              <p>Loading {tool.metadata.name}...</p>
            </div>
          }
        >
          <ToolComponent {...toolProps} />
        </Suspense>

        <div className="wizard-actions">
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => handleStepChange(backStep)}
          >
            Back
          </button>
          {nextStep !== wizardStep && (
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => handleStepChange(nextStep)}
            >
              Continue
            </button>
          )}
        </div>
      </div>
    );
  };

  const renderStepContent = () => {
    if (wizardStep === 1) {
      return (
        <div className="wizard-panel">
          <div className="wizard-panel-header">
            <h2>Choose Template</h2>
            <p>Select an official IDTA submodel template to get started.</p>
          </div>
          <TemplateSelector
            onSelect={handleTemplateSelect}
            selectedTemplate={selectedTemplate}
          />
          <div className="wizard-actions">
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => handleStepChange(2)}
              disabled={!selectedTemplate}
            >
              Continue to configuration
            </button>
          </div>
        </div>
      );
    }

    if (!selectedTemplate) {
      return (
        <div className="app-welcome">
          <h2>Choose a template to continue</h2>
          <p>Select a template in step 1 to unlock configuration and editing.</p>
        </div>
      );
    }

    if (loading) {
      return (
        <div className="app-loading">
          <span className="spinner" />
          <p>Loading template schema...</p>
        </div>
      );
    }

    if (error) {
      return (
        <div className="app-error" role="alert">
          <h2>Error Loading Template</h2>
          <p>{error}</p>
          <button
            type="button"
            onClick={() =>
              loadSchema(
                selectedTemplate.name,
                templateStatus,
                selectedVersion ?? null
              )
            }
          >
            Retry
          </button>
        </div>
      );
    }

    if (!schema) {
      return null;
    }

    const packageNotices = schema.readWarnings?.length ? (
      <div className="template-read-warnings" role="alert">
        <strong>Check the source package before sharing</strong>
        <ul>
          {schema.readWarnings.map((warning) => (
            <li key={warning}>{warning}</li>
          ))}
        </ul>
      </div>
    ) : null;

    if (wizardStep === 2) {
      return (
        <div className="wizard-panel">
          <div className="wizard-panel-header">
            <h2>{configurationTitle}</h2>
            <p>{templateExport
              ? 'Review the source identifiers and values before exporting this template.'
              : 'Review identifiers and choose the template version you want to instantiate.'}</p>
          </div>

          {packageNotices}

          <div className="wizard-card">
            <div className="template-summary">
              <div>
                <p className="template-summary-title">
                  {selectedTemplate.title || selectedTemplate.name}
                </p>
                <p className="template-summary-subtitle">{selectedTemplate.name}</p>
              </div>
              <div className="template-summary-meta">
                {selectedTemplate.idta_number && (
                  <span className="template-idta-number">
                    IDTA {selectedTemplate.idta_number}
                  </span>
                )}
                {selectedTemplate.status === 'deprecated' && (
                  <span className="template-status template-status-deprecated">
                    Deprecated
                  </span>
                )}
              </div>
            </div>

            <VersionPicker
              versions={selection.versions}
              selected={selectedVersion}
              latest={templateSource?.latestVersion}
              onChange={selection.selectVersion}
              onRetry={selection.retryVersions}
            />

            {templateSource && (
              <dl className="template-source">
                <div>
                  <dt>Release in use</dt>
                  <dd>
                    <span className="template-version">v{templateSource.version}</span>
                    {templateSource.isLatest === false && (
                      <span className="template-source-warning">
                        A newer release (v{templateSource.latestVersion}) is available.
                      </span>
                    )}
                  </dd>
                </div>
                {templateSource.documents?.aasx && (
                  <div>
                    <dt>Template file</dt>
                    <dd>{templateSource.documents.aasx.name}</dd>
                  </div>
                )}
                <div>
                  <dt>Specification</dt>
                  <dd>
                    {specificationUrl ? (
                      <a href={specificationUrl} target="_blank" rel="noopener noreferrer">
                        {templateSource.documents?.specification?.name ?? 'Open PDF'}
                      </a>
                    ) : (
                      'No specification PDF published for this release'
                    )}
                  </dd>
                </div>
                {templateSource.stale && (
                  <div>
                    <dt>Note</dt>
                    <dd className="template-source-warning">
                      The template repository could not be reached; showing the last
                      known template list.
                    </dd>
                  </div>
                )}
              </dl>
            )}
          </div>

          <div className="wizard-card">
            {schema?.incompleteSource && (
              <p className="app-error" role="alert">
                The reader could not keep every element, name or concept definition. You can inspect this form.
                Repair the source before exporting a product.
              </p>
            )}
            {proposedLists.length > 0 && (
              <section className="instance-guide" aria-labelledby="text-lists">
                <h3 id="text-lists">Check missing list types</h3>
                <p>
                  These empty lists declare Property rows with no value type.
                  Classic can use text (xs:string) for all of them. If any row
                  needs another type, correct the source package before continuing.
                </p>
                <ul>
                  {proposedLists.map(([name, count]) => <li key={name}>{name} · {count}</li>)}
                </ul>
                <label>
                  <input type="checkbox" checked={acceptedLists}
                    onChange={(event) => form.setValue(
                      'metadata.acceptTextListsFor',
                      event.target.checked ? schema?.templateSha256 : undefined,
                      { shouldDirty: true }
                    )} />
                  I have confirmed that all listed values should be text in this version.
                </label>
              </section>
            )}
            {(Boolean(schema?.conceptChoices?.length) || !conceptsReady) && (
              <ConceptReview
                choices={schema?.conceptChoices ?? []}
                elements={schema?.elements}
                templateSha256={schema?.templateSha256}
              />
            )}
            <h3>{templateExport ? 'Template metadata' : 'Instance metadata'}</h3>
            {schema?.instanceIdentity && (
              <>
                <p className="instance-guide">
                  Use a separate identifier for each shell, asset and submodel. Review the
                  proposed IDs before sharing. They stay with this draft and are renewed on reset.
                </p>
                <div className="metadata-grid instance-identity">
                  <label className="form-field">
                    <span>AAS identifier</span>
                    <input type="text" required maxLength={2048} {...form.register('metadata.aasId')} />
                  </label>
                  <label className="form-field">
                    <span>Global asset identifier</span>
                    <input type="text" required maxLength={2048} {...form.register('metadata.globalAssetId')} />
                  </label>
                  <label className="form-field">
                    <span>Asset kind</span>
                    <select {...form.register('metadata.assetKind')}>
                      <option value="Instance">Instance</option>
                      <option value="Type">Type</option>
                      <option value="Role">Role (AAS 3.1)</option>
                      <option value="NotApplicable">Not applicable</option>
                    </select>
                  </label>
                </div>
                {Boolean(schema.aas?.assetInformation?.specificAssetIds?.length) && (
                  <div className="instance-guide">
                    <strong>These additional asset IDs will be kept</strong>
                    <ul>
                      {schema.aas?.assetInformation?.specificAssetIds?.map((id, i) => (
                        <li key={i}>{id.name} · {id.value}</li>
                      ))}
                    </ul>
                    <label>
                      <input type="checkbox" {...form.register('metadata.confirmSpecificAssetIds')} />
                      I have checked that these IDs belong to this asset.
                    </label>
                  </div>
                )}
              </>
            )}
            <div className="metadata-grid">
              <label className="form-field">
                <span>idShort</span>
                <input
                  type="text"
                  placeholder="Short identifier"
                  {...form.register('metadata.idShort')}
                />
              </label>
              <label className="form-field">
                <span>Submodel ID</span>
                <input
                  type="text"
                  placeholder="urn:..."
                  {...form.register('metadata.submodelId')}
                />
                <small>
                  {templateExport
                    ? 'Keep the source ID for this template. For an approved copy, enter a unique ID from your own namespace. Check the ID when reopening a saved draft.'
                    : 'Identifier of this instance. Replace the generated one with an ID from your own namespace if you have one.'}
                </small>
              </label>
              <label className="form-field">
                <span>Version</span>
                <input
                  type="text"
                  placeholder="1"
                  {...form.register('metadata.administration.version')}
                />
              </label>
              <label className="form-field">
                <span>Revision</span>
                <input
                  type="text"
                  placeholder="0"
                  {...form.register('metadata.administration.revision')}
                />
              </label>
              <label className="form-field">
                <span>Template ID</span>
                <input
                  type="text"
                  placeholder="template-id"
                  {...form.register('metadata.administration.templateId')}
                />
                <small>
                  {templateExport
                    ? 'The template this one is based on, if specified. Leave blank to keep the source setting.'
                    : 'The template this instance was created from. Copied into Administration.templateId on export.'}
                </small>
              </label>
            </div>
          </div>

          <div className="wizard-actions">
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => handleStepChange(1)}
            >
              Back to templates
            </button>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => handleStepChange(getNextStepId(2))}
              disabled={!schema || !reviewed}
            >
              Continue
            </button>
          </div>
        </div>
      );
    }

    // Step 5: Fill Required Fields (hardcoded - contains form editor)
    if (wizardStep === 5) {
      const metadataIdShort =
        watchedValues?.metadata &&
        typeof watchedValues.metadata === 'object' &&
        watchedValues.metadata !== null
          ? (watchedValues.metadata as Record<string, unknown>).idShort
          : undefined;
      const headerIdShort =
        typeof metadataIdShort === 'string' && metadataIdShort
          ? metadataIdShort
          : schema.idShort;
      const headerTemplateName = schema.templateName || selectedTemplate.name;

      return (
        <div className="wizard-panel">
          <div className="submodel-header">
            <h2>{headerIdShort}</h2>
            <p className="submodel-template-id">
              Template: <span>{templateSource?.title || headerTemplateName}</span>
              {templateSource?.idtaNumber && (
                <span className="template-idta-number">IDTA {templateSource.idtaNumber}</span>
              )}
              {templateSource?.version && (
                <span className="template-version">v{templateSource.version}</span>
              )}
              {specificationUrl && (
                <a
                  className="submodel-spec-link"
                  href={specificationUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  Specification (PDF)
                </a>
              )}
            </p>
            {selectedTemplate.status === 'deprecated' && (
              <p className="submodel-template-status">
                <span className="template-status template-status-deprecated">
                  Deprecated
                </span>
              </p>
            )}
            {schema.semanticId && (
              <p className="submodel-semantic-id">
                Semantic ID: {schema.semanticId}
              </p>
            )}
            {schema.description?.en && (
              <p className="submodel-description">{schema.description.en}</p>
            )}
          </div>

          {packageNotices}

          <div className="form-toolbar">
            <div className="form-toolbar-info">
              <span>
                <strong>{completion.completed}</strong> of {completion.required} required
                fields filled
              </span>
              {specNotesState === 'loading' && (
                <span className="form-toolbar-muted">Reading specification PDF…</span>
              )}
              {specNotesState === 'ready' && Object.keys(specNotes).length > 0 && (
                <span className="form-toolbar-muted">
                  Guidance from the specification PDF added to{' '}
                  {Object.keys(specNotes).length} fields
                </span>
              )}
            </div>
            <label className="form-toolbar-toggle">
              <input type="checkbox" checked={showSemantic} onChange={toggleSemantic} />
              Show semantic IDs
            </label>
          </div>

          {exampleFields.length > 0 && (
            <div className="example-banner" role="status">
              <div>
                <strong>
                  {exampleFields.length} field{exampleFields.length === 1 ? '' : 's'} still
                  contain example values from the template.
                </strong>{' '}
                They illustrate the expected format and are not data about your product.
                Replace them, or clear them all and start from an empty form.
              </div>
              <button type="button" className="btn btn-secondary" onClick={clearExampleValues}>
                Clear example values
              </button>
            </div>
          )}

          <PassportView schema={schema} formData={watchedValues}>
            <div className="submodel-elements">
              <AlternativeSummary path="elements" siblings={schema.elements} />
              {schema.elements.map((element) => (
                <AASRenderer
                  key={element.idShort}
                  schema={element}
                  path={`elements.${element.idShort}`}
                  depth={0}
                />
              ))}
            </div>

            {isPCFTemplate(schema) &&
              import.meta.env.VITE_PCF_TOOLS_ENABLED !== 'false' && (
              <div className="pcf-panel-container">
                <h3>PCF Tools</h3>
                <p className="pcf-panel-description">
                  Carbon Footprint Calculator & Validator for IDTA 02023 compliance.
                </p>
                <PCFPanel schema={schema} form={form} />
              </div>
            )}
          </PassportView>

          <div className="wizard-actions">
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => handleStepChange(getPreviousStepId(5))}
            >
              Back
            </button>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => handleStepChange(getNextStepId(5))}
            >
              Continue
            </button>
          </div>
        </div>
      );
    }

    // Step 6: Review & Export (hardcoded - contains validation UI)
    if (wizardStep === 6) {
      const nextAfterReview = getNextStepId(6);

      return (
        <div className="wizard-panel">
          <div className="wizard-panel-header">
            <h2>Review & Export</h2>
          <p>Validate required fields and export when ready.</p>
        </div>

        {packageNotices}

        <div className="wizard-card review-summary">
          <div className="review-summary-item">
            <h4>Completeness</h4>
            <p>
              {completion.completed}/{completion.required} required fields completed
            </p>
            <p>{requiredRemaining} required fields remaining</p>
          </div>
          <div className="review-summary-item">
            <h4>Validation</h4>
            <p>
              {!validationResult
                ? 'Run validation to check for errors'
                : validationResult.valid
                  ? validationResult.warnings.length > 0
                    ? `No blocking errors, ${validationResult.warnings.length} warning${
                        validationResult.warnings.length === 1 ? '' : 's'
                      } to review`
                    : 'No blocking errors'
                  : `${validationResult.errors.length} blocking error${
                      validationResult.errors.length === 1 ? '' : 's'
                    } must be fixed before export`}
            </p>
            <div className="review-summary-actions">
              <button
                type="button"
                className="btn btn-secondary"
                onClick={validate}
                disabled={validating}
              >
                {validating ? 'Validating...' : 'Run validation'}
              </button>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={resetForm}
              >
                Reset form
              </button>
            </div>
          </div>
          <div className="review-summary-item">
            <h4>Issues</h4>
            {!validationResult ? (
              <p>Run validation to see any blocking errors or warnings.</p>
            ) : validationResult.errors.length === 0 &&
              validationResult.warnings.length === 0 ? (
              <p>No issues detected.</p>
            ) : (
              <div className="issue-list">
                {validationResult.errors.map((issue) => (
                  <div key={`error-${issue}`} className="issue-item">
                    <span className="issue-badge issue-badge-error">Error</span>
                    <span>{issue}</span>
                  </div>
                ))}
                {validationResult.warnings.map((issue) => (
                  <div key={`warning-${issue}`} className="issue-item">
                    <span className="issue-badge issue-badge-warning">Warning</span>
                    <span>{issue}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
          {exampleFields.length > 0 && (
            <div className="review-summary-item">
              <h4>Example values</h4>
              <p>
                {exampleFields.length} field{exampleFields.length === 1 ? '' : 's'} still
                contain example values from the template (
                {Array.from(new Set(exampleFields.map((field) => field.idShort)))
                  .slice(0, 6)
                  .join(', ')}
                {new Set(exampleFields.map((field) => field.idShort)).size > 6 ? ', …' : ''}).
                Check them before exporting.
              </p>
              <div className="review-summary-actions">
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={clearExampleValues}
                >
                  Clear example values
                </button>
              </div>
            </div>
          )}
          <div className="review-summary-item">
            <h4>Export readiness</h4>
            <p>Export actions are available in the panel on the right.</p>
          </div>
        </div>

          <div className="wizard-actions">
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => handleStepChange(getPreviousStepId(6))}
            >
              Back to fields
            </button>
            {nextAfterReview !== 6 && (
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => handleStepChange(nextAfterReview)}
              >
                Continue
              </button>
            )}
          </div>
        </div>
      );
    }

    const stepInfo = wizardSteps.find((step) => step.id === wizardStep);
    if (stepInfo?.toolId) {
      return renderToolStep(stepInfo.toolId);
    }

    return null;
  };

  // Render AAS Browser overlay
  if (showAASBrowser) {
    return (
      <div className="app app--browser-mode">
        <MnestixBrowser onClose={() => setShowAASBrowser(false)} />
      </div>
    );
  }

  // Until the stored switch is known, the card shows what the tool list says.
  const dataspaceEnabled = dataspaceSwitch.enabled ?? isToolEnabled('dataspace-connector');

  return (
    <div className="app">
      <header className="app-header">
        <div className="app-header-content">
          <div className="app-header-title">
            <h1>IDTA Submodel Template Editor</h1>
            <p className="app-subtitle">
              Universal metamodel-driven editor for Asset Administration Shell submodels
            </p>
          </div>
          <div className="app-header-actions">
            <a className="app-header-btn" href="/studio">Supplier Studio</a>
            {publicSettings?.mnestix_enabled && (
              <button
                type="button"
                className="app-header-btn"
                onClick={() => setShowAASBrowser(true)}
              >
                AAS Browser
              </button>
            )}
          </div>
        </div>
      </header>

      <div className="app-layout wizard-layout">
        <aside className="app-sidebar wizard-sidebar">
          <div className="wizard-card wizard-stepper">
            <h3>Wizard Steps</h3>
            <div className="wizard-step-list">
              {wizardSteps.map((step) => {
                const isDisabled = !canOpenStep(step.id, openSteps, progress);
                const isActive = wizardStep === step.id;
                const isCompleted = wizardStep > step.id;

                return (
                  <button
                    key={step.id}
                    type="button"
                    className={`wizard-step${isActive ? ' active' : ''}${
                      isCompleted ? ' completed' : ''
                    }${!step.enabled && step.toolId ? ' disabled-tool' : ''}`}
                    onClick={() => handleStepChange(step.id)}
                    disabled={isDisabled}
                  >
                    <span className="wizard-step-index">{step.id}</span>
                    <span className="wizard-step-text">
                      <span className="wizard-step-title">
                        {step.id === 2 && templateExport ? configurationTitle : step.title}
                      </span>
                      <span className="wizard-step-desc">{step.description}</span>
                      {step.id === 5 && schema && (
                        <span className="wizard-step-meta">
                          Required remaining: {requiredRemaining}
                        </span>
                      )}
                      {step.toolId && !step.enabled && (
                        <span className="wizard-step-meta wizard-step-disabled">
                          {step.disabledReason ?? '(disabled)'}
                        </span>
                      )}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>

          {selectedTemplate && (
            <div className="wizard-card">
              <h4>Selected template</h4>
              <p className="template-summary-title">
                {selectedTemplate.title || selectedTemplate.name}
              </p>
              <p className="template-summary-subtitle">{selectedTemplate.name}</p>
              {selectedTemplate.status === 'deprecated' && (
                <span className="template-status template-status-deprecated">
                  Deprecated
                </span>
              )}
            </div>
          )}

          {selectedTemplate && (
            <div className="wizard-card dataspace-toggle-card">
              <h4>Dataspace Publishing</h4>
              <p>
                Enable dataspace integration to publish submodels to Manufacturing-X /
                Catena-X.
              </p>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => void dataspaceSwitch.store(!dataspaceEnabled)}
                disabled={dataspaceSwitch.updating || toolsLoading}
              >
                {dataspaceSwitch.updating
                  ? 'Updating...'
                  : dataspaceEnabled
                    ? 'Disable'
                    : 'Enable'}
              </button>
              <p className="dataspace-toggle-hint">
                Requires dataspace services to be configured on the backend.
              </p>
              {dataspaceSwitch.error && (
                <p className="dataspace-toggle-error">{dataspaceSwitch.error}</p>
              )}
            </div>
          )}

          {schema && (
            <div className="wizard-card completion-card">
              <h4>Completeness meter</h4>
              <div
                className="completion-ring"
                style={{
                  ['--progress' as string]: `${completionPercent}`,
                }}
              >
                <span>{completionPercent}%</span>
              </div>
              <div className="completion-stats">
                <p>
                  Completed required: {completion.completed}/{completion.required}
                </p>
                <p>Required fields remaining: {requiredRemaining}</p>
              </div>
            </div>
          )}

          {visibleUtilityTools.length > 0 && canEdit && (
            <div className="wizard-card utility-tools-card">
              <h4>Utility Tools</h4>
              <div className="utility-tool-list">
                {visibleUtilityTools.map((tool) => {
                  const disabledReason = getToolLaunchBlocker(tool);
                  return (
                    <button
                      key={tool.metadata.id}
                      type="button"
                      className="utility-tool-btn"
                      onClick={() => {
                        if (!disabledReason) {
                          setActiveUtilityTool(tool.metadata.id);
                        }
                      }}
                      disabled={!!disabledReason}
                      title={disabledReason ?? undefined}
                    >
                      <span className="utility-tool-name">{tool.metadata.name}</span>
                      <span className="utility-tool-desc">{tool.metadata.description}</span>
                      {disabledReason && (
                        <span className="utility-tool-status">{disabledReason}</span>
                      )}
                    </button>
                  );
                })}
              </div>
            </div>
          )}
        </aside>

        <main className="app-main wizard-main">
          {canEdit && draftInfo && (
            <ClassicRecovery info={draftInfo} save={saveDraft} restore={recoverDraft}
              discard={dismissDraft} download={downloadDraft} />
          )}
          {history.error && <p role="alert">{history.error}</p>}
          {canEdit && history.revisions.length > 0 && (
            <details className="migration-history">
              <summary>Saved migration drafts ({history.revisions.length})</summary>
              <p>Stored in this browser until removed. Restoring also saves the current draft.
                Keep the original attachments. Reattach them after reopening a session.</p>
              {history.revisions.map((revision) => (
                <div key={revision.key}>
                  <span>{new Date(revision.timestamp).toLocaleString()}</span>
                  {revision.review && (
                    <details>
                      <summary>Review v{revision.review.from} → v{revision.review.to}</summary>
                      <p>Confirmed in this browser · {revision.review.paths} matched paths</p>
                      <p>Source <code>{revision.review.source}</code></p>
                      <p>Target <code>{revision.review.target}</code></p>
                      {revision.review.parts.map((part) => (
                        <p key={part.path}>{part.contentType} · <code>{part.sha256}</code></p>
                      ))}
                    </details>
                  )}
                  <button type="button" className="btn btn-secondary" disabled={history.busy}
                    onClick={() => void history.restore(revision)}>
                    Restore v{revision.version}
                  </button>
                  <button type="button" className="btn btn-secondary" disabled={history.busy}
                    onClick={() => {
                      if (window.confirm('Remove this saved revision from this browser?')) {
                        void history.remove(revision.key);
                      }
                    }}>
                    Remove
                  </button>
                </div>
              ))}
            </details>
          )}
          {schema ? (
            <FormProvider {...form}>
              <FormOptionsContext.Provider value={formOptions}>
                <PackageFilesContext.Provider value={packageFiles}>
                  <form className="submodel-form" onSubmit={form.handleSubmit(() => {})}>
                    {renderStepContent()}
                  </form>
                </PackageFilesContext.Provider>
              </FormOptionsContext.Provider>
            </FormProvider>
          ) : (
            renderStepContent()
          )}
        </main>

        {selectedTemplate && canEdit && schema && (
          <aside className="app-export-sidebar">
            <SharedMtpReview
              proposal={schema.sharedMtpFile}
              templateSha256={schema.templateSha256}
              current={watchedValues?.elements?.MTPFile}
              stored={watchedValues?.metadata?.sharedMtpLink}
              onChange={decision => {
                if (decision?.href === MTP_PART) {
                  form.setValue('elements.MTPFile.value', MTP_PART, { shouldDirty: true });
                  form.setValue('elements.MTPFile.contentType', 'application/mtp', { shouldDirty: true });
                }
                form.setValue('metadata.sharedMtpLink', decision, { shouldDirty: true });
              }}
            />
            {packageFiles && (
              <PackageFilesPanel
                schema={schema}
                store={packageFiles}
                thumbnailDecision={watchedValues?.metadata?.acceptThumbnailTypeFor}
                onThumbnailChange={digest => form.setValue(
                  'metadata.acceptThumbnailTypeFor', digest, { shouldDirty: true }
                )}
              />
            )}
            {!reviewed || schema.incompleteSource ? (
              <div className="instance-guide" role="status">
                <strong>Export on hold</strong>
                <p>{schema.incompleteSource
                  ? 'Repair the source to keep every element, name and concept definition.'
                  : `Review source choices in ${configurationTitle} to enable export.`}</p>
              </div>
            ) : <ExportPanel
              templateName={selectedTemplate.name}
              singleLetterIdShorts={schema?.singleLetterIdShorts}
              onExportAasx={exportAasx}
              onExportJson={exportJson}
              onExportPdf={exportPdf}
              onVerify={verifyExport}
              conformanceChecking={conformanceChecking}
              conformanceResult={conformanceResult}
              onValidate={validate}
              onReset={resetForm}
              validating={validating}
              validationResult={validationResult}
            />}
          </aside>
        )}
      </div>

      <footer className="app-footer">
        <p>
          IDTA Submodel Template Editor | Built with Eclipse BaSyx SDK |{' '}
          <a
            href="https://github.com/admin-shell-io/submodel-templates"
            target="_blank"
            rel="noopener noreferrer"
          >
            IDTA Templates Repository
          </a>{' '}
          ·{' '}
          <a href="/studio-assets/project-notice.txt" target="_blank" rel="noopener noreferrer">
            Licence and source
          </a>
        </p>
      </footer>

      {activeUtilityTool && (
        <div
          className="utility-tool-overlay"
          onClick={(e) => {
            if (e.target === e.currentTarget) {
              setActiveUtilityTool(null);
            }
          }}
        >
          <div
            className="utility-tool-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby={activeUtilityToolTitleId}
          >
            <div className="utility-tool-modal-header">
              <h2 id={activeUtilityToolTitleId}>
                {utilityTools.find((t) => t.metadata.id === activeUtilityTool)?.metadata.name}
              </h2>
              <button
                type="button"
                className="utility-tool-close-btn"
                onClick={() => setActiveUtilityTool(null)}
                aria-label="Close"
              >
                &times;
              </button>
            </div>
            <div className="utility-tool-modal-content">
              <Suspense
                fallback={
                  <div className="app-loading">
                    <span className="spinner" />
                    <p>Loading tool...</p>
                  </div>
                }
              >
                {(() => {
                  const tool = toolRegistry.getTool(activeUtilityTool);
                  if (!tool) return <p>Tool not found</p>;
                  const ToolComponent = tool.component;
                  return (
                    <PackageFilesContext.Provider value={activeUtilityTool === 'template-ops' ? packageFiles : null}>
                      <ToolComponent
                        {...toolProps}
                        onComplete={() => setActiveUtilityTool(null)}
                      />
                    </PackageFilesContext.Provider>
                  );
                })()}
              </Suspense>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export default App;

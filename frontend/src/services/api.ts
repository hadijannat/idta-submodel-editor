/**
 * API client for the IDTA Submodel Editor backend.
 */

import type {
  SpecificationNotes,
  SubmodelUISchema,
  TemplateInfo,
  TemplateListResponse,
  TemplateVersionInfo,
  ValidationResult,
} from '../types/ui-schema';
import type {
  AasxExportFormat,
  JsonExportFormat,
  SubmodelFormData,
  UploadResponse,
} from '../types/aas-elements';
import { API_BASE_URL } from './apiBase';

/**
 * API configuration. The address lives in `apiBase.ts` and is still exported
 * from here for the modules that import it with the client.
 */
export { API_BASE_URL };

/**
 * Custom error class for API errors.
 */
export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public details?: unknown
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

/**
 * Base fetch wrapper with error handling.
 */
export async function apiFetch<T>(
  endpoint: string,
  options: RequestInit = {},
  checkResponse?: (response: Response) => void
): Promise<T> {
  const url = `${API_BASE_URL}${endpoint}`;

  const response = await fetch(url, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...options.headers,
    },
  });

  if (!response.ok) {
    let details;
    try {
      details = await response.json();
    } catch {
      details = await response.text();
    }
    throw new ApiError(
      `API request failed: ${response.statusText}`,
      response.status,
      details
    );
  }

  checkResponse?.(response);

  // Handle empty responses
  const contentType = response.headers.get('content-type');
  if (contentType?.includes('application/json')) {
    return response.json();
  }

  return response as unknown as T;
}

// A legacy service can return HTTP 200 after ignoring edits it does not
// understand. Check the service that answered this request, even if an
// earlier validation went to a compatible service.
function requireClassicForm(response: Response, assertCurrent?: () => void): void {
  if (response.headers.get('Classic-Form-Version') === '1') return;
  void response.body?.cancel().catch(() => undefined);
  assertCurrent?.();
  throw new ApiError(
    'The service could not confirm support for this form. Save the draft, refresh the editor, ' +
      'and check that the web app and API are on compatible versions.',
    response.status
  );
}

/**
 * Download a file from an API response.
 */
async function downloadFile(
  endpoint: string,
  options: RequestInit = {},
  filename?: string,
  assertCurrent?: () => void
): Promise<void> {
  const url = `${API_BASE_URL}${endpoint}`;

  const response = await fetch(url, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...options.headers,
    },
  });

  if (!response.ok) {
    // Surface structured validation feedback without displaying raw HTML
    // or an internal server exception to the person editing the model.
    let details: unknown;
    if (response.status < 500 && response.headers.get('content-type')?.includes('json')) {
      details = await response.json().catch(() => undefined);
    }
    const message = details && typeof details === 'object' && 'message' in details
      && typeof details.message === 'string' ? details.message : undefined;
    assertCurrent?.();
    throw new ApiError(message || `Download failed: ${response.statusText}`, response.status, details);
  }

  requireClassicForm(response, assertCurrent);
  const blob = await response.blob();
  // The form may change while the body is arriving. Check before creating a URL.
  assertCurrent?.();
  const downloadUrl = window.URL.createObjectURL(blob);

  // Extract filename from Content-Disposition header if not provided
  let downloadFilename = filename;
  if (!downloadFilename) {
    const contentDisposition = response.headers.get('Content-Disposition');
    if (contentDisposition) {
      const match = contentDisposition.match(/filename="?([^"]+)"?/);
      if (match) {
        downloadFilename = match[1];
      }
    }
  }

  const link = document.createElement('a');
  link.href = downloadUrl;
  link.download = downloadFilename || 'download';
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  window.URL.revokeObjectURL(downloadUrl);
}

// ============================================================================
// Template API
// ============================================================================

/**
 * List all available templates.
 */
export async function listTemplates(
  search?: string,
  idtaNumber?: string,
  status?: 'published' | 'deprecated' | 'all',
  signal?: AbortSignal
): Promise<TemplateListResponse> {
  const params = new URLSearchParams();
  if (search) params.set('search', search);
  if (idtaNumber) params.set('idta_number', idtaNumber);
  if (status) params.set('status', status);

  const query = params.toString();
  return apiFetch<TemplateListResponse>(
    `/api/templates${query ? `?${query}` : ''}`,
    { signal }
  );
}

/**
 * Get information about a specific template.
 */
export async function getTemplateInfo(
  templateName: string,
  status?: 'published' | 'deprecated' | 'all'
): Promise<TemplateInfo> {
  const params = new URLSearchParams();
  if (status) params.set('status', status);
  const query = params.toString();
  return apiFetch<TemplateInfo>(
    `/api/templates/${encodeURIComponent(templateName)}${
      query ? `?${query}` : ''
    }`
  );
}

/**
 * Get available versions for a template.
 */
export async function getTemplateVersions(
  templateName: string,
  status?: 'published' | 'deprecated',
  signal?: AbortSignal
): Promise<TemplateVersionInfo[]> {
  const params = new URLSearchParams();
  if (status) params.set('status', status);
  const query = params.toString();
  const versions = await apiFetch<TemplateVersionInfo[]>(
    `/api/templates/${encodeURIComponent(templateName)}/versions${
      query ? `?${query}` : ''
    }`,
    { signal }
  );
  // The optional picker must never replace a loaded form with a render error.
  // Empty values select Latest and duplicate values make a release ambiguous.
  if (
    !Array.isArray(versions) ||
    versions.some(
      (item) =>
        typeof item?.version !== 'string' ||
        !item.version.trim() ||
        (item.latest != null && typeof item.latest !== 'boolean') ||
        (item.sample_only != null && typeof item.sample_only !== 'boolean')
    ) ||
    new Set(versions.map((item) => item.version)).size !== versions.length
  ) {
    throw new Error('Invalid template version list');
  }
  return versions;
}

/**
 * Refresh the template cache.
 */
export async function refreshTemplateCache(): Promise<{ cleared: number }> {
  return apiFetch<{ cleared: number }>('/api/templates/refresh', {
    method: 'POST',
  });
}

// ============================================================================
// Editor API
// ============================================================================

/**
 * Get the UI schema for a template.
 */
export async function getTemplateSchema(
  templateName: string,
  status?: 'published' | 'deprecated',
  version?: string | null
): Promise<SubmodelUISchema> {
  const params = new URLSearchParams();
  if (status) params.set('status', status);
  if (version) params.set('version', version);
  const query = params.toString();
  return apiFetch<SubmodelUISchema>(
    `/api/editor/templates/${encodeURIComponent(templateName)}/schema${
      query ? `?${query}` : ''
    }`
  );
}

/**
 * URL of a document that belongs to a template release (served by the
 * backend, so it also works for local mirrors of the template repository).
 */
export function templateDocumentUrl(
  templateName: string,
  kind: 'specification' | 'json' | 'aasx',
  status?: 'published' | 'deprecated',
  version?: string | null
): string {
  const params = new URLSearchParams();
  if (status) params.set('status', status);
  if (version) params.set('version', version);
  const query = params.toString();
  return `${API_BASE_URL}/api/templates/${encodeURIComponent(templateName)}/documents/${kind}${
    query ? `?${query}` : ''
  }`;
}

/**
 * Requirements the specification PDF states for the elements of a template.
 */
export async function getSpecificationNotes(
  templateName: string,
  status?: 'published' | 'deprecated',
  version?: string | null
): Promise<SpecificationNotes> {
  const params = new URLSearchParams();
  if (status) params.set('status', status);
  if (version) params.set('version', version);
  const query = params.toString();
  return apiFetch<SpecificationNotes>(
    `/api/editor/templates/${encodeURIComponent(templateName)}/specification-notes${
      query ? `?${query}` : ''
    }`
  );
}

/**
 * Validate form data against template schema.
 */
export async function validateFormData(
  templateName: string,
  formData: SubmodelFormData,
  status?: 'published' | 'deprecated',
  version?: string | null,
  inspectFilesFor?: string
): Promise<ValidationResult> {
  const params = new URLSearchParams();
  if (inspectFilesFor) params.set('inspect_files_for', inspectFilesFor);
  if (status) params.set('status', status);
  if (version) params.set('version', version);
  const query = params.toString();
  return apiFetch<ValidationResult>(
    `/api/editor/validate/${encodeURIComponent(templateName)}${
      query ? `?${query}` : ''
    }`,
    {
      method: 'POST',
      body: JSON.stringify(formData),
    },
    requireClassicForm
  );
}

/**
 * Upload an AASX file for editing.
 */
export async function uploadAasx(file: File): Promise<UploadResponse> {
  const formData = new FormData();
  formData.append('file', file);

  const response = await fetch(`${API_BASE_URL}/api/editor/upload`, {
    method: 'POST',
    body: formData,
  });

  if (!response.ok) {
    throw new ApiError(
      `Upload failed: ${response.statusText}`,
      response.status
    );
  }

  return response.json();
}

// ============================================================================
// Export API
// ============================================================================

export type { AasxExportFormat, JsonExportFormat } from '../types/aas-elements';

/**
 * Export a filled submodel as AASX.
 */
export async function exportAsAasx(
  templateName: string,
  formData: SubmodelFormData,
  filename?: string,
  status?: 'published' | 'deprecated',
  version?: string | null,
  format: AasxExportFormat = 'aasx',
  assertCurrent?: () => void
): Promise<void> {
  const params = new URLSearchParams({ format });
  if (status) params.set('status', status);
  if (version) params.set('version', version);
  await downloadFile(
    `/api/export/${encodeURIComponent(templateName)}?${params.toString()}`,
    {
      method: 'POST',
      body: JSON.stringify(formData),
    },
    filename && /\.aasx$/i.test(filename) ? filename : `${filename || templateName}.aasx`,
    assertCurrent
  );
}

/**
 * Export a filled submodel as JSON.
 */
export async function exportAsJson(
  templateName: string,
  formData: SubmodelFormData,
  filename?: string,
  status?: 'published' | 'deprecated',
  version?: string | null,
  format: JsonExportFormat = 'json',
  assertCurrent?: () => void
): Promise<void> {
  const params = new URLSearchParams({ format });
  if (status) params.set('status', status);
  if (version) params.set('version', version);
  await downloadFile(
    `/api/export/${encodeURIComponent(templateName)}?${params.toString()}`,
    {
      method: 'POST',
      body: JSON.stringify(formData),
    },
    filename && /\.json$/i.test(filename) ? filename : `${filename || templateName}.json`,
    assertCurrent
  );
}

/**
 * Export a filled submodel as PDF.
 */
export async function exportAsPdf(
  templateName: string,
  formData: SubmodelFormData,
  filename?: string,
  status?: 'published' | 'deprecated',
  version?: string | null,
  assertCurrent?: () => void
): Promise<void> {
  const params = new URLSearchParams({ format: 'pdf' });
  if (status) params.set('status', status);
  if (version) params.set('version', version);
  await downloadFile(
    `/api/export/${encodeURIComponent(templateName)}?${params.toString()}`,
    {
      method: 'POST',
      body: JSON.stringify(formData),
    },
    filename || `${templateName}.pdf`,
    assertCurrent
  );
}

/**
 * Verify export without downloading the file.
 */
export async function verifyExport(
  templateName: string,
  formData: SubmodelFormData,
  format: AasxExportFormat | JsonExportFormat | 'pdf' = 'aasx',
  status?: 'published' | 'deprecated',
  version?: string | null
): Promise<Blob> {
  const params = new URLSearchParams({ format });
  if (status) params.set('status', status);
  if (version) params.set('version', version);
  const url = `${API_BASE_URL}/api/export/${encodeURIComponent(
    templateName
  )}?${params.toString()}`;

  const response = await fetch(url, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(formData),
  });

  if (!response.ok) {
    let details;
    try {
      details = await response.json();
    } catch {
      details = await response.text();
    }
    throw new ApiError(
      `Verification failed: ${response.statusText}`,
      response.status,
      details
    );
  }

  requireClassicForm(response);
  return response.blob();
}

// ============================================================================
// Conformance API
// ============================================================================

export interface ConformanceIssue {
  level: string;
  message: string;
}

export interface ConformanceCheckResult {
  passed: boolean;
  errors: ConformanceIssue[];
  warnings: ConformanceIssue[];
  engine_version: string | null;
  duration_ms: number;
  format: AasxExportFormat | JsonExportFormat;
}

export async function checkConformance(
  artifact: Blob,
  format: 'aasx' | 'json',
  filename = `artifact.${format}`
): Promise<ConformanceCheckResult> {
  const formData = new FormData();
  formData.append('file', artifact, filename);
  formData.append('format_name', format);

  const response = await fetch(`${API_BASE_URL}/api/conformance/check`, {
    method: 'POST',
    body: formData,
  });

  if (!response.ok) {
    let details;
    try {
      details = await response.json();
    } catch {
      details = await response.text();
    }
    throw new ApiError('Conformance check failed', response.status, details);
  }

  return response.json();
}

export async function checkConformanceForTemplate(
  templateName: string,
  formData: SubmodelFormData,
  format: AasxExportFormat | JsonExportFormat = 'aasx',
  status: 'published' | 'deprecated' = 'published',
  version?: string | null
): Promise<ConformanceCheckResult> {
  const response = await fetch(`${API_BASE_URL}/api/conformance/check/form`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      template_name: templateName,
      form_data: formData,
      format_name: format,
      template_status: status,
      template_version: version ?? null,
    }),
  });

  if (!response.ok) {
    let details;
    try {
      details = await response.json();
    } catch {
      details = await response.text();
    }
    throw new ApiError('Conformance check failed', response.status, details);
  }

  requireClassicForm(response);
  return response.json();
}

/**
 * Get template preview without form data.
 */
export async function getTemplatePreview(
  templateName: string,
  status?: 'published' | 'deprecated',
  version?: string | null
): Promise<Record<string, unknown>> {
  const params = new URLSearchParams();
  if (status) params.set('status', status);
  if (version) params.set('version', version);
  const query = params.toString();
  return apiFetch<Record<string, unknown>>(
    `/api/export/${encodeURIComponent(templateName)}/preview${
      query ? `?${query}` : ''
    }`
  );
}

// ============================================================================
// Health API
// ============================================================================

/**
 * Check API health status.
 */
export async function checkHealth(): Promise<{
  status: string;
  version: string;
}> {
  return apiFetch<{ status: string; version: string }>('/health');
}

// ============================================================================
// Settings API
// ============================================================================

/**
 * Public settings from backend.
 */
export interface PublicSettings {
  mnestix_enabled: boolean;
  mnestix_url: string | null;
  basyx_registry_url: string | null;
  dataspace_enabled: boolean;
  magic_import_enabled: boolean;
  dpp_enabled: boolean;
}

function isNullableString(value: unknown): value is string | null {
  return value === null || typeof value === 'string';
}

function parsePublicSettings(payload: unknown): PublicSettings {
  if (!payload || typeof payload !== 'object') {
    throw new ApiError('Invalid /api/settings response shape', 502, payload);
  }

  const candidate = payload as Record<string, unknown>;
  if (
    typeof candidate.mnestix_enabled !== 'boolean' ||
    !isNullableString(candidate.mnestix_url) ||
    !isNullableString(candidate.basyx_registry_url) ||
    typeof candidate.dataspace_enabled !== 'boolean' ||
    typeof candidate.magic_import_enabled !== 'boolean' ||
    typeof candidate.dpp_enabled !== 'boolean'
  ) {
    throw new ApiError('Invalid /api/settings response contract', 502, payload);
  }

  return {
    mnestix_enabled: candidate.mnestix_enabled,
    mnestix_url: candidate.mnestix_url,
    basyx_registry_url: candidate.basyx_registry_url,
    dataspace_enabled: candidate.dataspace_enabled,
    magic_import_enabled: candidate.magic_import_enabled,
    dpp_enabled: candidate.dpp_enabled,
  };
}

/**
 * Get public settings from the backend.
 */
export async function getPublicSettings(): Promise<PublicSettings> {
  const payload = await apiFetch<unknown>('/api/settings');
  return parsePublicSettings(payload);
}

// ============================================================================
// Tools API
// ============================================================================

/**
 * Tool metadata from the backend API.
 */
export interface ToolMetadataResponse {
  id: string;
  name: string;
  description: string;
  version: string;
  category: string;
  wizard_step: number | null;
  feature_flag: string | null;
  requires_auth: boolean;
  dependencies: string[];
  enabled: boolean;
  initialized: boolean;
  schema_version?: string | null;
  disabled_reason?: string | null;
  ui_entry?: 'wizard' | 'utility' | 'field_action' | 'api_only';
  frontend_component?: string | null;
  standalone?: boolean;
  requires_template?: boolean;
}

/**
 * Tool health status.
 */
export interface ToolHealthResponse {
  tool_id: string;
  healthy: boolean;
  message: string | null;
}

/**
 * Health status for all tools.
 */
export interface ToolsHealthResponse {
  tools: Record<string, ToolHealthResponse>;
  all_healthy: boolean;
}

/**
 * Dependency check result.
 */
export interface ToolDependencyResponse {
  id: string;
  status: string;
  message: string | null;
}

/**
 * Full capability report for a tool.
 */
export interface ToolCapabilityReportResponse {
  tool_id: string;
  enabled: boolean;
  initialized: boolean;
  healthy: boolean;
  health_message: string | null;
  dependencies: ToolDependencyResponse[];
  capabilities: Record<string, unknown>;
  all_dependencies_satisfied: boolean;
}

/**
 * List all registered tools.
 *
 * @param enabledOnly - If true, only return enabled tools
 * @param category - Filter by category (core, import, export, integration, analytics)
 */
export async function getTools(
  enabledOnly = false,
  category?: string
): Promise<ToolMetadataResponse[]> {
  const params = new URLSearchParams();
  if (enabledOnly) params.set('enabled_only', 'true');
  if (category) params.set('category', category);
  const query = params.toString();
  return apiFetch<ToolMetadataResponse[]>(
    `/api/tools${query ? `?${query}` : ''}`
  );
}

/**
 * Get the full tool manifest for frontend consumption.
 *
 * Returns all tools with their metadata and runtime status.
 */
export async function getToolManifest(): Promise<ToolMetadataResponse[]> {
  return apiFetch<ToolMetadataResponse[]>('/api/tools/manifest');
}

/**
 * Check health of all enabled tools.
 */
export async function getToolsHealth(): Promise<ToolsHealthResponse> {
  return apiFetch<ToolsHealthResponse>('/api/tools/health');
}

/**
 * Get detailed information about a specific tool.
 *
 * @param toolId - The tool's unique identifier
 */
export async function getToolById(
  toolId: string
): Promise<ToolCapabilityReportResponse> {
  return apiFetch<ToolCapabilityReportResponse>(
    `/api/tools/${encodeURIComponent(toolId)}`
  );
}

/**
 * Check health of a specific tool.
 *
 * @param toolId - The tool's unique identifier
 */
export async function getToolHealth(toolId: string): Promise<ToolHealthResponse> {
  return apiFetch<ToolHealthResponse>(
    `/api/tools/${encodeURIComponent(toolId)}/health`
  );
}

/**
 * Get capabilities provided by a specific tool.
 *
 * @param toolId - The tool's unique identifier
 */
export async function getToolCapabilities(
  toolId: string
): Promise<Record<string, unknown>> {
  return apiFetch<Record<string, unknown>>(
    `/api/tools/${encodeURIComponent(toolId)}/capabilities`
  );
}

// ============================================================================
// Template Ops API
// ============================================================================

/**
 * Element change in a diff.
 */
export interface ElementChange {
  path: string;
  change_type: 'added' | 'removed' | 'modified' | 'moved' | 'renamed';
  old_value: string | null;
  new_value: string | null;
  details: Record<string, unknown> | null;
}

/**
 * Cardinality change in a diff.
 */
export interface CardinalityChange {
  path: string;
  old_cardinality: string;
  new_cardinality: string;
  breaking: boolean;
}

/**
 * Semantic change in a diff.
 */
export interface SemanticChange {
  path: string;
  old_semantic_id: string | null;
  new_semantic_id: string | null;
}

/**
 * Result of template diff operation.
 */
export interface TemplateDiffResult {
  source_template: string;
  source_version: string | null;
  target_template: string;
  target_version: string | null;
  elements_added: string[];
  elements_removed: string[];
  elements_modified: ElementChange[];
  cardinality_changes: CardinalityChange[];
  semantic_changes: SemanticChange[];
  is_breaking: boolean;
  summary: string;
}

/**
 * Migration mapping item.
 */
export interface MigrationMappingItem {
  source_path: string;
  target_path: string;
  confidence: number;
  match_reason: 'exact' | 'semantic' | 'fuzzy' | 'manual';
  transform: string | null;
}

/**
 * Migration plan between template versions.
 */
export interface MigrationPlan {
  source_template: string;
  source_version: string | null;
  target_template: string;
  target_version: string | null;
  auto_mappings: MigrationMappingItem[];
  unmapped_source: string[];
  unmapped_target: string[];
  mapping_coverage: number;
  warnings: string[];
}

/**
 * Validation diagnostic item.
 */
export interface ValidationDiagnostic {
  path: string;
  severity: 'error' | 'warning' | 'info';
  code: string;
  message: string;
  suggestion: string | null;
}

/**
 * Validation diagnostics for a template.
 */
export interface ValidationDiagnostics {
  template_name: string;
  template_version: string | null;
  valid: boolean;
  errors: ValidationDiagnostic[];
  warnings: ValidationDiagnostic[];
  info: ValidationDiagnostic[];
  element_count: number;
  semantic_coverage: number;
  conformance_level: string | null;
}

/**
 * Diff two template versions.
 */
export async function diffTemplates(
  sourceTemplate: string,
  targetTemplate: string,
  options?: {
    sourceVersion?: string;
    sourceStatus?: 'published' | 'deprecated' | 'local';
    targetVersion?: string;
    targetStatus?: 'published' | 'deprecated' | 'local';
    includeSemanticChanges?: boolean;
  }
): Promise<TemplateDiffResult> {
  return apiFetch<TemplateDiffResult>('/api/template-ops/diff', {
    method: 'POST',
    body: JSON.stringify({
      source_template: sourceTemplate,
      source_version: options?.sourceVersion,
      source_status: options?.sourceStatus || 'published',
      target_template: targetTemplate,
      target_version: options?.targetVersion,
      target_status: options?.targetStatus || 'published',
      include_semantic_changes: options?.includeSemanticChanges ?? true,
    }),
  });
}

/**
 * Generate migration plan between template versions.
 */
export async function generateMigrationPlan(
  sourceTemplate: string,
  targetTemplate: string,
  options?: {
    sourceVersion?: string;
    sourceStatus?: 'published' | 'deprecated' | 'local';
    targetVersion?: string;
    targetStatus?: 'published' | 'deprecated' | 'local';
    useSemantics?: boolean;
    minConfidence?: number;
  }
): Promise<MigrationPlan> {
  return apiFetch<MigrationPlan>('/api/template-ops/migrate', {
    method: 'POST',
    body: JSON.stringify({
      source_template: sourceTemplate,
      source_version: options?.sourceVersion,
      source_status: options?.sourceStatus || 'published',
      target_template: targetTemplate,
      target_version: options?.targetVersion,
      target_status: options?.targetStatus || 'published',
      use_semantics: options?.useSemantics ?? true,
      min_confidence: options?.minConfidence ?? 0.5,
    }),
  });
}

/**
 * Run comprehensive validation on a template.
 */
export async function validateTemplate(
  templateName: string,
  options?: {
    templateVersion?: string;
    templateStatus?: 'published' | 'deprecated' | 'local';
    checkSemanticIds?: boolean;
    checkCardinality?: boolean;
    checkValueTypes?: boolean;
    checkConformance?: boolean;
  }
): Promise<ValidationDiagnostics> {
  return apiFetch<ValidationDiagnostics>('/api/template-ops/validate', {
    method: 'POST',
    body: JSON.stringify({
      template_name: templateName,
      template_version: options?.templateVersion,
      template_status: options?.templateStatus || 'published',
      check_semantic_ids: options?.checkSemanticIds ?? true,
      check_cardinality: options?.checkCardinality ?? true,
      check_value_types: options?.checkValueTypes ?? true,
      check_conformance: options?.checkConformance ?? true,
    }),
  });
}

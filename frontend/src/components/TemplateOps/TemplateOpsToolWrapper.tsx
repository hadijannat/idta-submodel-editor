/**
 * TemplateOpsToolWrapper - Adapter for TemplateOpsPanel to fit ToolComponentProps.
 *
 * The ToolShell passes ToolComponentProps (templateName, form, schema, etc.)
 * but TemplateOpsPanel has a broader interface. This wrapper bridges the gap.
 */

import { useState, useEffect } from 'react';
import type { ToolComponentProps } from '../../tools/types';
import type { TemplateInfo } from '../../types/ui-schema';
import { listTemplates, getTemplateVersions } from '../../services/api';
import { listMapperRecipes } from '../../services/mapperApi';
import TemplateOpsPanel from './TemplateOpsPanel';

export default function TemplateOpsToolWrapper({
  templateName,
  templateStatus,
  templateVersion,
  form,
  schema,
  onComplete,
  onApplyMigration,
}: ToolComponentProps) {
  const [templates, setTemplates] = useState<TemplateInfo[]>([]);
  const [recipes, setRecipes] = useState<
    Array<{ name: string; template: { name: string; version?: string | null } }>
  >([]);
  const [availableVersions, setAvailableVersions] = useState<
    Array<{ version: string; status: string }>
  >([]);
  const [loading, setLoading] = useState(true);

  // Load templates, recipes, and versions on mount
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    async function loadData() {
      setLoading(true);
      try {
        // Load templates list
        const templatesResp = await listTemplates(
          undefined,
          undefined,
          templateStatus === 'deprecated' ? 'all' : undefined,
          signal
        );
        if (signal.aborted) return;
        const catalogue = templatesResp.templates || [];
        setTemplates(catalogue.filter((t) => t.status !== 'deprecated'));

        // Load recipes
        try {
          const recipesResp = await listMapperRecipes();
          if (signal.aborted) return;
          setRecipes(
            recipesResp.map((r) => ({
              name: r.name,
              template: {
                name: r.template.name,
                version: r.template.version,
              },
            }))
          );
        } catch {
          // Recipes API might fail if no recipes exist
          if (signal.aborted) return;
          setRecipes([]);
        }

        const options: Array<{ version: string; status: string }> = [];
        if (templateName && templateStatus !== 'local') {
          const statuses: Array<'published' | 'deprecated'> = [templateStatus];
          // A deprecated line may be compared with its published successor.
          // Preserve exact names and part numbers. Never match by title alone.
          if (templateStatus === 'deprecated') {
            const source = catalogue.filter(
              (t) => t.name === templateName && t.status === 'deprecated'
            );
            const matches = catalogue.filter(
              (t) => t.name === templateName && t.status === 'published'
            );
            if (
              source.length === 1 &&
              matches.length === 1 &&
              source[0].idta_number &&
              matches[0].idta_number === source[0].idta_number &&
              matches[0].part === source[0].part
            )
              statuses.push('published');
          }
          for (const status of statuses) {
            try {
              const versions = await getTemplateVersions(templateName, status, signal);
              for (const { version } of versions) options.push({ version, status });
            } catch {
              // One unavailable catalogue must not hide another usable release.
            }
            if (signal.aborted) return;
          }
        }
        setAvailableVersions(options);
      } catch {
        if (signal.aborted) return;
        setTemplates([]);
        setAvailableVersions([]);
        setRecipes([]);
      } finally {
        if (!signal.aborted) setLoading(false);
      }
    }

    void loadData();
    return () => controller.abort();
  }, [templateName, templateStatus]);

  if (loading) {
    return (
      <div className="template-ops-loading">
        <div className="template-ops-loading__spinner" />
        <p>Loading template operations...</p>
      </div>
    );
  }

  return (
    <TemplateOpsPanel
      templates={templates}
      selectedTemplate={templateName}
      selectedVersion={schema?.template?.version ?? templateVersion ?? undefined}
      selectedStatus={templateStatus}
      availableVersions={availableVersions}
      recipes={recipes}
      sourceSha256={schema?.templateSha256}
      currentFormData={form.getValues() as unknown as Record<string, unknown>}
      readCurrentFormData={() => form.getValues() as unknown as Record<string, unknown>}
      onRecipeMigrated={(result) => {
        console.log('Recipe migrated:', result);
        // Could save the migrated recipe or trigger a refresh
      }}
      onFormMigrated={onApplyMigration}
      onClose={onComplete}
    />
  );
}

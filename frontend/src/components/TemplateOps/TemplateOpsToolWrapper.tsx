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
    async function loadData() {
      setLoading(true);
      try {
        // Load templates list
        const templatesResp = await listTemplates();
        setTemplates(templatesResp.templates || []);

        // Load recipes
        try {
          const recipesResp = await listMapperRecipes();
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
          setRecipes([]);
        }

        // Load versions for current template
        if (templateName && templateStatus !== 'local') {
          try {
            const versions = await getTemplateVersions(templateName, templateStatus);
            setAvailableVersions(
              versions.map((v) => ({
                version: v.version,
                status: templateStatus,
              }))
            );
          } catch {
            setAvailableVersions([]);
          }
        } else {
          setAvailableVersions([]);
        }
      } catch (err) {
        console.error('Failed to load template ops data:', err);
      } finally {
        setLoading(false);
      }
    }

    loadData();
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
      onRecipeMigrated={(result) => {
        console.log('Recipe migrated:', result);
        // Could save the migrated recipe or trigger a refresh
      }}
      onFormMigrated={onApplyMigration}
      onClose={onComplete}
    />
  );
}

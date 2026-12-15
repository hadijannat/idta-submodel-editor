/**
 * TemplateSelector component for browsing and selecting IDTA templates.
 */

import React, { useEffect, useState } from 'react';
import type { TemplateInfo } from '../../types/ui-schema';
import { useTemplateList } from '../../hooks/useTemplateList';

interface TemplateSelectorProps {
  /** Called when a template is selected */
  onSelect: (template: TemplateInfo, version?: string) => void;
  /** Selection to mark when returning from the editor. */
  selectedTemplate?: TemplateInfo | null;
}

/**
 * Displays a searchable list of available IDTA templates.
 */
export const TemplateSelector: React.FC<TemplateSelectorProps> = ({
  onSelect,
  selectedTemplate,
}) => {
  // Only accept a link on first entry. Returning to step one must stay on step one.
  const [request, setRequest] = useState(() => {
    const params = new URLSearchParams(location.search);
    if (selectedTemplate || !params.has('template')) return null;
    return {
      name: params.get('template'),
      status: params.get('status'),
      version: params.get('version'),
    };
  });
  const [showDeprecated, setShowDeprecated] = useState(
    (selectedTemplate?.status ?? request?.status) === 'deprecated'
  );
  const statusFilter = showDeprecated ? 'all' : 'published';
  const { templates, loading, error, search, setSearch, refresh, reload, cached } = useTemplateList(
    { status: statusFilter }
  );

  const groupSizes = new Map<string, number>();
  for (const { group } of templates) {
    if (group) groupSizes.set(group, (groupSizes.get(group) ?? 0) + 1);
  }

  const linked =
    request &&
    templates.find(
      (item) =>
        item.name === request.name &&
        item.status === request.status &&
        !!request.version &&
        item.versions?.includes(request.version)
    );
  useEffect(() => {
    if (linked && request?.version && !loading && !error) {
      onSelect(linked, request.version);
    }
  }, [linked, request, onSelect, loading, error]);

  return (
    <div className="template-selector">
      {request && !linked && !loading && !error && (
        <div className="template-selector-error" role="alert">
          <p>The requested release is unavailable in this editor. Choose a template below.</p>
          <button className="btn" type="button" onClick={() => setRequest(null)}>
            Dismiss
          </button>
        </div>
      )}
      <div className="template-selector-header">
        <h2>IDTA Submodel Templates</h2>
        <div className="template-selector-actions">
          <label className="template-filter">
            <input
              type="checkbox"
              checked={showDeprecated}
              onChange={(e) => {
                setRequest(null);
                setShowDeprecated(e.target.checked);
              }}
            />
            Show deprecated
          </label>
          <button
            type="button"
            className="btn btn-refresh"
            onClick={refresh}
            disabled={loading}
            title="Refresh from GitHub"
          >
            ↻ Refresh
          </button>
        </div>
      </div>

      <div className="template-selector-search">
        <input
          type="search"
          placeholder="Search templates..."
          value={search}
          onChange={(e) => {
            setRequest(null);
            setSearch(e.target.value);
          }}
          className="search-input"
          aria-label="Search templates"
        />
      </div>

      {error && (
        <div className="template-selector-error" role="alert">
          <p>Error loading templates: {error}</p>
          <button type="button" className="btn" onClick={reload}>
            Retry loading list
          </button>
        </div>
      )}

      {!loading && !error && templates.length > 0 && (
        <p className="template-selector-cache-notice" role="status">
          {templates.length} template{templates.length === 1 ? '' : 's'}
          {cached ? ' (cached list)' : ''} · the newest release of each template is used unless you
          pick another version in the next step
        </p>
      )}

      <div
        className="template-list"
        role="region"
        aria-label="Available templates"
        aria-busy={loading}
      >
        {loading ? (
          <div className="template-list-loading" role="status">
            <span className="spinner" aria-hidden="true" />
            Loading templates...
          </div>
        ) : error ? null : templates.length === 0 ? (
          <div className="template-list-empty" role="status">
            <p>No templates found</p>
            {search && <p>Try adjusting your search</p>}
          </div>
        ) : (
          templates.map((template, index) => {
            const partCount = template.group && groupSizes.get(template.group);
            const current =
              selectedTemplate?.name === template.name &&
              (selectedTemplate.status ?? 'published') === (template.status ?? 'published');
            return (
              <React.Fragment key={`${template.status ?? 'published'}:${template.name}`}>
                {template.group && templates[index - 1]?.group !== template.group && (
                  <div className="template-group-heading">
                    {template.group}
                    <span className="template-group-count">
                      {partCount} {partCount === 1 ? 'part' : 'parts'}
                    </span>
                  </div>
                )}
                <button
                  type="button"
                  className={`template-item ${template.group ? 'template-item-part' : ''} ${current ? 'selected' : ''}`}
                  aria-current={current || undefined}
                  onClick={() => onSelect(template)}
                >
                  <span className="template-item-header">
                    {template.idta_number && (
                      <span className="template-idta-number">IDTA {template.idta_number}</span>
                    )}
                    {template.status === 'deprecated' && (
                      <span className="template-status template-status-deprecated">Deprecated</span>
                    )}
                    <span className="template-title">
                      {template.group && template.part
                        ? template.part
                        : template.title || template.name}
                    </span>
                    {template.latest_version && (
                      <span className="template-version" title="Latest release in this directory">
                        v{template.latest_version}
                      </span>
                    )}
                  </span>
                  <span className="template-item-name">{template.name}</span>
                  <span className="template-item-meta">
                    {template.versions && template.versions.length > 1 && (
                      <span>{template.versions.length} releases</span>
                    )}
                    {template.has_specification && <span>Specification PDF</span>}
                  </span>
                </button>
              </React.Fragment>
            );
          })
        )}
      </div>
    </div>
  );
};

export default TemplateSelector;

// SPDX-License-Identifier: MPL-2.0
import { useCallback, useEffect, useState } from 'react';
import { getTemplateVersions } from '../services/api';
import type { TemplateInfo, TemplateVersionInfo } from '../types/ui-schema';

export type VersionList =
  | { status: 'loading' }
  | { status: 'unavailable' }
  | { status: 'ready'; items: TemplateVersionInfo[] };

interface Selection {
  template: TemplateInfo;
  version: string | null;
  versions: VersionList;
  attempt: number;
}

// The schema and the optional list of releases are independent requests.
// A stale or incomplete list must never change the selected release.
export function useTemplateSelection() {
  const [selection, setSelection] = useState<Selection | null>(null);
  const selectedTemplate = selection?.template ?? null;
  const templateStatus = selectedTemplate?.status ?? 'published';
  const attempt = selection?.attempt;

  const selectTemplate = useCallback((template: TemplateInfo, version?: string) => {
    setSelection((previous) => ({
      template,
      version: version ?? null,
      versions: { status: 'loading' },
      attempt: (previous?.attempt ?? 0) + 1,
    }));
  }, []);

  const selectVersion = useCallback((version: string | null) => {
    setSelection((current) => current && { ...current, version });
  }, []);

  function retryVersions() {
    setSelection(
      (current) =>
        current && {
          ...current,
          attempt: current.attempt + 1,
          versions: { status: 'loading' },
        }
    );
  }

  useEffect(() => {
    if (!selectedTemplate) return;
    const controller = new AbortController();
    const timeout = window.setTimeout(() => {
      finish({ status: 'unavailable' });
      controller.abort();
    }, 30_000);
    function finish(versions: VersionList) {
      if (controller.signal.aborted) return;
      window.clearTimeout(timeout);
      setSelection((current) =>
        current && current.attempt === attempt ? { ...current, versions } : current
      );
    }
    getTemplateVersions(selectedTemplate.name, templateStatus, controller.signal).then(
      (items) => finish({ status: 'ready', items }),
      () => finish({ status: 'unavailable' })
    );
    return () => {
      window.clearTimeout(timeout);
      controller.abort();
    };
  }, [selectedTemplate, templateStatus, attempt]);

  return {
    selectedTemplate,
    templateStatus,
    selectedVersion: selection?.version ?? null,
    versions: selection?.versions,
    // Legacy listings have no indexed versions and cannot be selected by a catalogue link.
    allowUnindexedVersion: !!selectedTemplate && !selectedTemplate.versions?.length,
    selectTemplate,
    selectVersion,
    retryVersions,
  };
}

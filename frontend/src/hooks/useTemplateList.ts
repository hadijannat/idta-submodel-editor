/**
 * Hook for managing template list state.
 */

import { useCallback, useLayoutEffect, useRef, useState } from 'react';
import type { TemplateListResponse } from '../types/ui-schema';
import { listTemplates, refreshTemplateCache } from '../services/api';

interface UseTemplateListOptions {
  /** Initial search query */
  initialSearch?: string;
  /** Auto-load on mount */
  autoLoad?: boolean;
  /** Filter by template status */
  status?: 'published' | 'deprecated' | 'all';
}

interface TemplateListResult extends TemplateListResponse {
  loading: boolean;
  error: string | null;
}

interface UseTemplateListReturn extends TemplateListResult {
  /** Search query */
  search: string;
  /** Update search query */
  setSearch: (search: string) => void;
  /** Reload templates */
  reload: () => Promise<void>;
  /** Force refresh from GitHub */
  refresh: () => Promise<void>;
}

const empty: TemplateListResponse = { templates: [], total: 0, cached: false };
const pending = { ...empty, loading: true, error: null };

export function useTemplateList(options: UseTemplateListOptions = {}): UseTemplateListReturn {
  const { initialSearch = '', autoLoad = true, status } = options;
  const [search, setSearch] = useState(initialSearch);
  const [result, setResult] = useState<TemplateListResult>({ ...pending, loading: autoLoad });
  const previousSearch = useRef(search);
  const timer = useRef<number | undefined>(undefined);
  const activeRequest = useRef<AbortController | null>(null);

  const load = useCallback(
    async (clearCache: boolean) => {
      window.clearTimeout(timer.current);
      activeRequest.current?.abort();
      const request = new AbortController();
      activeRequest.current = request;
      const { signal } = request;
      setResult(pending);

      try {
        if (clearCache) {
          // The cache update can finish. Only its follow-up read becomes obsolete.
          await refreshTemplateCache();
          if (signal.aborted) return;
        }
        const response = await listTemplates(search, undefined, status, signal);
        if (!signal.aborted) {
          setResult({ ...response, loading: false, error: null });
        }
      } catch (err) {
        if (signal.aborted) return;
        const fallback = clearCache ? 'Failed to refresh templates' : 'Failed to load templates';
        setResult({
          ...empty,
          loading: false,
          error: err instanceof Error ? err.message || fallback : fallback,
        });
      } finally {
        if (request === activeRequest.current) activeRequest.current = null;
      }
    },
    [search, status]
  );

  useLayoutEffect(() => {
    // Hide old choices before paint, including the debounce interval.
    const typed = previousSearch.current !== search;
    previousSearch.current = search;
    setResult(autoLoad ? pending : { ...pending, loading: false });
    if (autoLoad) {
      timer.current = window.setTimeout(() => void load(false), typed ? 300 : 0);
    }
    return () => {
      activeRequest.current?.abort();
      activeRequest.current = null;
      window.clearTimeout(timer.current);
    };
  }, [autoLoad, search, load]);

  const reload = useCallback(() => load(false), [load]);
  const refresh = useCallback(() => load(true), [load]);

  return { ...result, search, setSearch, reload, refresh };
}

export default useTemplateList;

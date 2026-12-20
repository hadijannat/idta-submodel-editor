/**
 * Hook for managing dataspace publications.
 *
 * Provides state management for publishing and managing submodels
 * in Manufacturing-X / Catena-X dataspaces.
 */

import { useState, useCallback, useRef, useEffect } from 'react';
import {
  createPublication,
  listPublications,
  getPublication,
  deletePublication,
  pollPublicationStatus,
  type SubmodelPublication,
  type PublishSubmodelRequest,
  type PolicyConfig,
} from '../../services/dataspaceApi';

interface UsePublicationsOptions {
  /**
   * Connection ID to filter publications.
   */
  connectionId?: string;
  /**
   * Called when a publication is created.
   */
  onPublished?: (publication: SubmodelPublication) => void;
  /**
   * Called when a publication fails.
   */
  onError?: (error: string) => void;
}

interface UsePublicationsReturn {
  // State
  publications: SubmodelPublication[];
  activePublication: SubmodelPublication | null;
  isLoading: boolean;
  isPublishing: boolean;
  error: string | null;

  // Actions
  loadPublications: (connectionId?: string, templateName?: string) => Promise<void>;
  publish: (
    connectionId: string,
    templateName: string,
    formData: Record<string, unknown>,
    options?: {
      templateStatus?: 'published' | 'deprecated';
      templateVersion?: string | null;
      aasId?: string | null;
      submodelId?: string | null;
      policy?: PolicyConfig | null;
    }
  ) => Promise<SubmodelPublication>;
  unpublish: (publicationId: string) => Promise<void>;
  refreshPublication: (publicationId: string) => Promise<void>;
  setActivePublication: (publication: SubmodelPublication | null) => void;
  reset: () => void;
}

export function usePublications(
  options: UsePublicationsOptions = {}
): UsePublicationsReturn {
  const { connectionId: defaultConnectionId, onPublished, onError } = options;

  // State
  const [publications, setPublications] = useState<SubmodelPublication[]>([]);
  const [activePublication, setActivePublication] = useState<SubmodelPublication | null>(
    null
  );
  const [isLoading, setIsLoading] = useState(false);
  const [isPublishing, setIsPublishing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Polling ref
  const pollingRef = useRef<boolean>(false);

  // Stop polling
  const stopPolling = useCallback(() => {
    pollingRef.current = false;
  }, []);

  // Load publications
  const loadPublications = useCallback(
    async (connectionId?: string, templateName?: string) => {
      setIsLoading(true);
      setError(null);

      try {
        const response = await listPublications(
          connectionId || defaultConnectionId,
          templateName
        );
        setPublications(response.publications);
      } catch (err) {
        const message = err instanceof Error ? err.message : 'Failed to load publications';
        setError(message);
        onError?.(message);
      } finally {
        setIsLoading(false);
      }
    },
    [defaultConnectionId, onError]
  );

  // Publish a submodel
  const publish = useCallback(
    async (
      connectionId: string,
      templateName: string,
      formData: Record<string, unknown>,
      publishOptions?: {
        templateStatus?: 'published' | 'deprecated';
        templateVersion?: string | null;
        aasId?: string | null;
        submodelId?: string | null;
        policy?: PolicyConfig | null;
      }
    ): Promise<SubmodelPublication> => {
      setIsPublishing(true);
      setError(null);

      try {
        const request: PublishSubmodelRequest = {
          connection_id: connectionId,
          template_name: templateName,
          form_data: formData,
          template_status: publishOptions?.templateStatus || 'published',
          template_version: publishOptions?.templateVersion,
          aas_id: publishOptions?.aasId,
          submodel_id: publishOptions?.submodelId,
          policy: publishOptions?.policy,
        };

        const response = await createPublication(request);
        const publication = response.publication;

        // Add to list
        setPublications((prev) => [publication, ...prev]);
        setActivePublication(publication);

        if (response.queued === false) {
          throw new Error(response.message);
        }

        // Start polling for publication progress
        pollingRef.current = true;
        const finalPublication = await pollPublicationStatus(
          publication.publication_id,
          (pub) => {
            if (!pollingRef.current) return;
            setActivePublication(pub);
            // Update in list
            setPublications((prev) =>
              prev.map((p) =>
                p.publication_id === pub.publication_id ? pub : p
              )
            );
          },
          2000
        );

        stopPolling();
        setIsPublishing(false);

        if (finalPublication.status === 'published') {
          onPublished?.(finalPublication);
        } else if (finalPublication.status === 'failed') {
          const errMsg = 'Publication failed';
          setError(errMsg);
          onError?.(errMsg);
        }

        return finalPublication;
      } catch (err) {
        const message = err instanceof Error ? err.message : 'Failed to publish';
        setError(message);
        setIsPublishing(false);
        onError?.(message);
        throw err;
      }
    },
    [onPublished, onError, stopPolling]
  );

  // Independent cancellations let several rows be withdrawn concurrently.
  const withdrawals = useRef(new Map<string, AbortController>());
  const stopWithdrawals = useCallback(() => {
    withdrawals.current.forEach((request) => request.abort());
    withdrawals.current.clear();
  }, []);

  const unpublish = useCallback(
    async (publicationId: string) => {
      withdrawals.current.get(publicationId)?.abort();
      const request = new AbortController();
      withdrawals.current.set(publicationId, request);
      setError(null);
      const show = (change: Partial<SubmodelPublication>, confirmed = false) => {
        if (request.signal.aborted) return;
        setPublications((prev) =>
          prev.map((p) => (p.publication_id === publicationId ? { ...p, ...change } : p))
        );
        setActivePublication((active) => {
          if (active?.publication_id !== publicationId) return active;
          return confirmed ? null : { ...active, ...change };
        });
      };
      try {
        const response = await deletePublication(publicationId);
        if (request.signal.aborted) return;
        const { status, queued, already_withdrawn: already } = response;
        const rejected = queued === false && !already;
        show({ status }, status === 'unpublished' && !rejected);
        if (rejected || (status !== 'unpublishing' && status !== 'unpublished')) {
          setError(response.message);
          onError?.(response.message);
          return;
        }
        if (status === 'unpublished') return;
        const result = await pollPublicationStatus(
          publicationId,
          (p) => show(p, p.status === 'unpublished'),
          2000,
          60,
          request.signal
        );
        if (request.signal.aborted) return;
        show(result, result.status === 'unpublished');
        if (result.status !== 'unpublished') {
          const message = 'Withdrawal was not confirmed. Check the publication and retry.';
          setError(message);
          onError?.(message);
        }
      } catch (err) {
        if (request.signal.aborted) return;
        const message = err instanceof Error ? err.message : 'Failed to unpublish';
        setError(message);
        onError?.(message);
        throw err;
      } finally {
        if (withdrawals.current.get(publicationId) === request)
          withdrawals.current.delete(publicationId);
      }
    },
    [onError]
  );

  // Refresh a publication's status
  const refreshPublication = useCallback(
    async (publicationId: string) => {
      try {
        const publication = await getPublication(publicationId);

        // Update in list
        setPublications((prev) =>
          prev.map((p) => (p.publication_id === publicationId ? publication : p))
        );

        // Update active if it's the same one
        if (activePublication?.publication_id === publicationId) {
          setActivePublication(publication);
        }
      } catch (err) {
        const message =
          err instanceof Error ? err.message : 'Failed to refresh publication';
        setError(message);
      }
    },
    [activePublication]
  );

  // Reset state
  const reset = useCallback(() => {
    stopPolling();
    stopWithdrawals();
    setPublications([]);
    setActivePublication(null);
    setIsLoading(false);
    setIsPublishing(false);
    setError(null);
  }, [stopPolling, stopWithdrawals]);

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      pollingRef.current = false;
      stopWithdrawals();
    };
  }, [defaultConnectionId, stopWithdrawals]);

  return {
    // State
    publications,
    activePublication,
    isLoading,
    isPublishing,
    error,

    // Actions
    loadPublications,
    publish,
    unpublish,
    refreshPublication,
    setActivePublication,
    reset,
  };
}

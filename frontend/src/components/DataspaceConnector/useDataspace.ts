/**
 * Hook for managing dataspace connection state.
 *
 * Provides state management for connecting to Manufacturing-X / Catena-X
 * dataspaces with polling and error handling.
 */

import { useState, useCallback, useRef, useEffect } from 'react';
import {
  createConnection,
  getConnection,
  deleteConnection,
  reconnectConnection,
  pollConnectionStatus,
  getEnvironments,
  getEDCModes,
  type DataspaceConnection,
  type CreateConnectionResponse,
  type HealthCheckResult,
  type EnvironmentInfo,
  type EDCModeInfo,
  type Environment,
  type EDCMode,
} from '../../services/dataspaceApi';

interface UseDataspaceOptions {
  /**
   * Called when connection status changes.
   */
  onStatusChange?: (connection: DataspaceConnection) => void;
  /**
   * Called when connection succeeds.
   */
  onConnected?: (connection: DataspaceConnection) => void;
  onDisconnected?: () => void;
  /**
   * Called when connection fails.
   */
  onError?: (error: string) => void;
}

interface UseDataspaceReturn {
  // State
  connection: DataspaceConnection | null;
  healthChecks: HealthCheckResult[];
  environments: EnvironmentInfo[];
  edcModes: EDCModeInfo[];
  isConnecting: boolean;
  isDisconnecting: boolean;
  disconnectProgress: string | null;
  adoptConnection: (saved: DataspaceConnection) => void;
  isLoadingConfig: boolean;
  error: string | null;

  // Selected options
  selectedEnvironment: Environment;
  selectedEDCMode: EDCMode;
  bpn: string;
  credentials: Record<string, string>;

  // Actions
  setSelectedEnvironment: (env: Environment) => void;
  setSelectedEDCMode: (mode: EDCMode) => void;
  setBpn: (bpn: string) => void;
  setCredentials: (creds: Record<string, string>) => void;
  connect: () => Promise<void>;
  disconnect: (force?: boolean, unpublishAll?: boolean) => Promise<void>;
  reconnect: () => Promise<void>;
  refreshStatus: () => Promise<void>;
  loadConfig: () => Promise<void>;
  reset: () => void;
}

// Closing the view preserves work. A user cancelling a new POST also
// wants to remove the empty connection if its ID arrives after Cancel.
const CANCEL_CREATION = Symbol('cancel creation');

export function isOnboarding(connection: DataspaceConnection) {
  return [
    'configuring_edc',
    'provisioning_secrets',
    'registering_connector',
    'publishing_self_description',
  ].includes(connection.status);
}

export function useDataspace(options: UseDataspaceOptions = {}): UseDataspaceReturn {
  const { onStatusChange, onConnected, onDisconnected, onError } = options;

  // Connection state
  const [connection, setConnection] = useState<DataspaceConnection | null>(null);
  const [healthChecks, setHealthChecks] = useState<HealthCheckResult[]>([]);
  const [isConnecting, setIsConnecting] = useState(false);
  const [isDisconnecting, setIsDisconnecting] = useState(false);
  const [disconnectProgress, setDisconnectProgress] = useState<string | null>(null);
  const disconnectAttempt = useRef(0);
  const attempts = useRef(0);
  const [error, setError] = useState<string | null>(null);

  // Configuration state
  const [environments, setEnvironments] = useState<EnvironmentInfo[]>([]);
  const [edcModes, setEDCModes] = useState<EDCModeInfo[]>([]);
  const [isLoadingConfig, setIsLoadingConfig] = useState(false);

  // Form state
  const [selectedEnvironment, setSelectedEnvironment] = useState<Environment>('sandbox');
  const [selectedEDCMode, setSelectedEDCMode] = useState<EDCMode>('tractus-x');
  const [bpn, setBpn] = useState('');
  const [credentials, setCredentials] = useState<Record<string, string>>({});

  const pollingRef = useRef<AbortController | null>(null);
  const stopPolling = useCallback((reason?: symbol) => {
    pollingRef.current?.abort(reason);
    pollingRef.current = null;
  }, []);

  // Load configuration (environments and EDC modes)
  const loadConfig = useCallback(async () => {
    setIsLoadingConfig(true);
    try {
      const [envs, modes] = await Promise.all([getEnvironments(), getEDCModes()]);
      setEnvironments(envs);
      setEDCModes(modes);

      // Set defaults
      const defaultEnv = envs.find((e) => e.is_default);
      if (defaultEnv) {
        setSelectedEnvironment(defaultEnv.id);
      }
      const defaultMode = modes.find((m) => m.is_default);
      if (defaultMode) {
        setSelectedEDCMode(defaultMode.id);
      }
    } catch (err) {
      console.error('Failed to load dataspace config:', err);
      // Set fallback defaults
      setEnvironments([
        {
          id: 'sandbox',
          name: 'Sandbox',
          description: 'Local development sandbox',
          requires_bpn: false,
          requires_credentials: false,
          is_default: true,
        },
      ]);
      setEDCModes([
        {
          id: 'tractus-x',
          name: 'Tractus-X EDC',
          description: 'Standard Tractus-X EDC connector',
          is_default: true,
        },
      ]);
    } finally {
      setIsLoadingConfig(false);
    }
  }, []);

  // Every attempt owns its poll. Cancelling an older one must not settle a retry.
  const onboard = useCallback(
    async (submit: () => Promise<CreateConnectionResponse>, creating = false) => {
      stopPolling();
      disconnectAttempt.current++;
      attempts.current = 0;
      setIsDisconnecting(false);
      setDisconnectProgress(null);
      const request = new AbortController();
      pollingRef.current = request;
      setIsConnecting(true);
      setError(null);
      const show = (saved: DataspaceConnection) => {
        if (request.signal.aborted) return;
        setConnection(saved);
        onStatusChange?.(saved);
      };
      try {
        const response = await submit();
        if (request.signal.aborted) {
          if (creating && request.signal.reason === CANCEL_CREATION) {
            // Never withdraw data or force removal. Refusal leaves the saved
            // record available on reload for manual reconciliation.
            try {
              await deleteConnection(response.connection.connection_id, {
                force: false,
                unpublish_all: false,
              });
            } catch {
              console.warn('Cancellation could not be confirmed. Refresh the connection list.');
            }
          }
          return;
        }
        show(response.connection);
        if (response.queued === false) throw new Error(response.message);
        const result = await pollConnectionStatus(
          response.connection.connection_id,
          show,
          2000,
          undefined,
          request.signal
        );
        if (request.signal.aborted) return;
        setConnection(result);
        if (result.status !== 'connected') {
          const message =
            result.status === 'degraded'
              ? 'Some health checks failed. Check the registry and connector, then retry.'
              : 'Connection failed. Check the connector settings and retry.';
          throw new Error(result.error_message || message);
        }
        onConnected?.(result);
      } catch (err) {
        if (request.signal.aborted) return;
        const message = err instanceof Error ? err.message : 'Failed to connect';
        setError(message);
        onError?.(message);
      } finally {
        if (pollingRef.current === request) {
          pollingRef.current = null;
          setIsConnecting(false);
        }
      }
    },
    [onStatusChange, onConnected, onError, stopPolling]
  );

  const adoptConnection = useCallback(
    (saved: DataspaceConnection) => {
      stopPolling();
      disconnectAttempt.current++;
      attempts.current = 0;
      setError(null);
      setDisconnectProgress(null);
      setIsConnecting(false);
      setIsDisconnecting(false);
      setConnection(saved);
      // Listing a connection in progress resumes reads only. A reload must
      // never submit a second job or create a second connection.
      if (isOnboarding(saved)) void onboard(async () => ({ connection: saved, message: '' }));
    },
    [stopPolling, onboard]
  );

  const connect = useCallback(() => {
    // A previous cancellation may still be awaiting DELETE. Until the new
    // POST replies, neither Cancel nor Retry should target the previous ID.
    setConnection(null);
    setHealthChecks([]);
    return onboard(
      () =>
        createConnection({
          environment: selectedEnvironment,
          edc_mode: selectedEDCMode,
          bpn: bpn || undefined,
          credentials: Object.keys(credentials).length > 0 ? credentials : undefined,
        }),
      true
    );
  }, [onboard, selectedEnvironment, selectedEDCMode, bpn, credentials]);

  const reconnect = useCallback(async () => {
    if (connection) await onboard(() => reconnectConnection(connection.connection_id));
  }, [connection, onboard]);

  // Only an explicit user action queues withdrawals. Status checks can
  // finish a previous disconnect but cannot submit or force an operation.
  const disconnect = useCallback(
    async (force = false, unpublishAll = false, finalizeOnly = false) => {
      if (!connection || isDisconnecting) return;
      const attempt = ++disconnectAttempt.current;
      if (!finalizeOnly) attempts.current = 0;
      stopPolling();
      setIsConnecting(false);
      setError(null);
      setIsDisconnecting(true);
      try {
        const result = await deleteConnection(
          connection.connection_id,
          finalizeOnly ? { finalize_only: true } : { force, unpublish_all: unpublishAll }
        );
        if (attempt !== disconnectAttempt.current) return;
        if (result.status === 'disconnected') {
          setConnection(null);
          setHealthChecks([]);
          setDisconnectProgress(null);
          onDisconnected?.();
          return;
        }
        if (result.status !== 'disconnecting') throw new Error(result.message);
        setConnection({ ...connection, status: 'disconnecting' });
        setDisconnectProgress(null);
        if (result.failed_count) throw new Error(result.message);
        if (++attempts.current >= 60) {
          throw new Error('Withdrawal is still pending. Check the worker and retry disconnect.');
        }
        setDisconnectProgress(result.message);
      } catch (err) {
        if (attempt !== disconnectAttempt.current) return;
        const message = err instanceof Error ? err.message : 'Failed to disconnect';
        setDisconnectProgress(null);
        setError(message);
        onError?.(message);
      } finally {
        if (attempt === disconnectAttempt.current) setIsDisconnecting(false);
      }
    },
    [connection, isDisconnecting, stopPolling, onDisconnected, onError]
  );

  useEffect(() => {
    if (connection?.status !== 'disconnecting' || isDisconnecting || error) return;
    const timer = window.setTimeout(
      () => void disconnect(false, false, true),
      attempts.current ? 2000 : 0
    );
    return () => window.clearTimeout(timer);
  }, [connection, isDisconnecting, error, disconnect]);

  const refreshStatus = useCallback(async () => {
    if (!connection) return;

    const attempt = disconnectAttempt.current;
    try {
      const response = await getConnection(connection.connection_id);
      if (attempt !== disconnectAttempt.current) return;
      setConnection(response.connection);
      setHealthChecks(response.health_checks);
      onStatusChange?.(response.connection);
    } catch (err) {
      if (attempt !== disconnectAttempt.current) return;
      const message = err instanceof Error ? err.message : 'Failed to refresh status';
      setError(message);
    }
  }, [connection, onStatusChange]);

  // Reset state
  const reset = useCallback(() => {
    stopPolling(CANCEL_CREATION);
    disconnectAttempt.current++;
    setDisconnectProgress(null);
    setIsDisconnecting(false);
    setConnection(null);
    setHealthChecks([]);
    setIsConnecting(false);
    setError(null);
    setBpn('');
    setCredentials({});
  }, [stopPolling]);

  const cancelRequests = useCallback(() => {
    stopPolling();
    disconnectAttempt.current++;
  }, [stopPolling]);

  useEffect(() => cancelRequests, [cancelRequests]);

  return {
    // State
    connection,
    healthChecks,
    environments,
    edcModes,
    isConnecting,
    isDisconnecting,
    disconnectProgress,
    adoptConnection,
    isLoadingConfig,
    error,

    // Selected options
    selectedEnvironment,
    selectedEDCMode,
    bpn,
    credentials,

    // Actions
    setSelectedEnvironment,
    setSelectedEDCMode,
    setBpn,
    setCredentials,
    connect,
    disconnect,
    reconnect,
    refreshStatus,
    loadConfig,
    reset,
  };
}

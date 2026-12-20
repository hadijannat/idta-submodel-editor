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
  type CreateConnectionRequest,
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
  const adoptConnection = useCallback((saved: DataspaceConnection) => {
    disconnectAttempt.current++;
    attempts.current = 0;
    setError(null);
    setDisconnectProgress(null);
    setIsDisconnecting(false);
    setConnection(saved);
  }, []);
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

  // Polling ref
  const pollingRef = useRef<boolean>(false);

  // Stop polling
  const stopPolling = useCallback(() => {
    pollingRef.current = false;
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

  // Connect to dataspace
  const connect = useCallback(async () => {
    setIsConnecting(true);
    setError(null);

    try {
      const request: CreateConnectionRequest = {
        environment: selectedEnvironment,
        edc_mode: selectedEDCMode,
        bpn: bpn || undefined,
        credentials: Object.keys(credentials).length > 0 ? credentials : undefined,
      };

      const response = await createConnection(request);
      setConnection(response.connection);
      onStatusChange?.(response.connection);

      // Start polling for connection progress
      pollingRef.current = true;
      pollConnectionStatus(
        response.connection.connection_id,
        (conn) => {
          if (!pollingRef.current) return;
          setConnection(conn);
          onStatusChange?.(conn);

          if (conn.status === 'connected') {
            stopPolling();
            setIsConnecting(false);
            onConnected?.(conn);
          } else if (conn.status === 'failed') {
            stopPolling();
            setIsConnecting(false);
            setError(conn.error_message || 'Connection failed');
            onError?.(conn.error_message || 'Connection failed');
          }
        },
        2000
      ).catch((err) => {
        if (pollingRef.current) {
          setError(err.message);
          setIsConnecting(false);
          onError?.(err.message);
        }
      });
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Failed to connect';
      setError(message);
      setIsConnecting(false);
      onError?.(message);
    }
  }, [
    selectedEnvironment,
    selectedEDCMode,
    bpn,
    credentials,
    onStatusChange,
    onConnected,
    onError,
    stopPolling,
  ]);

  // Only an explicit user action queues withdrawals. Status checks can
  // finish a previous disconnect but cannot submit or force an operation.
  const disconnect = useCallback(
    async (force = false, unpublishAll = false, finalizeOnly = false) => {
      if (!connection || isDisconnecting) return;
      const attempt = ++disconnectAttempt.current;
      if (!finalizeOnly) attempts.current = 0;
      stopPolling();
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

  // Reconnect a failed connection
  const reconnect = useCallback(async () => {
    if (!connection) return;

    setIsConnecting(true);
    setError(null);

    try {
      const response = await reconnectConnection(connection.connection_id);
      setConnection(response.connection);
      onStatusChange?.(response.connection);

      // Start polling
      pollingRef.current = true;
      pollConnectionStatus(
        response.connection.connection_id,
        (conn) => {
          if (!pollingRef.current) return;
          setConnection(conn);
          onStatusChange?.(conn);

          if (conn.status === 'connected') {
            stopPolling();
            setIsConnecting(false);
            onConnected?.(conn);
          } else if (conn.status === 'failed') {
            stopPolling();
            setIsConnecting(false);
            setError(conn.error_message || 'Reconnection failed');
            onError?.(conn.error_message || 'Reconnection failed');
          }
        },
        2000
      ).catch((err) => {
        if (pollingRef.current) {
          setError(err.message);
          setIsConnecting(false);
          onError?.(err.message);
        }
      });
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Failed to reconnect';
      setError(message);
      setIsConnecting(false);
      onError?.(message);
    }
  }, [connection, onStatusChange, onConnected, onError, stopPolling]);

  // Refresh connection status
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
    stopPolling();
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

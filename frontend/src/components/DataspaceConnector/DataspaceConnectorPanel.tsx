/**
 * DataspaceConnectorPanel - Main panel for dataspace publishing wizard step.
 *
 * Orchestrates the dataspace connection, publication, and management flow.
 * This is the primary component used in the wizard step 7.
 */

import { useState, useCallback, useEffect } from 'react';
import type { UseFormReturn } from 'react-hook-form';
import type { SubmodelUISchema } from '../../types/ui-schema';
import type { SubmodelFormData } from '../../types/aas-elements';
import { isOnboarding, useDataspace } from './useDataspace';
import { usePublications } from './usePublications';
import OnboardingWizard from './OnboardingWizard';
import ConnectionStatus from './ConnectionStatus';
import PublicationManager from './PublicationManager';
import CatalogBrowser from './CatalogBrowser';
import TransferHistory from './TransferHistory';
import AuditLogViewer from './AuditLogViewer';
import SelfDescription from './SelfDescription';
import {
  listConnections,
  type DataspaceConnection,
  type PolicyConfig,
} from '../../services/dataspaceApi';
import './DataspaceConnector.css';

interface DataspaceConnectorPanelProps {
  templateName: string;
  templateStatus: 'published' | 'deprecated';
  templateVersion?: string | null;
  form: UseFormReturn<SubmodelFormData>;
  schema?: SubmodelUISchema | null;
  onPublished?: () => void;
}

type PanelView = 'loading' | 'onboarding' | 'connected' | 'publishing';
type ConnectedTab = 'publish' | 'catalog' | 'transfers' | 'audit' | 'info';

const TAB_LABELS: Record<ConnectedTab, string> = {
  publish: 'Publish',
  catalog: 'Catalog',
  transfers: 'Transfers',
  audit: 'Audit Log',
  info: 'Connector Info',
};

export default function DataspaceConnectorPanel({
  templateName,
  templateStatus,
  templateVersion,
  form,
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  schema: _schema,
  onPublished,
}: DataspaceConnectorPanelProps) {
  const [view, setView] = useState<PanelView>('loading');
  const [activeTab, setActiveTab] = useState<ConnectedTab>('publish');
  const onDisconnected = useCallback(() => {
    setActiveTab('publish');
    setView('onboarding');
  }, []);
  const {
    connection: activeConnection,
    healthChecks,
    isConnecting,
    isDisconnecting,
    disconnectProgress,
    error: connectionError,
    disconnect,
    reconnect,
    adoptConnection,
    refreshStatus,
  } = useDataspace({ onDisconnected });

  const showConnection = useCallback(
    (saved: DataspaceConnection) => {
      adoptConnection(saved);
      setView('connected');
    },
    [adoptConnection]
  );
  const closing = isDisconnecting || activeConnection?.status === 'disconnecting';
  // Reload the rows after the API has accepted or refused a withdrawal batch.
  const publicationView =
    activeConnection?.status === 'disconnecting'
      ? connectionError
        ? 'retry'
        : 'waiting'
      : 'active';
  const retryable =
    !closing &&
    !isConnecting &&
    activeConnection &&
    (activeConnection.status === 'failed' ||
      activeConnection.status === 'degraded' ||
      (activeConnection.status !== 'connected' && connectionError));
  const canPublish =
    !closing &&
    !isConnecting &&
    activeConnection?.environment === 'sandbox' &&
    activeConnection.status === 'connected';

  const { isPublishing, error: publicationError, publish } = usePublications();

  // Check for existing connections on mount
  useEffect(() => {
    let active = true;
    const checkExistingConnections = async () => {
      try {
        const response = await listConnections(100);
        if (!active) return;
        const saved =
          response.connections.find((c) => c.status === 'disconnecting') ??
          response.connections.find((c) => c.status === 'connected') ??
          response.connections.find(isOnboarding) ??
          response.connections.find((c) => c.status === 'failed' || c.status === 'degraded');
        if (saved) {
          showConnection(saved);
          return;
        }
      } catch (err) {
        console.error('Failed to check existing connections:', err);
      }
      if (active) setView('onboarding');
    };

    void checkExistingConnections();
    return () => {
      active = false;
    };
  }, [showConnection]);

  // Handle publish click
  const handlePublish = useCallback(async () => {
    if (!activeConnection || !canPublish) return;

    const formData = form.getValues();

    // Default policy for now
    const policy: PolicyConfig = {
      access_type: 'membership',
    };

    try {
      setView('publishing');
      const result = await publish(
        activeConnection.connection_id,
        templateName,
        formData as unknown as Record<string, unknown>,
        {
          templateStatus,
          templateVersion,
          policy,
        }
      );
      if (result.status === 'published') onPublished?.();
      setView('connected');
    } catch {
      // Error is handled by the hook
      setView('connected');
    }
  }, [
    activeConnection,
    canPublish,
    form,
    templateName,
    templateStatus,
    templateVersion,
    publish,
    onPublished,
  ]);

  // Handle disconnect
  const handleDisconnect = useCallback(async () => {
    if (
      window.confirm(
        'Withdraw all publications and disconnect? The connection stays saved until each withdrawal is confirmed.'
      )
    ) {
      await disconnect(false, true);
    }
  }, [disconnect]);

  // Handle reconnect
  const handleReconnect = useCallback(() => {
    setView('onboarding');
  }, []);

  // Render loading state
  if (view === 'loading') {
    return (
      <div className="dataspace-connector-panel">
        <div className="dataspace-connector-panel__loading">
          <div className="dataspace-connector-panel__spinner" />
          <p>Checking dataspace connection...</p>
        </div>
      </div>
    );
  }

  // Render onboarding wizard
  if (view === 'onboarding') {
    return (
      <div className="dataspace-connector-panel">
        <div className="dataspace-connector-panel__header">
          <h2>Dataspace Publishing</h2>
          <p className="dataspace-connector-panel__subtitle">
            Try publishing in the local sandbox. External connections support onboarding only.
          </p>
        </div>
        <OnboardingWizard form={form} onConnected={showConnection} />
      </div>
    );
  }

  // Render connected state
  if (view === 'connected' && activeConnection) {
    return (
      <div className="dataspace-connector-panel">
        {/* Compact header with connection status */}
        <div className="dataspace-connector-panel__header dataspace-connector-panel__header--connected">
          <div className="dataspace-connector-panel__header-main">
            <h2>Dataspace</h2>
            <ConnectionStatus status={activeConnection.status} size="sm" />
          </div>
          <div className="dataspace-connector-panel__header-info">
            <span className="dataspace-connector-panel__env-badge">
              {activeConnection.environment === 'sandbox' && 'Sandbox'}
              {activeConnection.environment === 'catena-x-test' && 'Catena-X Test'}
              {activeConnection.environment === 'catena-x-prod' && 'Catena-X Prod'}
              {activeConnection.environment === 'manufacturing-x' && 'Manufacturing-X'}
            </span>
            {activeConnection.bpn && (
              <span className="dataspace-connector-panel__bpn-badge">{activeConnection.bpn}</span>
            )}
          </div>
          <div className="dataspace-connector-panel__header-actions">
            <button
              type="button"
              className="dataspace-connector-panel__btn--icon"
              onClick={() => refreshStatus()}
              disabled={closing || isConnecting}
              aria-label="Refresh Status"
              title="Refresh Status"
            >
              ↻
            </button>
            <button
              type="button"
              className="dataspace-connector-panel__btn--icon dataspace-connector-panel__btn--danger"
              onClick={handleDisconnect}
              disabled={closing && (!connectionError || isDisconnecting)}
              aria-label="Disconnect"
              title="Disconnect"
            >
              ✕
            </button>
          </div>
        </div>

        {(connectionError || retryable) && (
          <div className="dataspace-connector-panel__error" role="alert">
            {connectionError || activeConnection.error_message || 'Connection needs attention.'}
            {retryable && (
              <button type="button" onClick={() => void reconnect()}>
                Retry connection
              </button>
            )}
            {closing && (
              <button type="button" onClick={handleDisconnect} disabled={isDisconnecting}>
                Retry disconnect
              </button>
            )}
          </div>
        )}
        {disconnectProgress && <p role="status">{disconnectProgress}</p>}

        {/* Tab navigation */}
        <div className="dataspace-connector-panel__tabs">
          {(Object.keys(TAB_LABELS) as ConnectedTab[]).map((tab) => (
            <button
              key={tab}
              type="button"
              className={`dataspace-connector-panel__tab ${
                activeTab === tab ? 'dataspace-connector-panel__tab--active' : ''
              }`}
              onClick={() => setActiveTab(tab)}
            >
              {TAB_LABELS[tab]}
            </button>
          ))}
        </div>

        {/* Tab content */}
        <div className="dataspace-connector-panel__tab-content">
          {/* Publish Tab */}
          {activeTab === 'publish' && (
            <div className="dataspace-connector-panel__publish-tab">
              <div className="dataspace-connector-panel__publish-section">
                <h3>Publish Current Submodel</h3>
                <p className="dataspace-connector-panel__publish-desc">
                  {activeConnection.environment === 'sandbox'
                    ? 'Sandbox publication simulates registration and withdrawal. The editor saves the form locally.'
                    : 'Verified external publication and withdrawal are unavailable for this provider.'}
                </p>

                {publicationError && (
                  <div className="dataspace-connector-panel__error">{publicationError}</div>
                )}

                <button
                  type="button"
                  className="dataspace-connector-panel__btn--primary"
                  onClick={handlePublish}
                  disabled={!canPublish || isPublishing || isConnecting}
                >
                  {isPublishing ? 'Publishing...' : 'Publish to Dataspace'}
                </button>
              </div>

              <div className="dataspace-connector-panel__publications">
                <PublicationManager
                  key={activeConnection.connection_id + publicationView}
                  connectionId={activeConnection.connection_id}
                  canWithdraw={!closing && activeConnection.environment === 'sandbox'}
                  onPublish={canPublish ? handlePublish : undefined}
                />
              </div>
            </div>
          )}

          {/* Catalog Tab */}
          {activeTab === 'catalog' && (
            <CatalogBrowser
              connectionId={activeConnection.connection_id}
              onNegotiationComplete={(agreementId) => {
                console.log('Negotiation completed:', agreementId);
                // Switch to transfers tab to show the result
                setActiveTab('transfers');
              }}
            />
          )}

          {/* Transfers Tab */}
          {activeTab === 'transfers' && (
            <TransferHistory connectionId={activeConnection.connection_id} />
          )}

          {/* Audit Log Tab */}
          {activeTab === 'audit' && (
            <AuditLogViewer connectionId={activeConnection.connection_id} />
          )}

          {/* Connector Info Tab */}
          {activeTab === 'info' && (
            <div className="dataspace-connector-panel__info-tab">
              <SelfDescription connectionId={activeConnection.connection_id} />

              {/* Health checks section */}
              {healthChecks.length > 0 && (
                <div className="dataspace-connector-panel__health-section">
                  <h4>Component Health</h4>
                  <div className="dataspace-connector-panel__health-checks">
                    {healthChecks.map((check) => (
                      <div
                        key={check.component}
                        className={`dataspace-connector-panel__health-check ${
                          check.healthy
                            ? 'dataspace-connector-panel__health-check--healthy'
                            : 'dataspace-connector-panel__health-check--unhealthy'
                        }`}
                      >
                        <span className="dataspace-connector-panel__health-icon">
                          {check.healthy ? '\u2713' : '\u2717'}
                        </span>
                        <span className="dataspace-connector-panel__health-name">
                          {check.component}
                        </span>
                        {check.latency_ms && (
                          <span className="dataspace-connector-panel__health-latency">
                            {Math.round(check.latency_ms)}ms
                          </span>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    );
  }

  // Render publishing state
  if (view === 'publishing') {
    return (
      <div className="dataspace-connector-panel">
        <div className="dataspace-connector-panel__publishing">
          <div className="dataspace-connector-panel__spinner" />
          <h3>Publishing Submodel</h3>
          <p>Creating AAS, registering with DTR, and configuring EDC...</p>
        </div>
      </div>
    );
  }

  // Fallback - show reconnect option
  return (
    <div className="dataspace-connector-panel">
      <div className="dataspace-connector-panel__disconnected">
        <span className="dataspace-connector-panel__disconnected-icon">&#9888;</span>
        <h3>Not Connected</h3>
        <p>No active dataspace connection. Connect to a dataspace to publish your submodel.</p>
        <button
          type="button"
          className="dataspace-connector-panel__btn--primary"
          onClick={handleReconnect}
        >
          Connect to Dataspace
        </button>
      </div>
    </div>
  );
}

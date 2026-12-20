/**
 * Tests for OnboardingWizard component.
 */

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, render, screen, waitFor, cleanup } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import OnboardingWizard from '../OnboardingWizard';
import * as dataspaceApi from '../../../services/dataspaceApi';

// Mock the dataspace API
vi.mock('../../../services/dataspaceApi', () => ({
  createConnection: vi.fn(),
  getConnection: vi.fn(),
  deleteConnection: vi.fn(),
  reconnectConnection: vi.fn(),
  pollConnectionStatus: vi.fn(),
  getEnvironments: vi.fn(),
  getEDCModes: vi.fn(),
}));

const mockEnvironments: dataspaceApi.EnvironmentInfo[] = [
  {
    id: 'sandbox',
    name: 'Sandbox',
    description: 'Local development sandbox',
    requires_bpn: false,
    requires_credentials: false,
    is_default: true,
  },
  {
    id: 'catena-x-test',
    name: 'Catena-X Test',
    description: 'Catena-X test environment',
    requires_bpn: true,
    requires_credentials: true,
    is_default: false,
  },
  {
    id: 'catena-x-prod',
    name: 'Catena-X Production',
    description: 'Production environment',
    requires_bpn: true,
    requires_credentials: true,
    is_default: false,
  },
];

const mockEDCModes: dataspaceApi.EDCModeInfo[] = [
  {
    id: 'tractus-x',
    name: 'Tractus-X EDC',
    description: 'Standard Tractus-X EDC connector',
    is_default: true,
  },
  {
    id: 'aas-extension',
    name: 'AAS Extension',
    description: 'AAS Extension mode for direct submodel access',
    is_default: false,
  },
];

const mockConnection: dataspaceApi.DataspaceConnection = {
  connection_id: 'conn-123',
  status: 'connected',
  environment: 'sandbox',
  edc_mode: 'tractus-x',
  bpn: null,
  basyx_url: 'http://basyx:8081',
  dtr_url: 'http://dtr:8082',
  edc_control_url: 'http://edc:8083',
  edc_data_url: 'http://edc:8084',
  progress: 100,
  progress_message: 'Connected',
  error_message: null,
  last_health_check: '2024-01-01T00:00:00Z',
  created_at: '2024-01-01T00:00:00Z',
  updated_at: '2024-01-01T00:00:00Z',
};

describe('OnboardingWizard', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(dataspaceApi.getEnvironments).mockResolvedValue(mockEnvironments);
    vi.mocked(dataspaceApi.getEDCModes).mockResolvedValue(mockEDCModes);
  });

  afterEach(() => {
    cleanup();
  });

  it('should show loading state while fetching config', async () => {
    vi.mocked(dataspaceApi.getEnvironments).mockImplementation(() => new Promise(() => {}));

    render(<OnboardingWizard />);

    expect(screen.getByText('Loading dataspace configuration...')).toBeInTheDocument();
  });

  it('should show environment selection step first', async () => {
    render(<OnboardingWizard />);

    await waitFor(() => {
      expect(screen.getByText('Select Dataspace Environment')).toBeInTheDocument();
    });

    // Should show step indicators - use getAllBy to handle multiple occurrences
    const environmentTexts = screen.getAllByText('Environment');
    expect(environmentTexts.length).toBeGreaterThan(0);
    expect(screen.getByText('EDC Mode')).toBeInTheDocument();
    expect(screen.getByText('Connect')).toBeInTheDocument();
  });

  it('should display all environments', async () => {
    render(<OnboardingWizard />);

    await waitFor(() => {
      expect(screen.getByText('Sandbox')).toBeInTheDocument();
    });

    expect(screen.getByText('Catena-X Test')).toBeInTheDocument();
    expect(screen.getByText('Catena-X Production')).toBeInTheDocument();
  });

  it('should navigate from environment to EDC mode step', async () => {
    const user = userEvent.setup();
    render(<OnboardingWizard />);

    await waitFor(() => {
      expect(screen.getByText('Select Dataspace Environment')).toBeInTheDocument();
    });

    // Click Next
    await user.click(screen.getByRole('button', { name: 'Next' }));

    await waitFor(() => {
      expect(screen.getByText('Choose EDC Integration')).toBeInTheDocument();
    });

    expect(screen.getByText('Tractus-X EDC')).toBeInTheDocument();
    expect(screen.getByText('AAS Extension')).toBeInTheDocument();
  });

  it('should show credentials step for environments requiring them', async () => {
    const user = userEvent.setup();
    render(<OnboardingWizard />);

    await waitFor(() => {
      expect(screen.getByText('Select Dataspace Environment')).toBeInTheDocument();
    });

    // Select Catena-X Test (requires credentials)
    await user.click(screen.getByText('Catena-X Test'));
    await user.click(screen.getByRole('button', { name: 'Next' }));

    // Go to EDC Mode
    await waitFor(() => {
      expect(screen.getByText('Choose EDC Integration')).toBeInTheDocument();
    });

    await user.click(screen.getByRole('button', { name: 'Next' }));

    // Should show credentials step
    await waitFor(() => {
      expect(screen.getByText('Enter Credentials')).toBeInTheDocument();
    });

    expect(screen.getByLabelText('Business Partner Number (BPN)')).toBeInTheDocument();
    expect(screen.getByLabelText('Client ID')).toBeInTheDocument();
    expect(screen.getByLabelText('Client Secret')).toBeInTheDocument();
  });

  it('should validate BPN format', async () => {
    const user = userEvent.setup();
    render(<OnboardingWizard />);

    await waitFor(() => {
      expect(screen.getByText('Select Dataspace Environment')).toBeInTheDocument();
    });

    // Select Catena-X Test
    await user.click(screen.getByText('Catena-X Test'));
    await user.click(screen.getByRole('button', { name: 'Next' }));
    await waitFor(() => {
      expect(screen.getByText('Choose EDC Integration')).toBeInTheDocument();
    });
    await user.click(screen.getByRole('button', { name: 'Next' }));

    await waitFor(() => {
      expect(screen.getByLabelText('Business Partner Number (BPN)')).toBeInTheDocument();
    });

    // Enter invalid BPN
    await user.type(screen.getByLabelText('Business Partner Number (BPN)'), 'INVALID');

    expect(screen.getByText('BPN must start with "BPNL"')).toBeInTheDocument();
  });

  it('should skip credentials step for sandbox environment', async () => {
    vi.mocked(dataspaceApi.createConnection).mockResolvedValue({
      connection: { ...mockConnection, status: 'configuring_edc' },
      message: 'Connection initiated',
    });
    vi.mocked(dataspaceApi.pollConnectionStatus).mockResolvedValue(mockConnection);

    const user = userEvent.setup();
    render(<OnboardingWizard />);

    await waitFor(() => {
      expect(screen.getByText('Select Dataspace Environment')).toBeInTheDocument();
    });

    // Sandbox should be pre-selected as default
    await user.click(screen.getByRole('button', { name: 'Next' }));

    await waitFor(() => {
      expect(screen.getByText('Choose EDC Integration')).toBeInTheDocument();
    });

    // The Connect button should directly trigger connection (no credentials step)
    await user.click(screen.getByRole('button', { name: 'Connect' }));

    await waitFor(() => {
      expect(dataspaceApi.createConnection).toHaveBeenCalled();
    });
  });

  it('should show connecting step with progress', async () => {
    const connectingConnection = {
      ...mockConnection,
      status: 'configuring_edc' as const,
      progress: 50,
      progress_message: 'Configuring EDC connector...',
    };

    vi.mocked(dataspaceApi.createConnection).mockResolvedValue({
      connection: connectingConnection,
      message: 'Connection initiated',
    });
    vi.mocked(dataspaceApi.pollConnectionStatus).mockImplementation(() => new Promise(() => {}));

    const user = userEvent.setup();
    render(<OnboardingWizard />);

    await waitFor(() => {
      expect(screen.getByText('Select Dataspace Environment')).toBeInTheDocument();
    });

    await user.click(screen.getByRole('button', { name: 'Next' }));
    await waitFor(() => {
      expect(screen.getByText('Choose EDC Integration')).toBeInTheDocument();
    });
    await user.click(screen.getByRole('button', { name: 'Connect' }));

    await waitFor(() => {
      expect(screen.getByText('Connecting to Dataspace')).toBeInTheDocument();
    });
  });

  it.each(['cancel', 'unmount'])(
    'handles %s while the server is still assigning a new connection ID',
    async (action) => {
      const connected = vi.fn();
      const user = userEvent.setup();
      let reply!: (result: dataspaceApi.CreateConnectionResponse) => void;
      vi.mocked(dataspaceApi.createConnection).mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            reply = resolve;
          })
      );
      vi.mocked(dataspaceApi.deleteConnection).mockResolvedValue({
        connection_id: mockConnection.connection_id,
        status: 'disconnected',
        unpublished_count: 0,
        message: 'Cancelled',
      });
      const { unmount } = render(<OnboardingWizard onConnected={connected} />);
      await user.click(await screen.findByRole('button', { name: 'Next' }));
      await user.click(await screen.findByRole('button', { name: 'Connect' }));
      if (action === 'cancel')
        await user.click(await screen.findByRole('button', { name: 'Cancel' }));
      unmount();
      await act(async () => reply({ connection: mockConnection, message: 'Created' }));
      expect(dataspaceApi.pollConnectionStatus).not.toHaveBeenCalled();
      expect(connected).not.toHaveBeenCalled();
      if (action === 'cancel') {
        expect(dataspaceApi.deleteConnection).toHaveBeenCalledExactlyOnceWith(
          mockConnection.connection_id,
          { force: false, unpublish_all: false }
        );
      } else {
        expect(dataspaceApi.deleteConnection).not.toHaveBeenCalled();
      }
    }
  );

  it.each(['first', 'last'])(
    'cancels the second connection when the first deletion finishes %s',
    async (order) => {
      const connected = vi.fn();
      const user = userEvent.setup();
      const polls = new Map<string, () => void>();
      const removals = new Map<string, () => void>();
      const poll = vi.mocked(dataspaceApi.pollConnectionStatus);
      const remove = vi.mocked(dataspaceApi.deleteConnection);
      for (const id of ['a', 'b']) {
        const saved = { ...mockConnection, connection_id: id };
        vi.mocked(dataspaceApi.createConnection).mockResolvedValueOnce({
          connection: { ...saved, status: 'configuring_edc' },
          message: 'Started',
        });
        poll.mockImplementationOnce(
          () =>
            new Promise((resolve) => {
              polls.set(id, () => resolve(saved));
            })
        );
        remove.mockImplementationOnce(
          () =>
            new Promise((resolve) => {
              removals.set(id, () =>
                resolve({
                  connection_id: id,
                  status: 'disconnected',
                  unpublished_count: 0,
                  message: 'Cancelled',
                })
              );
            })
        );
      }
      render(<OnboardingWizard onConnected={connected} />);
      const click = async (name: string) => user.click(await screen.findByRole('button', { name }));
      await click('Next');
      await click('Connect');
      await click('Cancel');
      await click('Connect');
      if (order === 'first') await act(async () => removals.get('a')!());
      await click('Cancel');
      expect(remove.mock.calls.map(([id]) => id)).toEqual(['a', 'b']);
      expect(poll.mock.calls.map((args) => args[4]?.aborted)).toEqual([true, true]);
      await act(async () => {
        removals.get('b')!();
        if (order === 'last') removals.get('a')!();
        polls.get('b')!();
        polls.get('a')!();
      });
      expect(connected).not.toHaveBeenCalled();
      expect(screen.getByRole('button', { name: 'Connect' })).toBeEnabled();
    }
  );

  it('should show success message when connected', async () => {
    vi.mocked(dataspaceApi.createConnection).mockResolvedValue({
      connection: mockConnection,
      message: 'Connected',
    });
    vi.mocked(dataspaceApi.pollConnectionStatus).mockResolvedValue(mockConnection);

    const onConnected = vi.fn();
    const user = userEvent.setup();
    render(<OnboardingWizard onConnected={onConnected} />);

    await waitFor(() => {
      expect(screen.getByText('Select Dataspace Environment')).toBeInTheDocument();
    });

    await user.click(screen.getByRole('button', { name: 'Next' }));
    await waitFor(() => {
      expect(screen.getByText('Choose EDC Integration')).toBeInTheDocument();
    });
    await user.click(screen.getByRole('button', { name: 'Connect' }));

    await waitFor(() => {
      expect(screen.getByText('Successfully connected to dataspace!')).toBeInTheDocument();
    });
  });

  it('should show error message on connection failure', async () => {
    const failedConnection = {
      ...mockConnection,
      status: 'failed' as const,
      error_message: 'BaSyx server unavailable',
    };

    vi.mocked(dataspaceApi.createConnection).mockResolvedValue({
      connection: { ...mockConnection, status: 'configuring_edc' },
      message: 'Connection initiated',
    });
    vi.mocked(dataspaceApi.pollConnectionStatus).mockImplementation(async (_id, onProgress) => {
      onProgress?.(failedConnection);
      return failedConnection;
    });

    const user = userEvent.setup();
    render(<OnboardingWizard />);

    await waitFor(() => {
      expect(screen.getByText('Select Dataspace Environment')).toBeInTheDocument();
    });

    await user.click(screen.getByRole('button', { name: 'Next' }));
    await waitFor(() => {
      expect(screen.getByText('Choose EDC Integration')).toBeInTheDocument();
    });
    await user.click(screen.getByRole('button', { name: 'Connect' }));

    // The connection status component should show the error
    await waitFor(() => {
      // Check for error state or error message in the UI
      const errorElements = screen.queryAllByText(/error|failed|unavailable/i);
      expect(errorElements.length).toBeGreaterThan(0);
    });
  });

  it.each(['failed', 'degraded', 'disconnected'] as const)(
    'stops on %s and retries the saved connection',
    async (status) => {
      const problem = { ...mockConnection, status, error_message: 'Check the registry' };
      const started = {
        connection: { ...mockConnection, status: 'configuring_edc' as const },
        message: 'Started',
        queued: true,
      };
      vi.mocked(dataspaceApi.createConnection).mockResolvedValue(started);
      vi.mocked(dataspaceApi.reconnectConnection).mockResolvedValue(started);
      vi.mocked(dataspaceApi.pollConnectionStatus)
        .mockImplementationOnce(async (_id, progress) => {
          progress(problem);
          return problem;
        })
        .mockResolvedValueOnce(mockConnection);

      const onConnected = vi.fn();
      const user = userEvent.setup();
      render(<OnboardingWizard onConnected={onConnected} />);
      await user.click(await screen.findByRole('button', { name: 'Next' }));
      await user.click(screen.getByRole('button', { name: 'Connect' }));
      expect(screen.getByRole('alert')).toHaveTextContent('Check the registry');
      expect(screen.getByRole('button', { name: 'Retry' })).toBeEnabled();
      expect(onConnected).not.toHaveBeenCalled();
      await user.click(screen.getByRole('button', { name: 'Retry' }));
      expect(dataspaceApi.createConnection).toHaveBeenCalledTimes(1);
      expect(dataspaceApi.reconnectConnection).toHaveBeenCalledWith(mockConnection.connection_id);
      expect(onConnected).toHaveBeenCalledExactlyOnceWith(mockConnection);
      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    }
  );

  it('shows each queue refusal immediately, reuses the saved ID and polls only after acceptance', async () => {
    const refusal = {
      queued: false,
      connection: { ...mockConnection, status: 'failed' as const },
      message: 'Broker unavailable',
    };
    vi.mocked(dataspaceApi.createConnection).mockResolvedValue(refusal);
    vi.mocked(dataspaceApi.reconnectConnection)
      .mockResolvedValueOnce({ ...refusal, message: 'Still offline' })
      .mockResolvedValueOnce({ ...refusal, queued: true, message: 'Started' });
    vi.mocked(dataspaceApi.pollConnectionStatus).mockResolvedValue(mockConnection);
    const onConnected = vi.fn();
    const user = userEvent.setup();
    render(<OnboardingWizard onConnected={onConnected} />);
    await user.click(await screen.findByRole('button', { name: 'Next' }));
    await user.click(screen.getByRole('button', { name: 'Connect' }));
    expect(screen.getByRole('alert')).toHaveTextContent('Broker unavailable');
    await user.click(screen.getByRole('button', { name: 'Retry' }));
    expect(screen.getByRole('alert')).toHaveTextContent('Still offline');
    expect(dataspaceApi.pollConnectionStatus).not.toHaveBeenCalled();
    expect(onConnected).not.toHaveBeenCalled();
    await user.click(screen.getByRole('button', { name: 'Retry' }));
    expect(dataspaceApi.createConnection).toHaveBeenCalledTimes(1);
    expect(dataspaceApi.reconnectConnection).toHaveBeenCalledTimes(2);
    expect(dataspaceApi.reconnectConnection).toHaveBeenLastCalledWith(mockConnection.connection_id);
    expect(dataspaceApi.pollConnectionStatus).toHaveBeenCalledTimes(1);
    expect(onConnected).toHaveBeenCalledExactlyOnceWith(mockConnection);
  });

  it('should allow navigation back through steps', async () => {
    const user = userEvent.setup();
    render(<OnboardingWizard />);

    await waitFor(() => {
      expect(screen.getByText('Select Dataspace Environment')).toBeInTheDocument();
    });

    // Go to EDC mode
    await user.click(screen.getByRole('button', { name: 'Next' }));
    await waitFor(() => {
      expect(screen.getByText('Choose EDC Integration')).toBeInTheDocument();
    });

    // Go back
    await user.click(screen.getByRole('button', { name: 'Back' }));
    await waitFor(() => {
      expect(screen.getByText('Select Dataspace Environment')).toBeInTheDocument();
    });
  });

  it('should call onCancel when cancel button is clicked', async () => {
    const onCancel = vi.fn();
    const user = userEvent.setup();
    render(<OnboardingWizard onCancel={onCancel} />);

    await waitFor(() => {
      expect(screen.getByText('Select Dataspace Environment')).toBeInTheDocument();
    });

    await user.click(screen.getByRole('button', { name: 'Cancel' }));

    expect(onCancel).toHaveBeenCalled();
  });

  it('should select different EDC modes', async () => {
    vi.mocked(dataspaceApi.createConnection).mockResolvedValue({
      connection: { ...mockConnection, edc_mode: 'aas-extension' },
      message: 'Connected',
    });
    vi.mocked(dataspaceApi.pollConnectionStatus).mockResolvedValue({
      ...mockConnection,
      edc_mode: 'aas-extension',
    });

    const user = userEvent.setup();
    render(<OnboardingWizard />);

    await waitFor(() => {
      expect(screen.getByText('Select Dataspace Environment')).toBeInTheDocument();
    });

    await user.click(screen.getByRole('button', { name: 'Next' }));

    await waitFor(() => {
      expect(screen.getByText('Choose EDC Integration')).toBeInTheDocument();
    });

    // Select AAS Extension mode
    await user.click(screen.getByText('AAS Extension'));

    await user.click(screen.getByRole('button', { name: 'Connect' }));

    await waitFor(() => {
      expect(dataspaceApi.createConnection).toHaveBeenCalledWith(
        expect.objectContaining({
          edc_mode: 'aas-extension',
        })
      );
    });
  });

  it('should display connection details during connecting step', async () => {
    vi.mocked(dataspaceApi.createConnection).mockResolvedValue({
      connection: { ...mockConnection, status: 'configuring_edc' },
      message: 'Connection initiated',
    });
    vi.mocked(dataspaceApi.pollConnectionStatus).mockImplementation(() => new Promise(() => {}));

    const user = userEvent.setup();
    render(<OnboardingWizard />);

    await waitFor(() => {
      expect(screen.getByText('Select Dataspace Environment')).toBeInTheDocument();
    });

    await user.click(screen.getByRole('button', { name: 'Next' }));
    await waitFor(() => {
      expect(screen.getByText('Choose EDC Integration')).toBeInTheDocument();
    });
    await user.click(screen.getByRole('button', { name: 'Connect' }));

    await waitFor(() => {
      expect(screen.getByText('Connecting to Dataspace')).toBeInTheDocument();
    });

    // Should show selected environment and mode
    expect(screen.getByText('Sandbox')).toBeInTheDocument();
    expect(screen.getByText('Tractus-X EDC')).toBeInTheDocument();
  });
});

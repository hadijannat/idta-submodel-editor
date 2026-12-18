// SPDX-License-Identifier: MPL-2.0
import { StrictMode } from 'react';
import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { getFeatureFlags, updateFeatureFlags } from '../../services/settingsApi';
import type { FeatureFlagsSettings } from '../../services/settingsApi';
import { useDataspaceSwitch } from '../useDataspaceSwitch';
import { pending } from './pending';

vi.mock('../../services/settingsApi', () => ({
  getFeatureFlags: vi.fn(),
  updateFeatureFlags: vi.fn(),
}));

const stored = (dataspace_enabled: boolean): FeatureFlagsSettings => ({
  dataspace_enabled,
  source: 'settings',
});

describe('useDataspaceSwitch', () => {
  const onStored = vi.fn<() => Promise<void>>();

  beforeEach(() => {
    onStored.mockResolvedValue();
    vi.mocked(updateFeatureFlags).mockImplementation(async (update) =>
      stored(update.dataspace_enabled === true)
    );
  });
  afterEach(() => {
    cleanup();
    vi.resetAllMocks();
  });

  it('reports the stored switch once the backend has answered', async () => {
    const read = pending<FeatureFlagsSettings>();
    vi.mocked(getFeatureFlags).mockReturnValue(read.promise);
    const { result } = renderHook(() => useDataspaceSwitch(onStored), { wrapper: StrictMode });
    expect(result.current.enabled).toBeNull();

    await act(async () => read.resolve(stored(true)));

    expect(result.current).toMatchObject({ enabled: true, updating: false, error: null });
  });

  it('stores the value it is given, whatever it last read', async () => {
    vi.mocked(getFeatureFlags).mockResolvedValue(stored(true));
    const { result } = renderHook(() => useDataspaceSwitch(onStored));
    await waitFor(() => expect(result.current.enabled).toBe(true));

    await act(() => result.current.store(true));
    await act(() => result.current.store(false));

    expect(vi.mocked(updateFeatureFlags).mock.calls).toEqual([
      [{ dataspace_enabled: true }],
      [{ dataspace_enabled: false }],
    ]);
    expect(result.current.enabled).toBe(false);
  });

  it('reports the value the backend stored and then refreshes', async () => {
    vi.mocked(getFeatureFlags).mockResolvedValue(stored(false));
    const write = pending<FeatureFlagsSettings>();
    vi.mocked(updateFeatureFlags).mockReturnValue(write.promise);
    const { result } = renderHook(() => useDataspaceSwitch(onStored));
    await waitFor(() => expect(result.current.enabled).toBe(false));

    let storing!: Promise<void>;
    act(() => {
      storing = result.current.store(true);
    });
    expect(result.current.updating).toBe(true);
    expect(onStored).not.toHaveBeenCalled();

    await act(async () => {
      write.resolve(stored(true));
      await storing;
    });

    expect(result.current).toMatchObject({ enabled: true, updating: false, error: null });
    expect(onStored).toHaveBeenCalledTimes(1);
  });

  it('keeps a stored value when an earlier read answers late', async () => {
    const read = pending<FeatureFlagsSettings>();
    vi.mocked(getFeatureFlags).mockReturnValue(read.promise);
    const { result } = renderHook(() => useDataspaceSwitch(onStored));

    await act(() => result.current.store(true));
    await act(async () => read.resolve(stored(false)));

    expect(result.current.enabled).toBe(true);
  });

  it('leaves the switch unknown when it cannot be read', async () => {
    vi.mocked(getFeatureFlags).mockRejectedValue(new Error('offline'));
    const { result } = renderHook(() => useDataspaceSwitch(onStored));

    await act(async () => {});

    expect(result.current).toMatchObject({ enabled: null, error: null });
  });

  it('reports a refused change and keeps the value it had', async () => {
    vi.mocked(getFeatureFlags).mockResolvedValue(stored(false));
    vi.mocked(updateFeatureFlags).mockRejectedValue(new Error('Failed to update feature flags'));
    const { result } = renderHook(() => useDataspaceSwitch(onStored));
    await waitFor(() => expect(result.current.enabled).toBe(false));

    await act(() => result.current.store(true));

    expect(result.current).toMatchObject({
      enabled: false,
      updating: false,
      error: 'Failed to update feature flags',
    });
    expect(onStored).not.toHaveBeenCalled();
  });
});

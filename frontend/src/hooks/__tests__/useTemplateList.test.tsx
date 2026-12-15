import { StrictMode } from 'react';
import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { listTemplates, refreshTemplateCache } from '../../services/api';
import type { TemplateListResponse } from '../../types/ui-schema';
import { useTemplateList } from '../useTemplateList';

vi.mock('../../services/api', () => ({
  listTemplates: vi.fn(),
  refreshTemplateCache: vi.fn(),
}));

const available: TemplateListResponse = {
  templates: [
    { name: 'Nameplate', path: 'nameplate', url: '', title: null, idta_number: null, sha: null },
  ],
  total: 1,
  cached: true,
};
const empty = { templates: [], total: 0, cached: false };

function pending<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: Error) => void;
  const promise = new Promise<T>((success, failure) => {
    resolve = success;
    reject = failure;
  });
  return { promise, resolve, reject };
}

async function tick(ms = 0) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

describe('useTemplateList', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.mocked(listTemplates).mockResolvedValue(available);
    vi.mocked(refreshTemplateCache).mockResolvedValue({ cleared: 1 });
  });
  afterEach(() => {
    cleanup();
    vi.resetAllMocks();
    vi.useRealTimers();
  });

  it('loads once on mount and waits for a pause in typing before searching', async () => {
    const { result } = renderHook(
      () => useTemplateList({ initialSearch: 'Name', status: 'published' }),
      { wrapper: StrictMode }
    );
    await tick();
    expect(listTemplates).toHaveBeenCalledWith(
      'Name',
      undefined,
      'published',
      expect.any(AbortSignal)
    );
    await tick(300);
    expect(listTemplates).toHaveBeenCalledTimes(1);
    act(() => result.current.setSearch('Nam'));
    await tick(210);
    act(() => result.current.setSearch('N'));
    await tick(299);
    expect(result.current).toMatchObject({ loading: true, error: null, ...empty });
    expect(listTemplates).toHaveBeenCalledTimes(1);
    await tick(1);
    expect(listTemplates).toHaveBeenCalledTimes(2);
    expect(listTemplates).toHaveBeenLastCalledWith(
      'N',
      undefined,
      'published',
      expect.any(AbortSignal)
    );
    expect(result.current).toMatchObject({ ...available, loading: false });
  });

  it('cancels an active list read on edit, manual reload and unmount', async () => {
    const requests = [
      pending<TemplateListResponse>(),
      pending<TemplateListResponse>(),
      pending<TemplateListResponse>(),
    ];
    for (const request of requests) vi.mocked(listTemplates).mockReturnValueOnce(request.promise);
    const { result, unmount } = renderHook(() => useTemplateList());
    await tick();
    const calls = vi.mocked(listTemplates).mock.calls;
    expect(calls[0][3]?.aborted).toBe(false);
    act(() => result.current.setSearch('new'));
    expect(calls[0][3]?.aborted).toBe(true);
    await tick(300);
    expect(calls[1][3]?.aborted).toBe(false);
    act(() => {
      void result.current.reload();
    });
    expect(calls[1][3]?.aborted).toBe(true);
    expect(calls[2][3]?.aborted).toBe(false);
    unmount();
    expect(calls[2][3]?.aborted).toBe(true);
    await act(async () => {
      for (const request of requests) request.resolve(available);
    });
  });

  it.each(['success', 'failure'])(
    'ignores a late %s after the user clears the search',
    async (outcome) => {
      const stale = pending<TemplateListResponse>();
      vi.mocked(listTemplates).mockReturnValueOnce(stale.promise);
      const { result } = renderHook(() => useTemplateList({ initialSearch: 'missing' }));
      await tick();
      act(() => result.current.setSearch(''));
      await tick(300);
      expect(result.current).toMatchObject({ ...available, search: '', loading: false });
      await act(async () => {
        if (outcome === 'success') stale.resolve(empty);
        else stale.reject(new Error('old search'));
      });
      expect(result.current).toMatchObject({ ...available, error: null, loading: false });
    }
  );

  it('ignores a response that lands during the debounce for the next search', async () => {
    const stale = pending<TemplateListResponse>();
    vi.mocked(listTemplates).mockReturnValueOnce(stale.promise).mockResolvedValueOnce(empty);
    const { result } = renderHook(() => useTemplateList());
    await tick();
    act(() => result.current.setSearch('missing'));
    await act(async () => stale.resolve(available));
    expect(result.current).toMatchObject({ ...empty, loading: true });
    await tick(300);
    expect(result.current).toMatchObject({ ...empty, loading: false });
  });

  it('keeps the active status filter when an earlier request finishes', async () => {
    const stale = pending<TemplateListResponse>();
    vi.mocked(listTemplates).mockReturnValueOnce(stale.promise);
    const { result, rerender } = renderHook(
      (status: 'all' | 'published') => useTemplateList({ status }),
      { initialProps: 'all' as 'published' | 'all' }
    );
    await tick();
    rerender('published');
    await tick();
    expect(listTemplates).toHaveBeenLastCalledWith(
      '',
      undefined,
      'published',
      expect.any(AbortSignal)
    );
    await act(async () => stale.resolve(empty));
    expect(result.current).toMatchObject({ ...available, loading: false });
  });

  it('does not reload an old query after a cache refresh finishes', async () => {
    const refreshing = pending<{ cleared: number }>();
    vi.mocked(refreshTemplateCache).mockReturnValueOnce(refreshing.promise);
    const { result } = renderHook(() => useTemplateList());
    await tick();
    act(() => {
      void result.current.refresh();
    });
    act(() => result.current.setSearch('new'));
    await tick(300);
    await act(async () => refreshing.resolve({ cleared: 1 }));
    expect(listTemplates).toHaveBeenCalledTimes(2);
    expect(listTemplates).toHaveBeenLastCalledWith(
      'new',
      undefined,
      undefined,
      expect.any(AbortSignal)
    );
    expect(result.current).toMatchObject({ ...available, error: null, loading: false });
  });

  it('keeps a failed refresh separate from an empty successful list', async () => {
    const { result } = renderHook(() => useTemplateList());
    await tick();
    vi.mocked(refreshTemplateCache).mockRejectedValueOnce(new Error('cache unavailable'));
    await act(() => result.current.refresh());
    expect(result.current).toMatchObject({ ...empty, loading: false, error: 'cache unavailable' });
    expect(listTemplates).toHaveBeenCalledTimes(1);
    vi.mocked(listTemplates).mockResolvedValueOnce(empty);
    await act(() => result.current.reload());
    expect(result.current).toMatchObject({ ...empty, loading: false, error: null });
    expect(refreshTemplateCache).toHaveBeenCalledTimes(1);
  });

  it('discards late results while automatic loading is turned off', async () => {
    const stale = pending<TemplateListResponse>();
    vi.mocked(listTemplates).mockReturnValueOnce(stale.promise);
    const { result, rerender } = renderHook((autoLoad: boolean) => useTemplateList({ autoLoad }), {
      initialProps: true,
    });
    await tick();
    rerender(false);
    await act(async () => stale.resolve(available));
    expect(result.current).toMatchObject({ ...empty, loading: false, error: null });
    rerender(true);
    await tick();
    expect(result.current).toMatchObject({ ...available, loading: false, error: null });
  });

  it('lets a manual reload replace a pending timer and recover from an error', async () => {
    const { result } = renderHook(() => useTemplateList());
    await tick();
    act(() => result.current.setSearch('new'));
    vi.mocked(listTemplates).mockRejectedValueOnce(new Error('offline'));
    await act(() => result.current.reload());
    await tick(300);
    expect(result.current).toMatchObject({ ...empty, error: 'offline', loading: false });
    await act(() => result.current.reload());
    expect(listTemplates).toHaveBeenCalledTimes(3);
    expect(refreshTemplateCache).not.toHaveBeenCalled();
    expect(result.current).toMatchObject({ ...available, loading: false, error: null });
  });

  it('does not start a new load after unmounting during a refresh', async () => {
    const { result, unmount } = renderHook(() => useTemplateList({ autoLoad: false }));
    act(() => result.current.setSearch('Name'));
    await tick(500);
    expect(result.current.loading).toBe(false);
    expect(listTemplates).not.toHaveBeenCalled();
    await act(() => result.current.refresh());
    expect(listTemplates).toHaveBeenCalledWith(
      'Name',
      undefined,
      undefined,
      expect.any(AbortSignal)
    );
    const late = pending<{ cleared: number }>();
    vi.mocked(refreshTemplateCache).mockReturnValueOnce(late.promise);
    act(() => {
      void result.current.refresh();
    });
    unmount();
    await act(async () => late.resolve({ cleared: 1 }));
    expect(listTemplates).toHaveBeenCalledTimes(1);
  });
});

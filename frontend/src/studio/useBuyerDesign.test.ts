import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { profile } from '../../tests/buyerFixtures';
import { quickStarts } from '../../tests/studioFixtures';
import { download } from './downloads';
import { designPending } from './desktop';
import { useBuyerDesign } from './useBuyerDesign';
import type { BuyerRequest } from './types';

const desktop = vi.hoisted(() => ({ confirmsFileSave: false, designPending: vi.fn() }));
vi.mock('./desktop', () => desktop);
vi.mock('./downloads', () => ({ download: vi.fn() }));
vi.mock('./storage', () => ({ savedBuyers: async () => [] }));
vi.mock('./api', () => ({
  validateBuyer: async (buyer: BuyerRequest) => ({ buyer, data: JSON.stringify(buyer) }),
}));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

it.each([
  { native: false, ok: true, dirty: true },
  { native: true, ok: false, dirty: true },
  { native: true, ok: true, dirty: false },
])(
  'guards an unsaved request after output with native=$native ok=$ok',
  async ({ native, ok, dirty }) => {
    desktop.confirmsFileSave = native;
    vi.mocked(download).mockResolvedValue(ok);
    const close = vi.fn();
    const { result, unmount } = renderHook(() =>
      useBuyerDesign({ catalogue: quickStarts, profiles: [], close, start: vi.fn(), save: vi.fn() })
    );
    act(() => result.current.change({ ...profile(), name: 'Valve order' }));
    expect(designPending).toHaveBeenLastCalledWith(true);
    act(() => result.current.review());
    await waitFor(() => expect(result.current.issued).toBe(true));
    act(() => result.current.persist('download'));
    await waitFor(() => expect(result.current.busy).toBeUndefined());
    expect(download).toHaveBeenCalledOnce();
    expect(result.current.dirty).toBe(dirty);
    const event = new Event('beforeunload', { cancelable: true });
    window.dispatchEvent(event);
    expect(event.defaultPrevented).toBe(dirty);
    act(() => result.current.leave());
    expect(close).toHaveBeenCalledTimes(dirty ? 0 : 1);
    expect(!!result.current.pending).toBe(dirty);
    unmount();
    expect(designPending).toHaveBeenLastCalledWith(false);
    expect(window.dispatchEvent(new Event('beforeunload', { cancelable: true }))).toBe(true);
  }
);

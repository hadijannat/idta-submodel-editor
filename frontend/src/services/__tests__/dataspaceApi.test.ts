// SPDX-License-Identifier: MPL-2.0
import { afterEach, describe, expect, it, vi } from 'vitest';
import { pollConnectionStatus, updatePublication } from '../dataspaceApi';

const request = { connection_id: 'sandbox', template_name: 'Nameplate', form_data: { model: 'B' } };

describe('updatePublication', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('distinguishes refusal from a completed update even when both report published', async () => {
    const saved = { publication_id: 'saved', status: 'published' };
    const refusal = { ...saved, queued: false, message: 'Queue unavailable. Retry the update.' };
    const accepted = { ...saved, queued: true, message: 'Update submitted.' };
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(Response.json(refusal))
      .mockResolvedValueOnce(Response.json(accepted));
    vi.stubGlobal('fetch', fetch);

    await expect(updatePublication('saved', request)).rejects.toThrow(refusal.message);
    await expect(updatePublication('saved', request)).resolves.toMatchObject(accepted);
    expect(fetch).toHaveBeenCalledTimes(2);
  });
});

describe('pollConnectionStatus', () => {
  afterEach(() => vi.unstubAllGlobals());

  it.each(['failed', 'degraded', 'disconnected', 'disconnecting', 'not_connected'])(
    'stops polling when the connection is %s',
    async (status) => {
      const connection = { connection_id: 'saved', status };
      const fetch = vi.fn().mockResolvedValue(Response.json({ connection }));
      vi.stubGlobal('fetch', fetch);
      const progress = vi.fn();
      await expect(pollConnectionStatus('saved', progress, 1, 1)).resolves.toEqual(connection);
      expect(fetch).toHaveBeenCalledOnce();
      expect(progress).toHaveBeenCalledExactlyOnceWith(connection);
    }
  );

  it('stops issuing requests when cancelled', async () => {
    const controller = new AbortController();
    const fetch = vi.fn();
    vi.stubGlobal('fetch', fetch);
    controller.abort();
    await expect(
      pollConnectionStatus('saved', vi.fn(), 1, 1, controller.signal)
    ).rejects.toMatchObject({ name: 'AbortError' });
    expect(fetch).not.toHaveBeenCalled();
  });
});

// SPDX-License-Identifier: MPL-2.0
import { afterEach, describe, expect, it, vi } from 'vitest';
import { updatePublication } from '../dataspaceApi';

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

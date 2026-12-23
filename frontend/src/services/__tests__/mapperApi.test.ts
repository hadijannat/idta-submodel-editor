// SPDX-License-Identifier: MPL-2.0
import { afterEach, describe, expect, it, vi } from 'vitest';
import { profileMapperFile } from '../mapperApi';

describe('profileMapperFile', () => {
  afterEach(() => vi.unstubAllGlobals());

  const upload = () => profileMapperFile(new File(['x'], 'a.xlsx'));

  it('shows the reason that the server gives', async () => {
    const answer = { code: 'BAD_REQUEST', message: 'The file could not be read.' };
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json(answer, { status: 400 })));

    await expect(upload()).rejects.toMatchObject({ message: answer.message, status: 400 });
  });

  it('keeps its own text when the answer is not from the application', async () => {
    const answer = new Response('<html>Bad gateway</html>', { status: 502 });
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(answer));

    await expect(upload()).rejects.toMatchObject({ message: 'Profile failed', status: 502 });
  });
});

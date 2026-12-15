import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import PlantLinks from './PlantLinks';
import type { FilePart } from './types';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it('cancels the AutomationML file request when its link panel goes away', async () => {
  const file: FilePart = {
    path: '/project.aml',
    media: 'model/vnd.automationml+xml',
    data: btoa('<CAEXFile/>'),
    size: 11,
    role: 'file',
    sha256: 'a'.repeat(64),
  };
  const upload = vi.fn(
    (_url: string, init: RequestInit) =>
      new Promise<Response>((_, reject) => {
        init.signal!.addEventListener('abort', () => reject(init.signal!.reason), { once: true });
      })
  );
  vi.stubGlobal('fetch', upload);
  const mutate = vi.fn();
  const view = render(
    <PlantLinks
      file={file}
      index={0}
      sm={{ id: 'urn:sub', modelType: 'Submodel' }}
      mutate={mutate}
    />
  );
  fireEvent.click(screen.getByRole('button', { name: 'Find IDs in this file' }));
  expect(upload).toHaveBeenCalledTimes(1);
  const [url, init] = upload.mock.calls[0];
  expect(url).toMatch(/open\?purpose=plant$/);
  expect(init.signal?.aborted).toBe(false);
  view.unmount();
  expect(init.signal?.aborted).toBe(true);
  await expect(upload.mock.results[0].value).rejects.toMatchObject({ name: 'AbortError' });
  expect(mutate).not.toHaveBeenCalled();
});

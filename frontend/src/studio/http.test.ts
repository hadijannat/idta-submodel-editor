import { afterEach, describe, expect, it, vi } from 'vitest';

async function library(desktop = false) {
  vi.resetModules();
  vi.stubEnv('VITE_API_URL', 'https://service.test/');
  vi.stubEnv('VITE_STUDIO_STANDALONE', desktop ? '1' : '0');
  return (await import('./api')).getTemplateLibrary;
}

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe('Studio HTTP', () => {
  it.each([false, true])('keeps credentials local in standalone mode %s', async (desktop) => {
    const load = await library(desktop);
    const send = vi.fn(async () => Response.json({ entries: [] }));
    vi.stubGlobal('fetch', send);
    const { signal } = new AbortController();
    const remove = vi.spyOn(signal, 'removeEventListener');
    await load(signal);
    expect(send).toHaveBeenCalledWith(
      (desktop ? '' : 'https://service.test') + '/api/studio/catalogue',
      expect.objectContaining({ credentials: desktop ? 'same-origin' : 'omit' })
    );
    expect(remove).toHaveBeenCalledWith('abort', expect.any(Function));
  });

  it('does not send an already cancelled request', async () => {
    const load = await library();
    const send = vi.fn(async () => Response.json({ entries: [] }));
    vi.stubGlobal('fetch', send);
    await expect(load(AbortSignal.abort())).rejects.toMatchObject({ name: 'AbortError' });
    expect(send).not.toHaveBeenCalled();
  });

  it('discards a response when cancellation wins during decoding', async () => {
    const load = await library();
    const task = new AbortController();
    vi.stubGlobal('fetch', async () => ({
      ok: true,
      json: async () => {
        task.abort();
        return { entries: [] };
      },
    }));
    await expect(load(task.signal)).rejects.toMatchObject({ name: 'AbortError' });
  });

  it('distinguishes cancellation from a timeout and releases both timers', async () => {
    const load = await library();
    vi.useFakeTimers();
    vi.stubGlobal(
      'fetch',
      (_url: string, { signal }: { signal: AbortSignal }) =>
        new Promise((_resolve, reject) => {
          signal.addEventListener('abort', () => reject(signal.reason));
        })
    );
    const task = new AbortController();
    const cancelled = load(task.signal);
    task.abort();
    await expect(cancelled).rejects.toMatchObject({ name: 'AbortError' });
    expect(vi.getTimerCount()).toBe(0);
    const timedOut = expect(load(new AbortController().signal)).rejects.toThrow('timed out');
    await vi.advanceTimersByTimeAsync(90000);
    await timedOut;
    expect(vi.getTimerCount()).toBe(0);
  });

  it('keeps the draft recovery hint on a network failure', async () => {
    const load = await library();
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('offline')));
    await expect(load(new AbortController().signal)).rejects.toThrow('Your draft is unchanged');
  });
});

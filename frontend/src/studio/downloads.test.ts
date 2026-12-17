import { afterEach, describe, expect, it, vi } from 'vitest';

async function configure(standalone: boolean) {
  vi.resetModules();
  vi.stubEnv('VITE_STUDIO_STANDALONE', standalone ? '1' : '0');
  const write = vi.fn();
  const status = vi.fn();
  const print = vi.fn();
  vi.stubGlobal('webkit', {
    messageHandlers: {
      saveFile: { postMessage: write },
      persistence: { postMessage: status },
      printReport: { postMessage: print },
    },
  });
  const create = vi.fn<typeof URL.createObjectURL>(() => 'blob:test');
  const revoke = vi.fn();
  vi.stubGlobal(
    'URL',
    class extends URL {
      static createObjectURL = create;
      static revokeObjectURL = revoke;
    }
  );
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
  const bridge = await import('./desktop');
  const files = await import('./downloads');
  return { write, status, print, create, revoke, click, ...bridge, ...files };
}

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe('file output', () => {
  it('ignores a WebKit object in a normal browser and only requests a download', async () => {
    const client = await configure(false);
    const print = vi.spyOn(window, 'print').mockImplementation(() => {});
    vi.useFakeTimers();
    client.designPending(true);
    client.persistenceStatus('saving');
    client.printReport();
    expect(client.confirmsFileSave).toBe(false);
    expect(await client.saveJson('order.json', { item: '水' })).toBe(true);
    expect(client.create.mock.calls[0][0]).toMatchObject({ type: 'application/json' });
    expect(client.click).toHaveBeenCalledOnce();
    expect(client.click.mock.instances[0]).toMatchObject({ download: 'order.json' });
    expect(document.querySelector('a[download]')).toBeNull();
    expect(client.revoke).not.toHaveBeenCalled();
    vi.advanceTimersByTime(30000);
    expect(client.revoke).toHaveBeenCalledWith('blob:test');
    expect(print).toHaveBeenCalledOnce();
    expect(client.print).not.toHaveBeenCalled();
    expect(client.status).not.toHaveBeenCalled();
    expect(client.write).not.toHaveBeenCalled();
  });

  it('releases the URL and anchor even if the click fails', async () => {
    const client = await configure(false);
    vi.useFakeTimers();
    client.click.mockImplementation(() => {
      throw new Error('blocked');
    });
    await expect(client.download('item.txt', 'item')).rejects.toThrow('blocked');
    expect(document.querySelector('a[download]')).toBeNull();
    vi.runAllTimers();
    expect(client.revoke).toHaveBeenCalledWith('blob:test');
  });

  it('sends exact bytes to the Mac and only accepts a confirmed write', async () => {
    const client = await configure(true);
    expect(client.confirmsFileSave).toBe(true);
    client.write
      .mockResolvedValueOnce(false)
      .mockRejectedValueOnce(new Error('unavailable'))
      .mockResolvedValueOnce('true')
      .mockResolvedValueOnce(true);
    for (const result of [false, false, false, true]) {
      expect(await client.download('valve.aasx', new Uint8Array([0, 255, 80]))).toBe(result);
    }
    expect(client.write).toHaveBeenCalledTimes(4);
    expect(client.write).toHaveBeenCalledWith({ name: 'valve.aasx', data: 'AP9Q' });
    expect(client.create).not.toHaveBeenCalled();
    expect(client.click).not.toHaveBeenCalled();
    client.designPending(true);
    client.persistenceStatus('saving');
    client.persistenceStatus('error');
    client.persistenceStatus('saved');
    client.designPending(false);
    expect(client.status.mock.calls.flat()).toEqual([
      'buyer-edit',
      'saving',
      'error',
      'saved',
      'buyer-clean',
    ]);
    client.printReport();
    expect(client.print).toHaveBeenCalledWith('report');
  });
});

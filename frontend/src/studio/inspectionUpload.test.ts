// @vitest-environment node
import { afterEach, describe, expect, it, vi } from 'vitest';
import { profile } from '../../tests/buyerFixtures';
import { catalogue, original, product, sample } from '../../tests/inspectionFixtures';
import { inspectDelivery } from './api';
import { BuyerProblem } from './buyerRequest';
import { verifyInspection } from './receipt';

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('inspection upload and cancellation', () => {
  it.each(['original', 'product'])('skips hashing a cancelled %s read', async (step) => {
    const controller = new AbortController();
    const order = original(profile());
    const model = new File(['{}'], 'pump.aasx');
    const current = step === 'original' ? order : model;
    const read = current.arrayBuffer.bind(current);
    const digest = vi.spyOn(crypto.subtle, 'digest');
    vi.spyOn(current, 'arrayBuffer').mockImplementation(async () => {
      digest.mockClear();
      controller.abort();
      return read();
    });
    await expect(
      verifyInspection(sample(), order, model, controller.signal, catalogue)
    ).rejects.toMatchObject({ name: 'AbortError' });
    expect(digest).not.toHaveBeenCalled();
  });

  it('stops between the raw order hash and the request fingerprint', async () => {
    const controller = new AbortController();
    const run = crypto.subtle.digest.bind(crypto.subtle);
    const digest = vi
      .spyOn(crypto.subtle, 'digest')
      .mockImplementationOnce(async (algorithm, data) => {
        controller.abort();
        return run(algorithm, data);
      });
    await expect(
      verifyInspection(sample(), original(profile()), product, controller.signal, catalogue)
    ).rejects.toMatchObject({ name: 'AbortError' });
    expect(digest).toHaveBeenCalledTimes(1);
  });

  it('rejects oversized or malformed choices before uploading anything', async () => {
    const send = vi.fn();
    vi.stubGlobal('fetch', send);
    const signal = new AbortController().signal;
    for (const request of [
      new File(['{}'], 'order.txt'),
      new File(['x'.repeat(65537)], 'order.json'),
    ]) {
      await expect(inspectDelivery(request, product, signal, catalogue)).rejects.toThrow(
        BuyerProblem
      );
    }
    await expect(
      inspectDelivery(original(profile()), new File(['x'], 'bad.exe'), signal, catalogue)
    ).rejects.toThrow(BuyerProblem);
    expect(send).not.toHaveBeenCalled();
  });

  it('a delayed response after cancellation cannot return a verdict', async () => {
    const controller = new AbortController();
    vi.stubGlobal('fetch', async () => {
      controller.abort();
      return Response.json(sample());
    });
    await expect(
      inspectDelivery(original(profile()), product, controller.signal, catalogue)
    ).rejects.toMatchObject({ name: 'AbortError' });
  });
});

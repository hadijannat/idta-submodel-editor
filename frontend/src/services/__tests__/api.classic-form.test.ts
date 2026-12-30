// SPDX-License-Identifier: MPL-2.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  checkConformanceForTemplate,
  exportAsAasx,
  exportAsJson,
  exportAsPdf,
  validateFormData,
  verifyExport,
} from '../api';

const form = { elements: {} };
const calls = {
  aasx: () => exportAsAasx('Drive', form),
  xml: () => exportAsAasx('Drive', form, undefined, undefined, undefined, 'aasx-xml'),
  package31: () => exportAsAasx('Drive', form, undefined, undefined, undefined, 'aasx-json-3.1'),
  json: () => exportAsJson('Drive', form),
  json31: () => exportAsJson('Drive', form, undefined, undefined, undefined, 'json-3.1'),
  pdf: () => exportAsPdf('Drive', form),
  validation: () => validateFormData('Drive', form),
  conformance: () => checkConformanceForTemplate('Drive', form),
  verification: () => verifyExport('Drive', form),
};

function result(version?: string) {
  const headers = new Headers({ 'Content-Type': 'application/json' });
  if (version !== undefined) headers.set('classic-form-version', version);
  const response = new Response('{"valid":true}', { headers });
  const blob = vi.spyOn(response, 'blob');
  const json = vi.spyOn(response, 'json');
  const cancel = vi.spyOn(response.body!, 'cancel');
  vi.mocked(fetch).mockResolvedValueOnce(response);
  return { blob, json, cancel };
}

describe('Classic form compatibility', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', vi.fn());
    vi.stubGlobal('URL', class extends URL {
      static createObjectURL = vi.fn(() => 'blob:example');
      static revokeObjectURL = vi.fn();
    });
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it.each(Object.keys(calls) as (keyof typeof calls)[])(
    'refuses a successful %s response with missing, unknown or ambiguous support',
    async name => {
      for (const version of [undefined, '2', '1, 1']) {
        const { blob, json, cancel } = result(version);
        await expect(calls[name]()).rejects.toThrow('Save the draft');
        expect(cancel).toHaveBeenCalledOnce();
        expect(blob).not.toHaveBeenCalled();
        expect(json).not.toHaveBeenCalled();
        expect(URL.createObjectURL).not.toHaveBeenCalled();
        expect(HTMLAnchorElement.prototype.click).not.toHaveBeenCalled();
      }
    }
  );

  it('checks the actual download after validation and accepts a compatible retry', async () => {
    result('1');
    await expect(calls.validation()).resolves.toEqual({ valid: true });
    result();
    await expect(calls.xml()).rejects.toThrow('compatible versions');
    expect(URL.createObjectURL).not.toHaveBeenCalled();
    result('1');
    await calls.xml();
    expect(HTMLAnchorElement.prototype.click).toHaveBeenCalledOnce();
    expect(URL.revokeObjectURL).toHaveBeenCalledOnce();
    result('1');
    expect((await calls.verification()).size).toBeGreaterThan(0);
  });

  it('preserves rejection details from an older service', async () => {
    const details = { message: 'A required link is missing' };
    vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify(details), {
      status: 422, headers: { 'Content-Type': 'application/json' },
    }));
    await expect(calls.json()).rejects.toMatchObject({ status: 422, details });
    expect(URL.createObjectURL).not.toHaveBeenCalled();
  });
});

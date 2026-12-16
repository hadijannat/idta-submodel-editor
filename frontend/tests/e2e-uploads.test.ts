// @vitest-environment node
import { once } from 'node:events';
import { createServer } from 'node:http';
import { request } from '@playwright/test';
import { expect, it } from 'vitest';
import { APIClient } from '../e2e/helpers/api-client';

it('sends binary PDF and AASX uploads with their original form fields', async () => {
  const uploads: { url?: string; body: Response }[] = [];
  const server = createServer((req, res) => {
    const chunks: Buffer[] = [];
    req.on('data', (chunk) => chunks.push(chunk));
    req.on('end', () => {
      const body = new Response(Buffer.concat(chunks), {
        headers: { 'Content-Type': req.headers['content-type'] ?? '' },
      });
      uploads.push({ url: req.url, body });
      res.end('{}');
    });
  });
  const context = await request.newContext();
  try {
    server.listen(0, '127.0.0.1');
    await once(server, 'listening');
    const address = server.address();
    if (!address || typeof address === 'string') throw Error('Expected local TCP server');
    const api = new APIClient(context, 'http://127.0.0.1:' + address.port);
    const bytes = Buffer.from([0, 0x80, 0xff]);
    await api.createMagicImportJob(bytes, 'Digital Nameplate', {
      provider: 'local',
      use_ocr: false,
    });
    await api.createMagicImportJob(bytes, 'Digital Nameplate');
    await api.importLocalTemplate(bytes, 'pump.aasx', 'Pump & motor');
    expect(uploads).toHaveLength(3);
    const [pdf, defaults, aasx] = await Promise.all(
      uploads.map(async ({ url, body }) => ({ url, form: await body.formData() }))
    );
    expect(pdf.url).toBe('/api/magic-import/jobs');
    expect(pdf.form.get('template_name')).toBe('Digital Nameplate');
    expect(pdf.form.get('provider')).toBe('local');
    expect(pdf.form.get('use_ocr')).toBe('false');
    expect(defaults.form.has('provider')).toBe(false);
    expect(defaults.form.has('use_ocr')).toBe(false);
    expect(aasx.url).toBe('/api/editor/templates/local?name=Pump%20%26%20motor');
    const check = async (form: FormData, name: string, type: string) => {
      const file = form.get('file');
      if (!file || typeof file === 'string') throw new Error('Expected a file upload');
      expect(file.name).toBe(name);
      expect(file.type).toBe(type);
      expect(Buffer.from(await file.arrayBuffer())).toEqual(bytes);
    };
    await check(pdf.form, 'document.pdf', 'application/pdf');
    await check(aasx.form, 'pump.aasx', 'application/asset-administration-shell-package+xml');
  } finally {
    const closed = once(server, 'close');
    server.close();
    await Promise.all([closed, context.dispose()]);
  }
});

// SPDX-License-Identifier: MPL-2.0
import { cleanup, fireEvent, render } from '@testing-library/react';
import { FormProvider } from 'react-hook-form';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import AASRenderer from '../../components/AASRenderer';
import { useSubmodelForm } from '../useSubmodelForm';
import type { SubmodelUISchema, UIElementSchema } from '../../types/ui-schema';

vi.mock('../../components/semantic/SemanticLookupModal', () => ({ default: () => null }));
vi.mock('../../components/semantic/SemanticChip', () => ({ default: () => null }));

const ABOVE_SAFE = '9007199254740993';
const LONG_MAX = '9223372036854775807';
const UNSIGNED_LONG_MAX = '18446744073709551615';

const element = (overrides: Partial<UIElementSchema>): UIElementSchema => ({
  idShort: 'Field',
  modelType: 'Property',
  semanticId: null,
  semanticLabel: null,
  description: null,
  qualifiers: [],
  cardinality: '[0..1]',
  category: null,
  inputType: 'number',
  step: '1',
  ...overrides,
});

// What the server sends for a template with 64-bit fields: an integer beyond
// 2^53 arrives as its digits, an ordinary one as a number.
const schema: SubmodelUISchema = {
  submodelId: 'urn:test:wide',
  idShort: 'Wide',
  semanticId: null,
  description: null,
  administration: { version: null, revision: null, creator: null, templateId: null },
  elements: [
    element({ idShort: 'Serial', label: 'Serial', valueType: 'xs:long' }),
    element({
      idShort: 'Counter',
      label: 'Counter',
      valueType: 'xs:unsignedLong',
      value: UNSIGNED_LONG_MAX,
    }),
    element({ idShort: 'Small', label: 'Small', valueType: 'xs:int', value: 42 }),
    element({ idShort: 'Window', label: 'Window', modelType: 'Range', valueType: 'xs:long' }),
  ],
  supplementaryFiles: [],
};

let exportNow: () => Promise<void>;

function Editor() {
  const { form, exportAasx } = useSubmodelForm({
    templateName: 'wide',
    initialSchema: schema,
  });
  exportNow = () => exportAasx();
  return (
    <FormProvider {...form}>
      {schema.elements.map((item) => (
        <AASRenderer key={item.idShort} schema={item} path={`elements.${item.idShort}`} depth={0} />
      ))}
    </FormProvider>
  );
}

const requests: { url: string; body: string }[] = [];

beforeEach(() => {
  requests.length = 0;
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      requests.push({ url: String(url), body: String(init?.body ?? '') });
      return {
        ok: true,
        status: 200,
        statusText: 'OK',
        headers: new Headers(),
        blob: async () => new Blob(['package']),
      } as unknown as Response;
    })
  );
  window.URL.createObjectURL = vi.fn(() => 'blob:test');
  window.URL.revokeObjectURL = vi.fn();
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const field = (name: string) =>
  document.querySelector<HTMLInputElement>(`input[name="elements.${name}"]`)!;
const type = (input: HTMLInputElement, value: string) =>
  fireEvent.change(input, { target: { value } });

async function exported() {
  await exportNow();
  const sent = requests.filter((request) => request.url.includes('/api/export/'));
  expect(sent).toHaveLength(1);
  return sent[0];
}

describe('the export request of the editor form', () => {
  it('sends the digits that were typed into 64-bit fields', async () => {
    render(<Editor />);

    type(field('Serial.value'), ABOVE_SAFE);
    type(field('Window.min'), `-${ABOVE_SAFE}`);
    type(field('Window.max'), LONG_MAX);

    const request = await exported();

    expect(request.url).toContain('/api/export/wide?format=aasx');
    // The text of the request, before anything could read it as a number.
    expect(request.body).toContain(`"Serial":{"value":"${ABOVE_SAFE}"`);
    expect(request.body).toContain(`"min":"-${ABOVE_SAFE}"`);
    expect(request.body).toContain(`"max":"${LONG_MAX}"`);
    expect(request.body).not.toContain('9007199254740992');
    expect(request.body).not.toContain('9223372036854775808');
  });

  it('sends a wide value it was given without anyone typing', async () => {
    render(<Editor />);

    expect(field('Counter.value').value).toBe(UNSIGNED_LONG_MAX);

    const request = await exported();

    expect(request.body).toContain(`"Counter":{"value":"${UNSIGNED_LONG_MAX}"`);
    expect(request.body).not.toContain('18446744073709552000');
    expect(request.body).not.toContain('18446744073709551616');
  });

  it('still sends an ordinary integer as a number', async () => {
    render(<Editor />);

    type(field('Small.value'), '7');
    type(field('Serial.value'), '12');

    const sent = JSON.parse((await exported()).body);

    expect(sent.elements.Small.value).toBe(7);
    expect(sent.elements.Serial.value).toBe(12);
  });
});

// SPDX-License-Identifier: MPL-2.0
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { PartType } from './PartType';
import { Language } from './locale';
import { saveJson } from './downloads';
import type { PartType as Result } from './types';

vi.mock('./downloads', () => ({ download: vi.fn(), saveJson: vi.fn() }));

const type = 'urn:uuid:5f2c1a34-9b0e-4d57-8a61-0c3d7e9f4b20';
const full: Result = {
  sha256: 'digest',
  standard: 'CX-0126 3.0.1',
  semanticId: 'urn:samm:x#PartType',
  payload: { globalAssetId: type },
  values: { globalAssetId: type, manufacturerPartId: 'P-402', nameAtManufacturer: 'Pump' },
  languages: ['en'],
  mapped: [],
  unresolved: [],
  notCarried: [
    { path: 'submodels[0].submodelElements[1]', name: 'Nameplate › Serial' },
    { path: 'x', name: 'Name', language: 'de' },
    { path: 'assetAdministrationShells[0].assetInformation.globalAssetId', name: 'globalAssetId' },
    {
      path: 'assetAdministrationShells[0].assetInformation.specificAssetIds[1]',
      name: 'specificAssetIds[1]',
    },
  ],
};
const answers: Result[] = [];
const asked: { url: string; file: File }[] = [];
const file = new File(['{}'], 'pump.json');

beforeEach(() => {
  vi.mocked(saveJson).mockResolvedValue(true);
  vi.stubGlobal('fetch', async (url: string, init: RequestInit) => {
    asked.push({ url, file: (init.body as FormData).get('file') as File });
    const answer = answers.length > 1 ? answers.shift() : answers[0];
    return answer
      ? new Response(JSON.stringify(answer))
      : new Response(JSON.stringify({ detail: 'A part type needs one shell.' }), { status: 422 });
  });
});
afterEach(() => {
  cleanup();
  answers.length = asked.length = 0;
  vi.unstubAllGlobals();
  vi.resetAllMocks();
});

function open(locale: 'en' | 'de' = 'en') {
  render(
    <Language.Provider value={locale}>
      <PartType file={file} sha256="digest" target="3.0" name="Pump" />
    </Language.Provider>
  );
  expect(asked).toEqual([]); // nothing is sent before a person opens it
  const details = screen.getByText('Catena-X' + (locale === 'en' ? ' part type' : '-Part-Type'));
  const box = details.closest('details')!;
  box.open = true;
  fireEvent(box, new Event('toggle'));
}

describe('Catena-X part type', () => {
  it('shows the values, everything left out, and saves the plain payload', async () => {
    answers.push(full);
    open();
    expect(await screen.findByText('P-402')).toBeVisible();
    expect(asked[0].url).toMatch(/part-type\?target=3\.0$/);
    expect(asked[0].file.name).toBe('pump.json');
    expect(screen.getByText(/no evidence of Catena-X compliance/)).toBeVisible();
    expect(screen.getByText(/4 values of the product are left out/)).toBeVisible();
    expect(screen.getByText('Global asset ID')).toBeInTheDocument();
    expect(screen.getByText('Specific asset ID 2')).toBeInTheDocument();
    expect(screen.getByLabelText('Values left out').tagName).toBe('UL');
    expect(screen.getByText('Nameplate › Serial')).toBeInTheDocument();
    expect(screen.queryByRole('combobox')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Download part type' }));
    expect(saveJson).toHaveBeenLastCalledWith('Pump-part-type.json', full.payload);
    fireEvent.click(screen.getByRole('button', { name: 'Save mapping' }));
    expect(saveJson).toHaveBeenLastCalledWith('Pump-part-type-mapping.json', full);
  });

  it('offers no file while the type identifier is missing', async () => {
    answers.push({
      ...full,
      payload: null,
      values: { ...full.values, globalAssetId: undefined },
      unresolved: [{ target: 'globalAssetId', reason: 'assetType is missing' }],
    });
    open();
    expect(await screen.findByText('Missing. Add it under Identifiers.')).toBeVisible();
    expect(screen.getByRole('button', { name: 'Download part type' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Save mapping' })).toBeEnabled();
  });

  it('lets a person choose the language and asks again', async () => {
    answers.push(
      {
        ...full,
        payload: null,
        languages: ['de', 'en'],
        values: { ...full.values, nameAtManufacturer: undefined },
        unresolved: [{ target: 'nameAtManufacturer', reason: 'choose a language: de, en' }],
      },
      {
        ...full,
        languages: ['de', 'en'],
        values: { ...full.values, nameAtManufacturer: 'Pumpe' },
      }
    );
    open('de');
    expect(await screen.findByText('Sprache wählen.')).toBeVisible();
    fireEvent.change(screen.getByLabelText('Sprache der Bezeichnung'), { target: { value: 'de' } });
    expect(await screen.findByText('Pumpe')).toBeVisible();
    expect(asked[1].url).toMatch(/&language=de$/);
  });

  it('saves nothing in another language than the chosen one', async () => {
    const wait: ((r: Response) => void)[] = [];
    const named = (text: string): Result => ({
      ...full,
      languages: ['de', 'en'],
      values: { ...full.values, nameAtManufacturer: text },
      payload: { text },
    });
    const reply = (i: number, text: string) =>
      act(async () => wait[i](new Response(JSON.stringify(named(text)))));
    const signals: AbortSignal[] = [];
    vi.stubGlobal('fetch', (_: string, init: RequestInit) => {
      signals.push(init.signal!);
      return new Promise((done) => wait.push(done));
    });
    open();
    expect(screen.getByText('Reading the checked file…').closest('[aria-live]')).not.toBeNull();
    await reply(0, 'Pumpe');
    const choose = (value: string) =>
      fireEvent.change(screen.getByLabelText('Language of the name'), { target: { value } });
    choose('de');
    choose('en');
    expect(signals.slice(1).map((s) => s.aborted)).toEqual([true, false]);
    expect(screen.queryByText('Pumpe')).toBeNull();
    expect(screen.queryByText(/left out/)).toBeNull(); // it names the languages left out
    for (const label of ['Download part type', 'Save mapping'])
      expect(screen.getByRole('button', { name: label })).toBeDisabled();
    await reply(2, 'Pump');
    await reply(1, 'Pumpe'); // the answer to the choice before comes late
    fireEvent.click(screen.getByRole('button', { name: 'Download part type' }));
    expect(saveJson).toHaveBeenCalledExactlyOnceWith('Pump-part-type.json', { text: 'Pump' });
  });

  it('refuses an answer about another file and can try again', async () => {
    answers.push({ ...full, sha256: 'other' }, full);
    open();
    expect(await screen.findByText(/another file than the checked one/)).toBeVisible();
    expect(screen.queryByText('P-402')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('P-402')).toBeVisible();
    expect(screen.queryByText(/another file/)).toBeNull();
  });

  it('shows why the service refuses and a failed save', async () => {
    open();
    expect(await screen.findByText('A part type needs one shell.')).toBeVisible();
    cleanup();
    asked.length = 0;
    answers.push(full);
    vi.mocked(saveJson).mockRejectedValueOnce(new Error('Disk full'));
    open();
    fireEvent.click(await screen.findByRole('button', { name: 'Save mapping' }));
    await waitFor(() => expect(screen.getByText('Disk full')).toBeVisible());
    expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Save mapping' }));
    expect(screen.queryByText('Disk full')).toBeNull();
    expect(asked).toHaveLength(1);
  });
});

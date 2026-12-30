import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { useForm } from 'react-hook-form';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { SubmodelFormData } from '../../types/aas-elements';
import type { DatasetProfile, MapperRecipe, MapperRunResponse } from '../../types/mapper';
import type { SubmodelUISchema } from '../../types/ui-schema';
import { listMapperRecipes, profileMapperFile, runMapper } from '../../services/mapperApi';
import SmartMapperPage from './SmartMapperPage';

vi.mock('./recipeStore', () => ({ recipeStore: { getItem: async () => [] } }));
vi.mock('../../services/mapperApi', () => ({
  listMapperRecipes: vi.fn(),
  profileMapperFile: vi.fn(),
  runMapper: vi.fn(),
  autoSuggestMappings: vi.fn(),
  saveMapperRecipe: vi.fn(),
}));

const schema: SubmodelUISchema = {
  submodelId: 'urn:submodel:demo', idShort: 'Demo', semanticId: null,
  description: null, administration: null, supplementaryFiles: [],
  elements: [{
    modelType: 'Property', idShort: 'SerialNumber', semanticId: null,
    semanticLabel: null, description: null, qualifiers: [],
    cardinality: '[1]', category: null,
  }],
};

const recipe: MapperRecipe = {
  name: 'Serial', schema_version: '1.0.0', template: { name: 'Demo', status: 'published' },
  mode: { type: 'single', group_by: [] },
  source_profile: { format: 'csv', header_row: 1 },
  mappings: [{
    source: { column_name: 'Serial', column_index: 0 },
    target: { id_short_path: 'SerialNumber', element_type: 'Property' }, required: true,
  }],
};

const profile: DatasetProfile = {
  profile_id: 'p1', file: { name: 'first.csv', size: 23 }, sheets: [], warnings: [],
  sample_rows: [['Motor', 'S1']], header_row: 1,
  columns: ['Product', 'Serial'].map((name, index) => ({
    name_original: name, name_normalized: name.toLowerCase(), index,
    inferred_type: 'string', null_rate: 0, distinct_count: 1, examples: [],
  })),
};

const result: MapperRunResponse = {
  mode: recipe.mode, diagnostics: [], form_data: { elements: { SerialNumber: { value: 'S1' } } },
};

const applied = vi.fn();

function Harness({ version = '1.0' }: { version?: string }) {
  const form = useForm<SubmodelFormData>({ defaultValues: { elements: {} } });
  return (
    <SmartMapperPage schema={schema} templateName="Demo" templateStatus="published"
      templateVersion={version} form={form} onComplete={() => applied(form.getValues())} />
  );
}

function choose(name: string) {
  fireEvent.change(screen.getByLabelText('Upload CSV/XLSX'), {
    target: { files: [new File(['Product,Serial\nMotor,S1'], name)] },
  });
}

function click(name: string) {
  fireEvent.click(screen.getByRole('button', { name }));
}

async function start() {
  const page = render(<Harness />);
  choose('first.csv');
  click('Profile file');
  await screen.findByText(/first.csv ·/);
  const option = await screen.findByRole('option', { name: 'Serial' });
  fireEvent.change(option.closest('select')!, { target: { value: 'server::Serial' } });
  click('Apply recipe');
  return page;
}

async function run() {
  click('Run mapping');
  await screen.findByRole('button', { name: /Apply to form/ });
}

function expectNoPreview() {
  expect(screen.queryByRole('button', { name: /Apply to form/ })).toBeNull();
  expect(applied).not.toHaveBeenCalled();
}

function delayed<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>(done => { resolve = done; });
  return { promise, resolve };
}

beforeEach(() => {
  vi.mocked(listMapperRecipes).mockResolvedValue([recipe]);
  vi.mocked(profileMapperFile).mockResolvedValue(profile);
  vi.mocked(runMapper).mockResolvedValue(result);
});

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

describe('Smart Mapper source and preview', () => {
  it('rebinds a moved heading and applies the current row', async () => {
    await start();
    await run();
    expect(vi.mocked(runMapper).mock.calls[0][0].recipe.mappings[0].source.column_index).toBe(1);
    fireEvent.click(screen.getByRole('button', { name: /Apply to form/ }));
    expect(applied).toHaveBeenCalledWith(result.form_data);
  });

  it('rejects a partial recipe instead of dropping a missing heading', async () => {
    const missing = { ...recipe.mappings[0], source: { column_name: 'Not here' } };
    vi.mocked(listMapperRecipes).mockResolvedValue([{ ...recipe, mappings: [...recipe.mappings, missing] }]);
    await start();
    expect(screen.getByRole('button', { name: 'Run mapping' })).toBeDisabled();
    expect(screen.getByRole('alert')).toHaveTextContent('Not here');
    expect(runMapper).not.toHaveBeenCalled();
  });

  it('checks group headings before applying a saved recipe', async () => {
    vi.mocked(listMapperRecipes).mockResolvedValue([
      { ...recipe, mode: { type: 'grouped', group_by: ['Missing group'] } },
    ]);
    await start();
    expect(screen.getByRole('button', { name: 'Run mapping' })).toBeDisabled();
    expect(screen.getByRole('alert')).toHaveTextContent('Missing group');
  });

  it('withholds partial results on a mapping error', async () => {
    vi.mocked(runMapper).mockResolvedValue({
      ...result, diagnostics: [{ severity: 'error', message: 'Incomplete source' }],
    });
    await start();
    click('Run mapping');
    await screen.findByText(/Incomplete source/);
    expectNoPreview();
  });

  it('shows a usable preview with warnings alone', async () => {
    vi.mocked(runMapper).mockResolvedValue({
      ...result, diagnostics: [{ severity: 'warning', message: 'Check the source' }],
    });
    await start();
    await run();
    expect(screen.getByText(/Check the source/)).toBeInTheDocument();
  });

  it('invalidates an old preview when the selected row changes', async () => {
    await start();
    await run();
    fireEvent.change(screen.getByRole('spinbutton', { name: 'Row index' }), { target: { value: '2' } });
    expectNoPreview();
  });

  it('invalidates an old preview on a template version change', async () => {
    const view = await start();
    await run();
    view.rerender(<Harness version="2.0" />);
    expectNoPreview();
  });

  it('does not use a previous profile when the selected file changes', async () => {
    await start();
    await run();
    choose('next.csv');
    expectNoPreview();
    expect(screen.queryByText(/first.csv ·/)).toBeNull();
    expect(screen.queryByRole('button', { name: 'Run mapping' })).toBeNull();
  });

  it('ignores a late profile for an earlier file', async () => {
    const pending = delayed<DatasetProfile>();
    vi.mocked(profileMapperFile).mockReturnValueOnce(pending.promise);
    render(<Harness />);
    choose('first.csv');
    click('Profile file');
    choose('next.csv');
    await act(async () => pending.resolve(profile));
    expect(screen.queryByText(/first.csv ·/)).toBeNull();
    expect(screen.getByRole('button', { name: 'Profile file' })).toBeEnabled();
  });

  it('ignores a late result if the selected row changes', async () => {
    const pending = delayed<MapperRunResponse>();
    vi.mocked(runMapper).mockReturnValueOnce(pending.promise);
    await start();
    click('Run mapping');
    fireEvent.change(screen.getByRole('spinbutton', { name: 'Row index' }), { target: { value: '2' } });
    await act(async () => pending.resolve(result));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Run mapping' })).toBeEnabled());
    expectNoPreview();
  });
});

const secondForm = { elements: { SerialNumber: { value: 'S2' } } };

function batch(type: 'row-per-submodel' | 'grouped' = 'row-per-submodel'): MapperRunResponse {
  const mode = { type, group_by: type === 'grouped' ? ['Product'] : [] };
  return {
    mode, diagnostics: [], row_count: type === 'grouped' ? 3 : 2,
    form_data_batch: [result.form_data!, secondForm],
  };
}

async function startBatch(response: MapperRunResponse) {
  vi.mocked(listMapperRecipes).mockResolvedValue([{ ...recipe, mode: response.mode }]);
  vi.mocked(runMapper).mockResolvedValue(response);
  await start();
  click('Run mapping');
  await waitFor(() => expect(runMapper).toHaveBeenCalledOnce());
}

describe('Smart Mapper batch review', () => {
  it.each(['row-per-submodel', 'grouped'] as const)('uses only the selected %s result', async type => {
    await startBatch(batch(type));
    const input = await screen.findByRole('spinbutton', {
      name: type === 'grouped' ? 'Group to preview' : 'Row to preview',
    });
    expect(input).toHaveAttribute('max', '2');
    expectNoPreview();
    fireEvent.change(input, { target: { value: '1' } });
    fireEvent.click(screen.getByRole('button', { name: /Expand/ }));
    expect(screen.getByText('S1')).toBeInTheDocument();
    fireEvent.change(input, { target: { value: '2' } });
    expect(screen.getByText('S2')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Apply to form/ }));
    expect(applied).toHaveBeenCalledTimes(1);
    expect(applied).toHaveBeenCalledWith(secondForm);
  });

  it('clears the selection on invalid input or a new file', async () => {
    await startBatch(batch());
    const input = await screen.findByRole('spinbutton', { name: 'Row to preview' });
    for (const value of ['0', '3', '1.5', '']) {
      fireEvent.change(input, { target: { value: '1' } });
      expect(screen.getByRole('button', { name: /Apply to form/ })).toBeVisible();
      fireEvent.change(input, { target: { value } });
      expectNoPreview();
    }
    fireEvent.change(input, { target: { value: '2' } });
    choose('next.csv');
    expect(screen.queryByRole('spinbutton', { name: 'Row to preview' })).toBeNull();
    expectNoPreview();
  });

  it('requires a new selection when another run succeeds with the same inputs', async () => {
    await startBatch(batch());
    const input = await screen.findByRole('spinbutton', { name: 'Row to preview' });
    fireEvent.change(input, { target: { value: '1' } });
    expect(screen.getByRole('button', { name: /Apply to form/ })).toBeVisible();
    click('Run mapping');
    const next = await screen.findByRole('spinbutton', { name: 'Row to preview' });
    expect(next).toHaveValue(null);
    expectNoPreview();
  });

  it('withholds the whole batch if one result has a source error', async () => {
    await startBatch({
      ...batch(), diagnostics: [{ severity: 'error', row_index: 2, message: 'Missing serial' }],
    });
    await screen.findByText(/Missing serial/);
    expect(screen.queryByRole('spinbutton', { name: 'Row to preview' })).toBeNull();
    expectNoPreview();
  });

  it.each([
    { ...batch(), form_data_batch: [] },
    { ...batch(), form_data_batch: [secondForm] },
    { ...batch(), form_data_batch: [secondForm, {}] },
    { ...batch(), form_data: result.form_data },
    { ...batch('grouped'), row_count: 1 },
  ])('reports an inconsistent response %#', async response => {
    await startBatch(response);
    await screen.findByText(/No matching preview/);
    expect(screen.queryByRole('spinbutton', { name: /to preview/ })).toBeNull();
    expectNoPreview();
  });

  it('rejects a reply for a different mode', async () => {
    vi.mocked(runMapper).mockResolvedValue({ ...result, mode: batch().mode });
    await start();
    click('Run mapping');
    await screen.findByText(/No matching preview/);
    expectNoPreview();
  });
});

const workbook: DatasetProfile = {
  ...profile, profile_id: 'p2', file: { name: 'parts.xlsx', size: 5120 },
  header_row: 2, sheets: [{ name: 'Cover' }, { name: 'Prüfung' }],
};

const onSheet: MapperRecipe = {
  ...recipe, source_profile: { format: 'xlsx', sheet: 'Prüfung', header_row: 2 },
};

async function recipeFromServer() {
  const option = await screen.findByRole('option', { name: 'Serial' });
  fireEvent.change(option.closest('select')!, { target: { value: 'server::Serial' } });
  click('Apply recipe');
}

function editHeader(value: string) {
  fireEvent.change(screen.getByLabelText('Heading row'), { target: { value } });
}

function selectSheet(value: string) {
  fireEvent.change(screen.getByLabelText('Worksheet name'), { target: { value } });
}

describe('Smart Mapper worksheet and heading selection', () => {
  it('profiles the named sheet and stores that sheet with the mapping', async () => {
    vi.mocked(profileMapperFile).mockResolvedValue(workbook);
    vi.mocked(listMapperRecipes).mockResolvedValue([onSheet]);
    render(<Harness />);
    choose('parts.xlsx');
    selectSheet('Prüfung');
    editHeader('2');
    click('Profile file');
    await screen.findByText(/parts.xlsx ·/);
    expect(profileMapperFile).toHaveBeenCalledWith(
      expect.any(File), { sheet: 'Prüfung', headerRow: 2, sampleRows: 200 },
    );
    await recipeFromServer();
    await run();
    expect(vi.mocked(runMapper).mock.calls[0][0].recipe.source_profile).toMatchObject(
      { format: 'xlsx', sheet: 'Prüfung', header_row: 2 },
    );
    selectSheet('Cover');
    expectNoPreview();
    expect(screen.queryByText(/parts.xlsx ·/)).toBeNull();
    expect(screen.queryByRole('button', { name: 'Run mapping' })).toBeNull();
    choose('other.xlsx');
    expect(screen.getByLabelText('Worksheet name')).toHaveValue('');
    expect(screen.getByLabelText('Heading row')).toHaveValue(1);
  });

  it('offers the available worksheets and blocks a recipe from another one', async () => {
    vi.mocked(profileMapperFile).mockResolvedValue({ ...workbook, header_row: 1 });
    vi.mocked(listMapperRecipes).mockResolvedValue([onSheet]);
    render(<Harness />);
    choose('parts.xlsx');
    click('Profile file');
    await screen.findByText(/parts.xlsx ·/);
    const input = screen.getByLabelText('Worksheet name') as HTMLInputElement;
    expect(Array.from(input.list!.options, option => option.value)).toEqual(['Cover', 'Prüfung']);
    await recipeFromServer();
    expect(screen.getByRole('alert')).toHaveTextContent('Prüfung');
    expect(screen.getByRole('button', { name: 'Run mapping' })).toBeDisabled();
    expect(runMapper).not.toHaveBeenCalled();
  });

  it('invalidates an old profile when the heading row changes, including while loading', async () => {
    const pending = delayed<DatasetProfile>();
    vi.mocked(profileMapperFile).mockReturnValueOnce(pending.promise);
    render(<Harness />);
    choose('first.csv');
    click('Profile file');
    editHeader('2');
    await act(async () => pending.resolve(profile));
    expect(screen.queryByText(/first.csv ·/)).toBeNull();
    expect(screen.getByRole('button', { name: 'Profile file' })).toBeEnabled();
  });

  it('keeps the form unchanged when the heading is out of range', () => {
    render(<Harness />);
    choose('first.csv');
    for (const value of ['0', '-1', '2.5', '']) {
      editHeader(value);
      expect(screen.getByRole('button', { name: 'Profile file' })).toBeDisabled();
    }
    expect(profileMapperFile).not.toHaveBeenCalled();
    expectNoPreview();
  });

  it('never sends the internal CSV cache filename in a saved recipe', async () => {
    vi.mocked(profileMapperFile).mockResolvedValue({
      ...profile, sheets: [{ name: 'a8bcd0123456789.csv' }],
    });
    await start();
    await run();
    expect(vi.mocked(runMapper).mock.calls[0][0].recipe.source_profile.sheet).toBeNull();
  });
});

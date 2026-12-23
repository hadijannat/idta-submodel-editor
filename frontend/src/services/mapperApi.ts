import { API_BASE_URL, ApiError } from './api';
import type {
  DatasetProfile,
  MapperAutoSuggestRequest,
  MapperAutoSuggestResponse,
  MapperRecipe,
  MapperRunRequest,
  MapperRunResponse,
} from '../types/mapper';

/** The server's message says what to do, for example with a workbook it cannot read. */
async function failure(response: Response, fallback: string): Promise<ApiError> {
  const details = await response.json().catch(() => undefined);
  const message = typeof details?.message === 'string' ? details.message : fallback;
  return new ApiError(message, response.status, details);
}

export async function profileMapperFile(
  file: File,
  options: { sheet?: string; headerRow?: number; sampleRows?: number } = {}
): Promise<DatasetProfile> {
  const form = new FormData();
  form.append('file', file);
  if (options.sheet) form.append('sheet', options.sheet);
  if (options.headerRow) form.append('header_row', String(options.headerRow));
  if (options.sampleRows) form.append('sample_rows', String(options.sampleRows));

  const response = await fetch(`${API_BASE_URL}/api/mapper/profile`, {
    method: 'POST',
    body: form,
  });

  if (!response.ok) {
    throw await failure(response, 'Profile failed');
  }

  return response.json();
}

export async function runMapper(
  payload: MapperRunRequest
): Promise<MapperRunResponse> {
  const response = await fetch(`${API_BASE_URL}/api/mapper/run`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(payload),
  });

  if (!response.ok) {
    throw await failure(response, 'Mapper run failed');
  }

  return response.json();
}

export async function listMapperRecipes(): Promise<MapperRecipe[]> {
  const response = await fetch(`${API_BASE_URL}/api/mapper/recipes`);

  if (!response.ok) {
    throw await failure(response, 'Load recipes failed');
  }

  const data = (await response.json()) as { recipes?: MapperRecipe[] };
  return data.recipes ?? [];
}

export async function saveMapperRecipe(recipe: MapperRecipe): Promise<MapperRecipe> {
  const response = await fetch(`${API_BASE_URL}/api/mapper/recipes`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(recipe),
  });

  if (!response.ok) {
    throw await failure(response, 'Save recipe failed');
  }

  return response.json();
}

export async function deleteMapperRecipe(name: string): Promise<void> {
  const response = await fetch(
    `${API_BASE_URL}/api/mapper/recipes/${encodeURIComponent(name)}`,
    {
      method: 'DELETE',
    }
  );

  if (!response.ok) {
    throw await failure(response, 'Delete recipe failed');
  }
}

export async function autoSuggestMappings(
  payload: MapperAutoSuggestRequest
): Promise<MapperAutoSuggestResponse> {
  const response = await fetch(`${API_BASE_URL}/api/mapper/auto-suggest`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(payload),
  });

  if (!response.ok) {
    throw await failure(response, 'Auto-suggest failed');
  }

  return response.json();
}

import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { LLMSettingsPanel } from '../LLMSettingsPanel';
import * as settingsApi from '../../../services/settingsApi';
import type { LLMSettings, LLMSettingsUpdate, ProviderType } from '../../../services/settingsApi';

vi.mock('../../../services/settingsApi', async (importOriginal) => ({
  ...(await importOriginal<typeof settingsApi>()),
  getLLMSettings: vi.fn(),
  updateLLMSettings: vi.fn(),
  validateProvider: vi.fn(),
  getProviderModels: vi.fn(),
}));

const MODELS: Record<string, string[]> = {
  openai: ['gpt-5.5', 'gpt-5.5-pro'],
  anthropic: ['claude-default', 'claude-other'],
  openrouter: ['router-default', 'router-other'],
};

/** Keeps one model per provider and changes only what it is sent, as the server does. */
function startServer(activeModel: string) {
  const models: Record<string, string> = { openai: activeModel, anthropic: 'claude-default' };
  const configured = new Set(['openai']);
  let provider: ProviderType = 'openai';

  const current = () =>
    ({
      provider,
      model: models[provider],
      api_key_configured: configured.has(provider),
      api_key_masked: null,
      base_url: null,
      confidence_threshold: 0.8,
      ocr_enabled: true,
      providers: Object.fromEntries(
        ['openai', 'anthropic', 'openrouter', 'local'].map((id) => [
          id,
          { configured: configured.has(id), healthy: null, latency_ms: null },
        ])
      ),
    }) as LLMSettings;

  vi.mocked(settingsApi.getLLMSettings).mockImplementation(async () => current());
  vi.mocked(settingsApi.getProviderModels).mockImplementation(async (id) => ({
    provider: id,
    models: MODELS[id],
    default_model: MODELS[id][0],
  }));
  vi.mocked(settingsApi.validateProvider).mockResolvedValue({
    valid: true,
    message: 'API key is valid',
    models: [],
  });
  vi.mocked(settingsApi.updateLLMSettings).mockImplementation(async (update: LLMSettingsUpdate) => {
    const target = update.provider ?? provider;
    if (update.model) models[target] = update.model;
    if (update.api_key) configured.add(target);
    provider = target;
    return current();
  });
  return models;
}

async function openPanel() {
  render(<LLMSettingsPanel />);
  return (await screen.findByRole('combobox')) as HTMLSelectElement;
}

async function selectProvider(name: string, firstModel: string) {
  fireEvent.click(screen.getByText(name, { selector: '.llm-provider-card__name' }));
  await waitFor(() => expect(screen.getByRole('combobox')).toHaveValue(firstModel));
}

async function saveKey() {
  fireEvent.change(screen.getByPlaceholderText(/API key/i), { target: { value: 'test-key' } });
  fireEvent.click(screen.getByRole('button', { name: 'Validate' }));
  await waitFor(() => expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled());
  fireEvent.click(screen.getByRole('button', { name: 'Save' }));
  await waitFor(() => expect(screen.getByPlaceholderText(/API key/i)).toHaveValue(''));
}

describe('LLMSettingsPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(cleanup);

  it('keeps the chosen model when a new API key is saved', async () => {
    const saved = startServer('gpt-5.5-pro');
    const select = await openPanel();
    await waitFor(() => expect(select).toHaveValue('gpt-5.5-pro'));

    await saveKey();

    expect(saved.openai).toBe('gpt-5.5-pro');
    expect(select).toHaveValue('gpt-5.5-pro');
  });

  it('uses a model chosen before the key of a new provider, and only for that provider', async () => {
    const saved = startServer('gpt-5.5-pro');
    const select = await openPanel();
    await selectProvider('Anthropic', 'claude-default');

    fireEvent.change(select, { target: { value: 'claude-other' } });
    await saveKey();

    expect(saved).toEqual({ openai: 'gpt-5.5-pro', anthropic: 'claude-other' });
    expect(select).toHaveValue('claude-other');
  });

  it('forgets a model chosen for one provider when another is selected', async () => {
    const saved = startServer('gpt-5.5');
    const select = await openPanel();
    await selectProvider('Anthropic', 'claude-default');
    fireEvent.change(select, { target: { value: 'claude-other' } });

    await selectProvider('OpenRouter', 'router-default');
    await saveKey();

    expect(saved.openrouter).toBe('router-default');
  });

  it('saves the model it shows for a provider without a key', async () => {
    const saved = startServer('gpt-5.5');
    saved.anthropic = 'claude-stored-before';
    const select = await openPanel();
    await selectProvider('Anthropic', 'claude-default');

    await saveKey();

    expect(saved.anthropic).toBe('claude-default');
    expect(select).toHaveValue('claude-default');
  });

  it('offers no models of the previous provider while the new list loads', async () => {
    startServer('gpt-5.5');
    const select = await openPanel();
    await waitFor(() => expect(select.options.length).toBe(2));
    vi.mocked(settingsApi.getProviderModels).mockReturnValue(new Promise(() => {}));

    fireEvent.click(screen.getByText('Anthropic', { selector: '.llm-provider-card__name' }));

    expect(select.options.length).toBe(0);
  });

  it('shows a model that is not in the list of the provider', async () => {
    startServer('our-own-model');
    const select = await openPanel();

    await waitFor(() => expect(select.options.length).toBeGreaterThan(1));
    expect(select).toHaveValue('our-own-model');
  });
});

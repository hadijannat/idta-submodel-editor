// SPDX-License-Identifier: MPL-2.0
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { FullConfig, Page } from '@playwright/test';
import globalTeardown from '../global-teardown';
import { FormEditorPage } from '../pages/form-editor.page';

const files = vi.hoisted(() => ({
  existsSync: vi.fn(() => false),
  readdirSync: vi.fn(() => ['another-session_filled.aasx', 'e2e-test-another-session']),
  statSync: vi.fn(() => ({ mtimeMs: 0, isDirectory: () => false })),
  unlinkSync: vi.fn(),
  rmSync: vi.fn(),
}));
vi.mock('fs', () => files);
vi.mock('@playwright/test', () => ({ expect: vi.fn() }));

function mockEditor() {
  const button = {
    click: vi.fn(),
    first() { return this; },
    locator() { return this; },
  };
  const path = vi.fn().mockResolvedValue('context/download-1');
  const saveAs = vi.fn();
  const download = { path, saveAs, suggestedFilename: () => 'same-name.aasx' };
  const page = {
    on: vi.fn(),
    getByRole: () => button,
    locator: () => button,
    waitForEvent: vi.fn().mockResolvedValue(download),
  };
  return { editor: new FormEditorPage(page as unknown as Page), path, saveAs };
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe('browser download lifetime', () => {
  it('leaves shared temporary files and directories alone at teardown', async () => {
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    await globalTeardown({} as FullConfig);
    expect(files.existsSync).toHaveBeenCalledOnce();
    expect(files.readdirSync).not.toHaveBeenCalled();
    expect(files.unlinkSync).not.toHaveBeenCalled();
    expect(files.rmSync).not.toHaveBeenCalled();
  });

  it.each(['aasx', 'json'] as const)('leaves the %s export in the browser context', async format => {
    const { editor, path, saveAs } = mockEditor();
    if (format === 'aasx') await editor.exportAasx();
    else await editor.exportJson();
    expect(path).toHaveBeenCalledOnce();
    expect(saveAs).not.toHaveBeenCalled();
  });

  it('keeps equally named downloads distinct', async () => {
    const { editor, path, saveAs } = mockEditor();
    path.mockResolvedValueOnce('context/first').mockResolvedValueOnce('context/second');
    expect(await editor.exportAndGetDownload('aasx')).toEqual({
      filename: 'same-name.aasx', path: 'context/first',
    });
    expect(await editor.exportAndGetDownload('aasx')).toEqual({
      filename: 'same-name.aasx', path: 'context/second',
    });
    expect(saveAs).not.toHaveBeenCalled();
  });

  it('propagates a failed download instead of returning a stale path', async () => {
    const { editor, path } = mockEditor();
    path.mockRejectedValueOnce(new Error('download cancelled'));
    await expect(editor.exportAndGetDownload('pdf')).rejects.toThrow('download cancelled');
  });
});

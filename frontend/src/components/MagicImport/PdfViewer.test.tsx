import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { EvidenceRef } from '../../services/magicImportApi';
import PdfViewer from './PdfViewer.tsx';

interface Drawing {
  scale: number;
  finish: () => void;
  cancelled: boolean;
}

// Like PDF.js: a canvas takes one drawing at a time, and cancel() frees it at once.
const drawings: Drawing[] = [];
const busy = new Set<unknown>();

const page = {
  getViewport: ({ scale }: { scale: number }) => ({ width: 600 * scale, height: 800 * scale, scale }),
  getTextContent: async () => ({ items: [{ str: 'page text' }] }),
  render: ({ canvasContext, viewport }: { canvasContext: unknown; viewport: { scale: number } }) => {
    if (viewport.scale === 0.2) return { promise: Promise.resolve(), cancel: vi.fn() }; // Thumbnail
    if (busy.has(canvasContext)) {
      throw new Error('Cannot use the same canvas during multiple render() operations.');
    }
    busy.add(canvasContext);
    let resolve!: () => void;
    let reject!: (reason: Error) => void;
    const promise = new Promise<void>((res, rej) => {
      resolve = res;
      reject = rej;
    });
    const drawing: Drawing = {
      scale: viewport.scale,
      cancelled: false,
      finish: () => {
        busy.delete(canvasContext);
        resolve();
      },
    };
    drawings.push(drawing);
    return {
      promise,
      cancel: () => {
        if (!busy.delete(canvasContext)) return;
        drawing.cancelled = true;
        reject(new Error('Rendering cancelled'));
      },
    };
  },
};

beforeEach(() => {
  drawings.length = 0;
  busy.clear();
  const contexts = new WeakMap<HTMLCanvasElement, object>();
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(function (
    this: HTMLCanvasElement
  ) {
    if (!contexts.has(this)) contexts.set(this, {});
    return contexts.get(this) as never;
  });
  vi.spyOn(HTMLCanvasElement.prototype, 'toDataURL').mockReturnValue('data:image/png;base64,');
  vi.stubGlobal('pdfjsLib', {
    getDocument: () => ({ promise: Promise.resolve({ numPages: 1, getPage: async () => page }) }),
  });
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it('stops the running drawing before it draws the page at another zoom', async () => {
  const errors = vi.spyOn(console, 'error').mockImplementation(() => {});
  render(<PdfViewer url="/datasheet.pdf" evidence={null} />);
  await waitFor(() => expect(drawings).toHaveLength(1));

  fireEvent.click(screen.getByRole('button', { name: '+' }));

  await waitFor(() => expect(drawings).toHaveLength(2));
  expect(drawings.map((d) => [d.scale, d.cancelled])).toEqual([
    [1, true],
    [1.25, false],
  ]);
  await act(async () => drawings[1].finish());
  expect(await screen.findByText(/page text/)).toBeTruthy();
  expect(errors).not.toHaveBeenCalled();
});

it('stops drawing when the viewer goes away', async () => {
  const errors = vi.spyOn(console, 'error').mockImplementation(() => {});
  const { unmount } = render(<PdfViewer url="/datasheet.pdf" evidence={null} />);
  await waitFor(() => expect(drawings).toHaveLength(1));

  await act(async () => unmount());

  expect(drawings[0].cancelled).toBe(true);
  expect(errors).not.toHaveBeenCalled();
});

it('scrolls to the evidence once, at the zoom that is shown', async () => {
  const scrolls: ScrollToOptions[] = [];
  const original = Element.prototype.scrollTo;
  Element.prototype.scrollTo = ((options: ScrollToOptions) => scrolls.push(options)) as never;
  let loadText!: () => void;
  const text = new Promise<void>((resolve) => (loadText = resolve));
  vi.spyOn(page, 'getTextContent').mockImplementation(async () => {
    await text;
    return { items: [] };
  });
  const evidence = {
    page: 0,
    quote: 'ACME',
    method: 'TEXT',
    locator_score: 1,
    boxes: [{ x0: 0.4, y0: 0.4, x1: 0.6, y1: 0.6 }],
  } as unknown as EvidenceRef;
  try {
    render(<PdfViewer url="/datasheet.pdf" evidence={evidence} focusToken={1} />);
    await waitFor(() => expect(drawings).toHaveLength(1));
    await act(async () => drawings[0].finish());

    // The page is drawn, its text is still loading.
    fireEvent.click(screen.getByRole('button', { name: '+' }));
    await waitFor(() => expect(drawings).toHaveLength(2));
    await act(async () => loadText());
    expect(scrolls).toEqual([]);

    await act(async () => drawings[1].finish());
    expect(scrolls).toEqual([{ left: 375, top: 500, behavior: 'smooth' }]);
  } finally {
    Element.prototype.scrollTo = original;
  }
});

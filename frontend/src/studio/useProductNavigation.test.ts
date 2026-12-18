// SPDX-License-Identifier: MPL-2.0
import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { urlId, useProductNavigation } from './useProductNavigation';

const arrived = vi.fn();
const open = () => renderHook(() => useProductNavigation(arrived));
// Back and Forward change the address at once and report it in a later task.
const address = (hash: string) => history.replaceState(null, '', '/studio' + hash);
const report = () => act(() => void window.dispatchEvent(new HashChangeEvent('hashchange')));

beforeEach(() => {
  address('');
  arrived.mockClear();
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe('useProductNavigation', () => {
  it('opens the product named by a deep link', () => {
    address('#product/pump');
    expect(open().result.current.active).toBe('pump');
  });

  it('starts on the product list without a product address', () => {
    expect(open().result.current.active).toBe('');
    expect(urlId()).toBe('');
  });

  it('follows Back and Forward and reports each arrival once', () => {
    const { result } = open();
    address('#product/pump');
    expect(result.current.active).toBe('');
    report();
    expect(result.current.active).toBe('pump');
    expect(arrived).toHaveBeenCalledTimes(1);
    address('');
    report();
    expect(result.current.active).toBe('');
    expect(arrived).toHaveBeenCalledTimes(2);
  });

  it('records a new history entry only when the address changes', () => {
    const { result } = open();
    const push = vi.spyOn(history, 'pushState');
    act(() => result.current.show('pump'));
    expect(location.hash).toBe('#product/pump');
    expect(result.current.active).toBe('pump');
    act(() => result.current.show('pump'));
    expect(push).toHaveBeenCalledTimes(1);
    act(() => result.current.show(''));
    expect(location.pathname + location.search + location.hash).toBe('/studio');
    expect(push).toHaveBeenCalledTimes(2);
    expect(arrived).not.toHaveBeenCalled();
  });

  it('keeps the query string when it opens a product', () => {
    history.replaceState(null, '', '/studio?mode=local');
    const { result } = open();
    act(() => result.current.show('pump'));
    expect(location.pathname + location.search + location.hash).toBe(
      '/studio?mode=local#product/pump'
    );
  });

  it('is unsettled between an address change and its hash event', () => {
    const { result } = open();
    act(() => result.current.show('pump'));
    expect(result.current.settled()).toBe(true);
    address('#product/valve');
    expect(result.current.settled()).toBe(false);
    report();
    expect(result.current.settled()).toBe(true);
  });

  it('ends a mark when the user opens another product', () => {
    const { result } = open();
    act(() => result.current.show('pump'));
    const current = result.current.mark();
    expect(current()).toBe(true);
    act(() => result.current.show('valve'));
    expect(current()).toBe(false);
  });

  it('ends a mark when the user chooses the place that is already open', () => {
    const { result } = open();
    const current = result.current.mark();
    const entries = history.length;
    act(() => result.current.show(''));
    expect(history.length).toBe(entries);
    expect(current()).toBe(false);
  });

  it('ends a mark as soon as the address changes, before the hash event', () => {
    const { result } = open();
    act(() => result.current.show('pump'));
    const current = result.current.mark();
    address('#product/valve');
    expect(current()).toBe(false);
  });

  it('keeps a mark ended after Back and Forward return to the same address', () => {
    const { result } = open();
    act(() => result.current.show('pump'));
    const current = result.current.mark();
    address('');
    report();
    address('#product/pump');
    report();
    expect(result.current.active).toBe('pump');
    expect(current()).toBe(false);
    expect(result.current.mark()()).toBe(true);
  });

  it('replaces the address of a deleted product without adding history', () => {
    address('#product/pump');
    const { result } = open();
    const entries = history.length;
    act(() => result.current.leave('pump'));
    expect(location.pathname + location.hash).toBe('/studio');
    expect(result.current.active).toBe('');
    expect(history.length).toBe(entries);
  });

  it('stays on the open product when a different one is deleted', () => {
    address('#product/valve');
    const { result } = open();
    act(() => result.current.leave('pump'));
    expect(location.hash).toBe('#product/valve');
    expect(result.current.active).toBe('valve');
  });

  it('listens once and runs the latest function it was given', () => {
    const listen = vi.spyOn(window, 'addEventListener');
    const first = vi.fn();
    const latest = vi.fn();
    const { rerender } = renderHook((run: () => void) => useProductNavigation(run), {
      initialProps: first as () => void,
    });
    rerender(() => undefined);
    rerender(latest);
    expect(listen.mock.calls.filter(([type]) => type === 'hashchange')).toHaveLength(1);
    address('#product/pump');
    report();
    expect(first).not.toHaveBeenCalled();
    expect(latest).toHaveBeenCalledTimes(1);
  });

  it('stops listening when it unmounts', () => {
    const { unmount } = open();
    unmount();
    window.dispatchEvent(new HashChangeEvent('hashchange'));
    expect(arrived).not.toHaveBeenCalled();
  });
});

// SPDX-License-Identifier: MPL-2.0
/** A button that vanishes takes the keyboard focus with it. These put it back. */
import { useEffect, useRef } from 'react';

const lost = () => document.activeElement === document.body;

/**
 * For the heading (`tabIndex={-1}`) of a view that replaced another one. Null is a view
 * without this heading. With `first`, it also counts that the view has just appeared.
 */
export function useHeading(view: string | null, first = false) {
  const heading = useRef<HTMLHeadingElement>(null);
  const before = useRef(first ? null : view);
  useEffect(() => {
    if (before.current === view) return;
    before.current = view;
    if (view !== null && lost()) heading.current?.focus();
  }, [view]);
  return heading;
}

/** For the button that opened something, once that is closed again. */
export function useOpener(open: boolean) {
  const opener = useRef<HTMLButtonElement>(null);
  const before = useRef(open);
  useEffect(() => {
    if (before.current && !open && lost()) opener.current?.focus();
    before.current = open;
  }, [open]);
  return opener;
}

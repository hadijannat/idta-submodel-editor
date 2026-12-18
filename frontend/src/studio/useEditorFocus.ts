// SPDX-License-Identifier: MPL-2.0
import { useEffect, useRef } from 'react';

export interface FocusRequest {
  key: string;
  sequence: number;
}

function target(key: string) {
  const id = key.split('.').pop();
  return /^element-\d+(?:-\d+)+$/.test(key)
    ? document.getElementById(key) ||
        document.querySelector<HTMLElement>(
          '[data-tree="' + key + '"] input:not([hidden]), [data-tree="' + key + '"] select'
        )
    : document.getElementById('studio-' + key) || document.getElementById('studio-' + id);
}

/**
 * Moves keyboard focus to the field a request names and opens any collapsed group around it.
 *
 * `layout` names what is on screen. When it changes, the request is repeated only if its
 * field is now a different control, for example the file picker that replaces Add marking.
 */
export function useEditorFocus(request: FocusRequest, layout: string) {
  const reached = useRef<{ request: FocusRequest; input: HTMLElement }>(undefined);
  useEffect(() => {
    // A new request has not reached anything yet. Let go of the previous field.
    if (reached.current?.request !== request) reached.current = undefined;
    if (!request.key) return;
    const input = target(request.key);
    if (!input) return;
    // An unrelated layout change must not pull focus back to a field the user has left.
    if (reached.current?.input === input) return;
    for (
      let group = input.closest('details');
      group;
      group = group.parentElement?.closest('details') ?? null
    )
      group.open = true;
    // Finish the jump before focus so the user's next click stays on its target.
    input.scrollIntoView({ block: 'center', behavior: 'instant' });
    input.focus({ preventScroll: true });
    reached.current = { request, input };
  }, [request, layout]);
}

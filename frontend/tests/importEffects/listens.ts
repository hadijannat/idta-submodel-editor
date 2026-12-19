// SPDX-License-Identifier: MPL-2.0
/** A module that registers a listener on the page as soon as it is imported. */
if (typeof window !== 'undefined') window.addEventListener('message', () => undefined);
export const listening = true;

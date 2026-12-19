// SPDX-License-Identifier: MPL-2.0
/** A module that uses the network and storage only when its functions are called. */
export const load = () => fetch('/api/studio/templates');
export const read = () => localStorage.getItem('draft');
export const listen = () => window.addEventListener('message', () => undefined);

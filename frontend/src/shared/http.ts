// SPDX-License-Identifier: MPL-2.0
/** The network for what both editors share. It never sends cookies. */
export const send = (url: string | URL, init: RequestInit = {}) =>
  fetch(url, { ...init, credentials: 'omit' });

// SPDX-License-Identifier: MPL-2.0
/** A module that sends a request on import through a browser object it reached under another name. */
const browser = globalThis.navigator;
browser?.sendBeacon?.('/api/studio/seen');
export const sent = true;

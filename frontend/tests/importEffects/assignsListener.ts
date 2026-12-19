// SPDX-License-Identifier: MPL-2.0
/** A module that starts listening on import by assigning a handler, without calling anything. */
globalThis.onmessage = () => undefined;
export const listening = true;

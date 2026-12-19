// SPDX-License-Identifier: MPL-2.0
/** A module that sets each handler on the page, as soon as it is imported. */
const nothing = () => undefined;
globalThis.onstorage = nothing;
globalThis.ononline = nothing;
globalThis.onoffline = nothing;
globalThis.onbeforeunload = nothing;
export const listening = true;

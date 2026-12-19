// SPDX-License-Identifier: MPL-2.0
/** A module that opens the browser database as soon as it is imported. */
export const database = indexedDB.open('studio');

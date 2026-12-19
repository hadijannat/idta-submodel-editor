// SPDX-License-Identifier: MPL-2.0
/** A module that reads browser storage as soon as it is imported, behind a guard. */
export const saved = typeof localStorage === 'undefined' ? null : localStorage.getItem('draft');

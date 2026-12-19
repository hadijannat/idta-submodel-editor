// SPDX-License-Identifier: MPL-2.0
/** A module that reads the address of the page as soon as it is imported. */
export const path = typeof location === 'undefined' ? '' : location.pathname;

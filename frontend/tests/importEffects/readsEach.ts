// SPDX-License-Identifier: MPL-2.0
/** A module that looks at the browser's stores and its history, as soon as it is imported. */
export const there = [typeof sessionStorage, typeof caches, typeof cookieStore, typeof history];

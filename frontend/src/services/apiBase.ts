// SPDX-License-Identifier: MPL-2.0
/**
 * Where the backend answers.
 *
 * Kept apart from the API client in `api.ts`, so that code which needs only
 * the address does not load the client. Supplier Studio is such code: it has
 * a client of its own in `studio/http.ts`.
 *
 * This module imports nothing and does nothing but read the build settings.
 */
export const API_BASE_URL = (
  import.meta.env.VITE_API_URL || (import.meta.env.PROD ? '' : 'http://localhost:8000')
).replace(/\/$/, '');

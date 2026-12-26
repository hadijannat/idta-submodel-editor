// Copyright (c) 2024-2025 Hadi Jannatabadi <h.jannatabadi@iat.rwth-aachen.de>
// SPDX-License-Identifier: MPL-2.0
/**
 * Application entry point.
 */

import React from 'react';
import ReactDOM from 'react-dom/client';
const managed = import.meta.env.VITE_STUDIO_WEB === '1';
const studio = managed || /^\/studio\/?$/.test(window.location.pathname);
// Separate lazy boundaries keep each production entry paired with its own stylesheet.
const App = managed
  ? React.lazy(() => import('./studio/StudioWeb'))
  : import.meta.env.VITE_STUDIO_STANDALONE === '1' || studio
    ? React.lazy(() => import('./studio/Studio'))
    : React.lazy(() => import('./App'));

if (studio) {
  document.title = 'Supplier Studio · IDTA Submodel Editor';
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', '#102f42');
  document.querySelector('link[rel="icon"]')?.setAttribute('href', '/studio-assets/mark.svg');
}

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <React.Suspense fallback={<div role="status">Opening editor…</div>}>
      <App />
    </React.Suspense>
  </React.StrictMode>
);

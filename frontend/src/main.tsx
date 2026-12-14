// Copyright (c) 2024-2025 Hadi Jannatabadi <h.jannatabadi@iat.rwth-aachen.de>
// SPDX-License-Identifier: MIT
/**
 * Application entry point.
 */

import React from 'react';
import ReactDOM from 'react-dom/client';
const studio = /^\/studio\/?$/.test(window.location.pathname);
const App = React.lazy(() =>
  import.meta.env.VITE_STUDIO_STANDALONE === '1' || studio ? import('./studio/Studio') : import('./App')
);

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

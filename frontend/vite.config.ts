import { defineConfig } from 'vite';
import { configDefaults } from 'vitest/config';
import react from '@vitejs/plugin-react';

// https://vitejs.dev/config/
export default defineConfig({
  plugins: [
    react(),
    {
      name: 'studio-web-build',
      apply: 'build',
      generateBundle() {
        // A managed server must fail startup when given a Classic or desktop build.
        if (process.env.VITE_STUDIO_WEB === '1') {
          if (process.env.VITE_STUDIO_STANDALONE === '1')
            this.error('Choose one Studio deployment mode.');
          this.emitFile({ type: 'asset', fileName: '.studio-web', source: '1' });
        }
      },
    },
  ],
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/setupTests.ts'],
    exclude: [...configDefaults.exclude, 'e2e/**/*.spec.ts'],
  },
  server: {
    port: Number(process.env.VITE_PORT) || 8080,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
      '/health': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: 'dist',
    sourcemap: true,
    license: { fileName: 'studio-assets/dependencies.txt' },
  },
  resolve: {
    alias: {
      '@': '/src',
    },
  },
});

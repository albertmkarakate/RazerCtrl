/// <reference types="vitest/config" />
import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    // The backend; 127.0.0.1 rather than localhost, which can resolve to IPv6 and miss it.
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    // No test reaches a backend: each one stubs fetch, and an unexpected request fails it.
    restoreMocks: true,
    unstubGlobals: true,
  },
});

import { fileURLToPath } from 'node:url'

import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// The bundle is served by Flask from app/static/app, on the same origin as the
// API. That is the whole deployment story: one container, one port, no CORS.
//
// In development the proxy below stands in for that, so cookies, SameSite and
// the CSRF header behave exactly as they do in production. It is the only
// sanctioned development setup: a permissive CORS header added to avoid it
// would undo every layer app/security.py puts in the way.
export default defineConfig({
  plugins: [react()],
  base: '/static/app/',
  resolve: {
    // Mirrors the paths entry in tsconfig.json, which Vite does not read.
    alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) },
  },
  build: {
    outDir: '../app/static/app',
    emptyOutDir: true,
    // No asset is inlined as a data: URL, so the Content-Security-Policy can
    // keep img-src to 'self' with no data: at all.
    assetsInlineLimit: 0,
    sourcemap: false,
  },
  server: {
    port: 5173,
    proxy: {
      '/api': 'http://localhost:5000',
    },
  },
})

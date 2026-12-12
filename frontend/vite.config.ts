/// <reference types="vitest/config" />
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// In development the Django server runs on :8000. Proxying keeps the app and the API on one
// origin, so session cookies and CSRF work without CORS.
//
// The browser sends `Origin: http://127.0.0.1:5173` on every POST. Django compares that against
// its own host (:8000), sees a cross-origin write and rejects it with 403 before the view runs.
// So the proxy rewrites Origin to the target: from Django's side the request really is
// same-origin, which is what proxying is supposed to achieve. Dev server only — the deployed app
// serves the built files and the API from one host, so nothing rewrites anything there.
const django = 'http://127.0.0.1:8000'

const sameOrigin = {
  target: django,
  changeOrigin: true,
  configure: (proxy: { on: (event: string, handler: (request: { setHeader: (name: string, value: string) => void }) => void) => void }) => {
    proxy.on('proxyReq', (request) => request.setHeader('origin', django))
  },
}

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { '/api': sameOrigin, '/admin': sameOrigin, '/static': sameOrigin },
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test-setup.ts'],
  },
})

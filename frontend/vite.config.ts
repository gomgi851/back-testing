import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// In development the API runs separately on :8000 (uvicorn); in production
// FastAPI serves the built files and the API from the same origin.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': 'http://127.0.0.1:8000',
    },
  },
  build: {
    chunkSizeWarningLimit: 1200,
  },
})

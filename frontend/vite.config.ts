import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react()],
  build: { outDir: '../backend/fdv/web', emptyOutDir: true, chunkSizeWarningLimit: 900 },
  server: { proxy: Object.fromEntries(['/api', '/media', '/voix'].map(p => [p, 'http://127.0.0.1:7865'])) },
})

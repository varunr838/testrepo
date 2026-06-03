import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 3000,
    proxy: {
      '/analyze': 'http://127.0.0.1:8000',
      '/graph':   'http://127.0.0.1:8000',
      '/report':  'http://127.0.0.1:8000',
      '/stubs':   'http://127.0.0.1:8000',
      '/ai-report': 'http://127.0.0.1:8000',
      '/stream':  { target: 'ws://127.0.0.1:8000', ws: true },
    },
  },
})

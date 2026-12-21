import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { viteSingleFile } from 'vite-plugin-singlefile'

// One self-contained HTML file: opens from disk, no server, no network request.
//   default mode → ../index.html (the design pack's prototype; the folder is never emptied)
//   --mode live  → dist-live/index.html (the page the service serves)
export default defineConfig(({ mode }) => ({
  base: './',
  plugins: [react(), tailwindcss(), viteSingleFile()],
  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
  build: {
    outDir: mode === 'live' ? 'dist-live' : '..',  // prototype → final/index.html
    emptyOutDir: mode === 'live',
    chunkSizeWarningLimit: 4000,
  },
}))

import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { viteSingleFile } from 'vite-plugin-singlefile'

// One self-contained HTML file: opens from disk, no server, no network request.
//   --mode live  → dist-live/index.html (the live page; `npm run build`)
//   default mode → dist-proto/index.html (the design prototype; `npm run build:proto`)
// Neither build writes outside this folder. The parent folder's index.html is the
// page the service serves from disk on every request; it is replaced only by the
// deploy step, never by a build.
export default defineConfig(({ mode }) => ({
  base: './',
  plugins: [react(), tailwindcss(), viteSingleFile()],
  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
  build: {
    outDir: mode === 'live' ? 'dist-live' : 'dist-proto',
    emptyOutDir: true,
    chunkSizeWarningLimit: 4000,
  },
}))

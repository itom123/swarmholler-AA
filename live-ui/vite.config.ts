import { fileURLToPath } from 'node:url'
import { defineConfig, type Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { viteSingleFile } from 'vite-plugin-singlefile'

const KIT = '/src/components/liquid-glass/'
const slashed = (path = '') => path.replaceAll('\\', '/')

function glassStart(): Plugin {
  return {
    name: 'glass-start',
    enforce: 'pre',
    resolveId: (source, importer) =>
      source === './engine' && slashed(importer).includes(KIT) ? slashed(fileURLToPath(new URL('./src/ui/glass-start.ts', import.meta.url))) : null,
    transform: (code, id) => (slashed(id).split('?')[0].endsWith(`${KIT}engine.ts`) ? { code: `${code}\nexport { VERTEX, FRAGMENT, MIX }\n`, map: null } : null),
  }
}

export default defineConfig({
  base: './',
  plugins: [glassStart(), react(), tailwindcss(), viteSingleFile()],
  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
  build: {
    outDir: 'dist-live',
    emptyOutDir: true,
    chunkSizeWarningLimit: 4000,
  },
})

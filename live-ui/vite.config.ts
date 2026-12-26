import { fileURLToPath } from 'node:url'
import { runInNewContext } from 'node:vm'
import { build, defineConfig, parseAst, transformWithOxc, type Plugin, type Rolldown } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { viteSingleFile } from 'vite-plugin-singlefile'

const KIT = '/src/components/liquid-glass/'
const LENT = 'virtual:lent-glass'
const STANDS_IN = /^(@ui-sdk\/react\/(switch|checkbox|slider|field)|\.\.\/glass-counter)$/
const GIVEN = { react: 'React', 'react/jsx-runtime': 'Jsx', 'react-dom': 'ReactDom', 'react-dom/client': 'ReactRoot' }
const slashed = (path = '') => path.replaceAll('\\', '/')
const here = (path: string) => slashed(fileURLToPath(new URL(path, import.meta.url)))

function glassStart(): Plugin {
  return {
    name: 'glass-start',
    enforce: 'pre',
    resolveId: (source, importer) =>
      source === './engine' && slashed(importer).includes(KIT) ? here('./src/ui/glass-start.ts') : null,
    transform: (code, id) => (slashed(id).split('?')[0].endsWith(`${KIT}engine.ts`) ? { code: `${code}\nexport { VERTEX, FRAGMENT, MIX }\n`, map: null } : null),
  }
}

function adopted(): Plugin {
  return {
    name: 'adopted-controls',
    enforce: 'pre',
    resolveId(source, importer) {
      const from = slashed(importer)
      if (!from.includes(`${KIT}controls/`)) return null
      if (STANDS_IN.test(source)) return here('./src/reader-glass/adopt.tsx')
      if (source === './glass/useGlassCanvas') return here('./src/reader-glass/lit.ts')
      return source === './glass/draw' && from.endsWith('/RangeSlider.tsx') ? here('./src/reader-glass/track.ts') : null
    },
  }
}

function browserNames(code: string): string[] {
  const language = new Set<string>(runInNewContext('Object.getOwnPropertyNames(globalThis)'))
  const names = new Set<string>()
  JSON.stringify(parseAst(code), (_, node) => {
    if (node?.type === 'Identifier' && !language.has(node.name)) names.add(node.name)
    return node
  })
  return [...names]
}

function lentGlass(): Plugin {
  return {
    name: 'lent-glass',
    resolveId: (source) => (source === LENT ? `\0${LENT}` : null),
    async load(id) {
      if (id !== `\0${LENT}`) return null
      const [{ output: [{ code, moduleIds }] }] = (await build({
        configFile: false,
        logLevel: 'error',
        plugins: [glassStart(), adopted()],
        resolve: { alias: { '@': here('./src') } },
        define: { 'process.env.NODE_ENV': '"production"' },
        build: {
          write: false,
          minify: false,
          target: 'esnext',
          lib: { entry: here('./src/reader-glass/index.tsx'), formats: ['iife'], name: 'glass' },
          rolldownOptions: { external: Object.keys(GIVEN), output: { globals: GIVEN, codeSplitting: false } },
        },
      })) as Rolldown.RolldownOutput[]
      for (const file of moduleIds) if (!file.startsWith('\0')) this.addWatchFile(file.split('?')[0])
      const given = Object.entries(GIVEN).map(([name, as]) => `import * as ${as} from '${name}'`)
      const whole = `${given.join('\n')}\nexport default (borrower) => {\n${code}\nreturn glass\n}\n`
      const bound = Object.fromEntries(browserNames(whole).map((name) => [name, `borrower.${name}`]))
      return (await transformWithOxc(whole, 'lent-glass.js', { define: { ...bound, window: 'borrower', self: 'borrower', globalThis: 'borrower' } })).code
    },
  }
}

export default defineConfig({
  base: './',
  plugins: [glassStart(), lentGlass(), react(), tailwindcss(), viteSingleFile()],
  resolve: { alias: { '@': here('./src') } },
  build: {
    outDir: 'dist-live',
    emptyOutDir: true,
    chunkSizeWarningLimit: 4000,
  },
})

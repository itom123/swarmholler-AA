/**
 * Entry. Two builds from one source:
 *   npm run build       → ../index.html  the design prototype: simulated service, previews, Prototype controls
 *   npm run build:live  → dist-live/index.html  the live page: live-adapter.ts only (no sample data, no previews)
 */
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '@fontsource-variable/geist'
import '@fontsource-variable/geist-mono'
import './app.css'
import './app/shell.css'
import { Shell } from './app/Shell'
import { installDropGuard } from './library/file-drop'
import type { Adapter } from './library/types'
import type { PreviewPlan } from './library/preview'
import type { ComponentType } from 'react'

const params = new URLSearchParams(location.search)

// Theme follows the system unless ?theme= forces it (index.html also sets it before paint).
const forced = params.get('theme')
const media = matchMedia('(prefers-color-scheme: dark)')
const applyTheme = () =>
  document.documentElement.setAttribute('data-theme', forced === 'dark' || forced === 'light' ? forced : media.matches ? 'dark' : 'light')
applyTheme()
media.addEventListener('change', applyTheme)

async function boot() {
  let adapter: Adapter
  let preview: PreviewPlan | null = null
  let Dock: ComponentType<{ plan: PreviewPlan; onClearJobs: () => void }> | undefined
  if (import.meta.env.MODE === 'live') {
    const { createLiveAdapter } = await import('./library/live-adapter')
    adapter = createLiveAdapter()
  } else {
    const { previewService, previewScript } = await import('./library/preview')
    Dock = (await import('./ui/ProtoDock')).ProtoDock
    const name = params.get('preview') ?? 'default'
    const d7 = params.get('d7') === '1'
    adapter = previewService(name === 'default' ? '' : name, d7)
    preview = { name, script: previewScript(name), d7, boxes: params.get('boxes') === '1', still: params.get('still') === '1' }
  }
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <Shell adapter={adapter} preview={preview} Dock={Dock} />
    </StrictMode>,
  )
}

// A stray file drop never makes the browser open or download the file and leave the Library.
installDropGuard()
void boot()

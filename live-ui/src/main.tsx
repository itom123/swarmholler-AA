/**
 * Entry. Two builds from one source:
 *   npm run build        → dist-live/index.html   the live page: live-adapter.ts only (no sample data, no previews)
 *   npm run build:live   → the same build, after `npm run typecheck`
 *   npm run build:proto  → dist-proto/index.html  the design prototype: simulated service, previews, Prototype controls
 * index.html carries data-build="%MODE%": "live" in the live build, "production" in the prototype.
 * Neither build touches ../index.html, the page the service serves. Deploy only with tools/deploy_ui.py (see docs/UI.md).
 */
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '@fontsource-variable/geist'
import '@fontsource-variable/geist-mono'
import './app.css'
import { App } from './App'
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
      <App adapter={adapter} preview={preview} Dock={Dock} />
    </StrictMode>,
  )
}

void boot()

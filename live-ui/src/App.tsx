import { useEffect, useState } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { GlassToaster } from '@/components/liquid-glass/glass-toast'
import { focusSearch, moveByRow, wantsSearch } from '@/app/keys'
import { A } from '@/app/router'
import { toast } from '@/app/toast'
import { T } from '@/library/copy'
import { createLiveAdapter } from '@/library/live-adapter'
import { createLiveApi } from '@/library/live-api'
import { LZ } from '@/library/live-copy'
import { GearIcon } from '@/ui/icons'
import { SearchScreen } from '@/ui/SearchScreen'
import { HostSettings } from './HostSettings'

const adapter = createLiveAdapter({ remote: true })
const liveApi = createLiveApi({ host: true })

export function App() {
  const [host, setHost] = useState(false)
  const [open, setOpen] = useState(false)

  useEffect(() => {
    void liveApi.status().then((status) => setHost(!!status.admin), () => {})
  }, [])

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (!wantsSearch(event)) return
      event.preventDefault()
      focusSearch()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [])

  return (
    <>
      <a className="skip" href="#main">{T.skip}</a>
      <div className="page-band">
        <header className="gh col" role="banner">
          <A to="/" className="gh__brand" title={T.eyebrow}>
            <span className="idx">261216</span>{' '}
            <span className="gh__brand-text">{T.eyebrow}</span>
          </A>
          {host && (
            <div className="gh__end">
              <GlassButton size="md" className="w-10 !px-0" aria-label={LZ.host.sources} title={LZ.host.sources} onClick={() => setOpen(true)}><GearIcon /></GlassButton>
            </div>
          )}
        </header>
      </div>
      <div id="main" className="content" tabIndex={-1} onKeyDown={moveByRow}>
        <SearchScreen adapter={adapter} liveApi={liveApi} />
      </div>
      {open && <HostSettings onClose={() => setOpen(false)} />}
      <GlassToaster toaster={toast} side="bottom" align="end" gather={matchMedia('(pointer: coarse)').matches ? false : undefined} />
    </>
  )
}

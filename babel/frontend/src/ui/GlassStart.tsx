import { Activity, useEffect, useState, type ReactNode } from 'react'
import { flushSync } from 'react-dom'
import { glassReady, glassStarted } from './glass-start'

export function GlassStart({ children }: { children: ReactNode }) {
  const [shown, setShown] = useState(true)
  useEffect(() => {
    if (glassReady()) return
    let here = true
    void glassStarted.then(() => {
      if (!here) return
      const focused = document.activeElement as HTMLElement | null
      const top = window.scrollY
      flushSync(() => setShown(false))
      flushSync(() => setShown(true))
      if (focused && focused !== document.activeElement) focused.focus({ preventScroll: true })
      window.scrollTo(0, top)
    })
    return () => { here = false }
  }, [])
  return <Activity mode={shown ? 'visible' : 'hidden'}>{children}</Activity>
}

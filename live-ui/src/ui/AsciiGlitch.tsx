import { useEffect, useRef } from 'react'
import { mount } from './ascii'

/** B7b · the no-result art on its dark plate. Decorative: the caller writes "No matches" in text. */
export function AsciiGlitch({ labels, still = false }: { labels: readonly string[]; still?: boolean }) {
  const host = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!host.current) return
    return mount(host.current, labels, { still })
  }, [labels, still])
  return (
    <div className="ascii-plate">
      <div ref={host} className="ascii-host" />
    </div>
  )
}

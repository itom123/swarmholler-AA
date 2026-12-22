import { useEffect, useRef } from 'react'
import { mount } from './ascii'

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

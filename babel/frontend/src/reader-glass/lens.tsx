import { memo, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { GlassLens } from '@/components/liquid-glass/glass-lens'
import { keyOf, optionsOf } from './look'
import { fadeFrom } from './motion'

export const Segments = memo(function Segments({ at, chosen, from, upright }: { at: HTMLElement; chosen: string | null; from: string | null; upright: boolean }) {
  const [settled, settle] = useState(from === null || from === chosen)
  const shown = settled ? chosen : from
  const option = optionsOf(at).find((each) => keyOf(each) === shown)
  useLayoutEffect(() => {
    at.dataset.lens = ''
    return () => { delete at.dataset.lens }
  }, [at])
  useEffect(() => {
    if (settled) return
    const seen = new IntersectionObserver(() => settle(true))
    seen.observe(at)
    return () => seen.disconnect()
  }, [at, settled])
  return (
    <>
      {createPortal(<GlassLens value={shown} orientation={upright ? 'vertical' : 'horizontal'} />, at)}
      {option && createPortal(<span aria-hidden data-glass-highlight="" className="chosen" />, option)}
    </>
  )
})

type Count = { lit: number }

function Seat({ into, isMain, count }: { into: HTMLElement; isMain: boolean; count: Count }) {
  const ref = useRef<HTMLSpanElement>(null)
  useLayoutEffect(() => {
    const seat = ref.current
    return () => { if (!count.lit) fadeFrom(into, seat, { scale: 0.6 }) }
  }, [into, count])
  return createPortal(<span ref={ref} aria-hidden className="seat"><span className="chosen" data-glass-highlight={isMain ? '' : undefined} /></span>, into)
}

export const Pills = memo(function Pills({ at, lit }: { at: HTMLElement; lit: string }) {
  const ids = lit ? lit.split(' ') : []
  const main = useRef<string | null>(null)
  if (!main.current || !ids.includes(main.current)) main.current = ids.at(-1) ?? null
  const count = useRef<Count>({ lit: 0 }).current
  count.lit = ids.length
  return (
    <>
      {createPortal(<GlassLens value={main.current} orientation="horizontal" />, at)}
      {ids.map((id) => <Seat key={id} into={document.getElementById(id)!} isMain={id === main.current} count={count} />)}
    </>
  )
})

import { memo, useLayoutEffect, useRef } from 'react'
import { createPortal } from 'react-dom'
import { fadeFrom, isStill, springOf } from './motion'

const TRAVEL_MS = 560
const RECENT_MS = 900

type Spot = { left: number; top: number; width: number; height: number; at: number }

const shown = new Map<HTMLElement, string>()
const spots = new Map<string, Spot>()

function spotOf(halo: HTMLElement): Spot {
  const { left, top, width, height } = halo.getBoundingClientRect()
  return { left, top, width, height, at: performance.now() }
}

export function rememberHalos() {
  for (const [halo, group] of shown) spots.set(group, spotOf(halo))
}

export const Halo = memo(function Halo({ at, around, group, isAlone }: { at: HTMLElement; around: HTMLElement; group: string; isAlone: boolean }) {
  const ref = useRef<HTMLSpanElement>(null)
  useLayoutEffect(() => {
    const halo = ref.current!
    const fit = () => {
      const { offsetWidth, offsetHeight, offsetLeft, offsetTop } = around
      const isInside = around !== at
      Object.assign(halo.style, { left: `${isInside ? offsetLeft : 0}px`, top: `${isInside ? offsetTop : 0}px`, width: `${offsetWidth}px`, height: `${offsetHeight}px`, borderRadius: getComputedStyle(around).borderRadius })
    }
    fit()
    const sizes = new ResizeObserver(fit)
    sizes.observe(around)
    const from = isAlone ? undefined : spots.get(group)
    const to = spotOf(halo)
    if (from?.width && to.width && to.at - from.at < RECENT_MS && !isStill()) {
      const move = `translate(${from.left - to.left}px, ${from.top - to.top}px) scale(${from.width / to.width}, ${from.height / to.height})`
      halo.animate([{ transform: move, transformOrigin: '0 0' }, { transform: 'none', transformOrigin: '0 0' }], { duration: TRAVEL_MS, easing: springOf(halo) })
    } else halo.dataset.new = ''
    shown.set(halo, group)
    return () => {
      sizes.disconnect()
      shown.delete(halo)
      if (isAlone) fadeFrom(at, halo, { scale: 1.12 })
    }
  }, [at, around, group, isAlone])
  return createPortal(<span ref={ref} aria-hidden className="halo" />, at)
})

import { useEffect } from 'react'
import { glassTokens } from '@/components/liquid-glass/controls/glass/tokens'
import { useGlassCanvas as usePlainCanvas } from '@/components/liquid-glass/controls/glass/useGlassCanvas'
import { colours, forgetColours } from './colours'

type Spec = Parameters<typeof usePlainCanvas>[0]

const WHITE = '#ffffff'
const line = Object.getOwnPropertyDescriptor(CanvasRenderingContext2D.prototype, 'strokeStyle')!
const litLines = new WeakSet<CanvasRenderingContext2D>()
const drawn = new Set<() => void>()

function lightLines(ctx: CanvasRenderingContext2D) {
  if (litLines.has(ctx)) return
  litLines.add(ctx)
  Object.defineProperty(ctx, 'strokeStyle', { ...line, set(color) { line.set!.call(this, color === WHITE ? colours().knob : color) } })
}

export function useGlassCanvas(spec: Spec): ReturnType<typeof usePlainCanvas> {
  const canvas = usePlainCanvas({
    ...spec,
    draw: (under, over, tokens, theme) => {
      const { track, accent, knob, knobEdge, shaded } = colours()
      lightLines(under)
      const lens = spec.draw(under, over, { ...tokens, track, accent }, theme)
      const [frostCenter, frostEdge] = lens.frostCenter ? [knob, knobEdge] : [shaded(tokens.frostCenter), shaded(tokens.frostEdge)]
      return { ...lens, frostCenter, frostEdge }
    },
  })
  const { invalidate } = canvas
  useEffect(() => {
    drawn.add(invalidate)
    return () => { drawn.delete(invalidate) }
  }, [invalidate])
  return canvas
}

export function relight() {
  forgetColours()
  const { style, dataset } = document.body
  style.setProperty('--glass-surface', colours().shaded(glassTokens[dataset.tone === 'dark' ? 'dark' : 'light'].surface))
  for (const redraw of drawn) redraw()
  for (const host of document.querySelectorAll('[data-glass-host]')) host.dispatchEvent(new Event('glass-measure'))
}

import { drawTrack as drawPlain, roundRect } from '@/components/liquid-glass/controls/glass/draw'

export * from '@/components/liquid-glass/controls/glass/draw'

export type Paint = { color: string; isWedge: boolean; isHeld: boolean }
type Drawing = Parameters<typeof drawPlain>[1]

const THIN = 0.3
const THICK = 1.25
const KNOB = { width: 4.125, height: 2.125 }
const LIFT = { color: 'rgba(29, 29, 31, 0.24)', blur: 4, drop: 1 }
const STOP = /^(.+?)\s+([\d.]+)%$/

let probe: CanvasRenderingContext2D | null = null

export const written = (paint: Paint) => JSON.stringify(paint)

function plainColor(color: string): string {
  probe ??= document.createElement('canvas').getContext('2d')!
  probe.fillStyle = '#000'
  probe.fillStyle = color
  return probe.fillStyle
}

function partsOf(list: string): string[] {
  const parts = ['']
  let depth = 0
  for (const letter of list) {
    if (letter === '(') depth += 1
    if (letter === ')') depth -= 1
    if (letter === ',' && !depth) parts.push('')
    else parts[parts.length - 1] += letter
  }
  return parts.map((part) => part.trim())
}

export function stopsOf(gradient: string): [number, string][] {
  const [, ...stops] = partsOf(gradient.slice(gradient.indexOf('(') + 1, gradient.lastIndexOf(')')))
  return stops.map((stop, index) => {
    const placed = STOP.exec(stop)
    return placed ? [Number(placed[2]) / 100, placed[1]] : [index / Math.max(1, stops.length - 1), stop]
  })
}

function drawGradient(ctx: CanvasRenderingContext2D, { x, y, length, height, accent }: Drawing) {
  const fill = ctx.createLinearGradient(x, 0, x + length, 0)
  for (const [at, color] of stopsOf(accent)) fill.addColorStop(Math.min(1, Math.max(0, at)), plainColor(color))
  roundRect(ctx, x, y - height / 2, length, height, height / 2)
  ctx.fillStyle = fill
  ctx.fill()
}

function drawWedge(ctx: CanvasRenderingContext2D, { x, y, length, height, fillEnd, track, accent }: Drawing) {
  const [thin, thick] = [(height * THIN) / 2, (height * THICK) / 2]
  const shape = new Path2D()
  shape.arc(x + thin, y, thin, Math.PI / 2, Math.PI * 1.5)
  shape.arc(x + length - thick, y, thick, -Math.PI / 2, Math.PI / 2)
  shape.closePath()
  ctx.fillStyle = track
  ctx.fill(shape)
  ctx.save()
  ctx.beginPath()
  ctx.rect(x, y - thick, fillEnd - x, 2 * thick)
  ctx.clip()
  ctx.fillStyle = accent
  ctx.fill(shape)
  ctx.restore()
}

function liftKnob(ctx: CanvasRenderingContext2D, { x, y, length, height, fillEnd }: Drawing) {
  const [half, reach] = [(height * KNOB.height) / 2, (height * KNOB.width) / 2]
  const center = Math.min(x + length - reach, Math.max(x + reach, fillEnd))
  const ratio = ctx.getTransform().a
  const knob = new Path2D()
  knob.arc(center - reach + half, y, half, Math.PI / 2, Math.PI * 1.5)
  knob.arc(center + reach - half, y, half, -Math.PI / 2, Math.PI / 2)
  knob.closePath()
  const around = new Path2D()
  around.rect(center - 2 * reach, y - 3 * half, 4 * reach, 6 * half)
  around.addPath(knob)
  ctx.save()
  ctx.clip(around, 'evenodd')
  Object.assign(ctx, { shadowColor: LIFT.color, shadowBlur: LIFT.blur * ratio, shadowOffsetY: LIFT.drop * ratio, fillStyle: '#fff' })
  ctx.fill(knob)
  ctx.restore()
}

export function drawTrack(ctx: CanvasRenderingContext2D, drawing: Drawing) {
  const { color, isWedge, isHeld }: Paint = JSON.parse(drawing.accent)
  const painted = { ...drawing, accent: color }
  if (isWedge) drawWedge(ctx, painted)
  else if (color.startsWith('linear-gradient(')) drawGradient(ctx, painted)
  else drawPlain(ctx, painted)
  if (!isHeld) liftKnob(ctx, painted)
}

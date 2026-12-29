import { drawStroke } from '../js/ink.js'

const NATURAL = 96 / 227
const LARGER = 1.5
const ROOM = { wide: 0.86, high: 0.62 }
const PAD = 20
const APART = 14
const SLACK = 0.008

let slip = null

function build() {
  slip = Object.assign(document.createElement('div'), { id: 'tablet-slip', hidden: true })
  slip.setAttribute('role', 'img')
  slip.append(document.createElement('canvas'))
  document.body.append(slip)
}

export const isOpen = () => !!slip && !slip.hidden

export function close() {
  if (!isOpen()) return false
  slip.hidden = true
  return true
}

export const under = (notes, u, v) => notes?.find(({ x, y, wide, high }) => u > x - SLACK && u < x + wide + SLACK && v > y - SLACK && v < y + high + SLACK) ?? null

function paint(canvas, { w, h, strokes }) {
  const most = [innerWidth * ROOM.wide - 2 * PAD, innerHeight * ROOM.high - 2 * PAD]
  const scale = Math.min(NATURAL * LARGER, most[0] / Math.max(1, w), most[1] / Math.max(1, h))
  const sharp = Math.min(3, devicePixelRatio || 1)
  const [wide, high] = [Math.max(24, w * scale), Math.max(24, h * scale)]
  Object.assign(canvas, { width: Math.round(wide * sharp), height: Math.round(high * sharp) })
  Object.assign(canvas.style, { width: `${wide}px`, height: `${high}px` })
  const pen = canvas.getContext('2d')
  const [across, down] = [canvas.width, canvas.height]
  for (const stroke of strokes(across / scale / sharp, down / scale / sharp)) drawStroke(pen, stroke, across, down)
  return [wide + 2 * PAD, high + 2 * PAD]
}

export function open(note, [x, y], name) {
  if (!slip) build()
  slip.setAttribute('aria-label', name)
  const [wide, high] = paint(slip.firstChild, note)
  const left = Math.min(innerWidth - wide - APART, Math.max(APART, x - wide / 2))
  const top = Math.min(innerHeight - high - APART, Math.max(APART, y - high / 2))
  Object.assign(slip.style, { left: `${left}px`, top: `${top}px` })
  slip.hidden = false
}

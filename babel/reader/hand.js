import { inkSettings, TOOL_KIND } from '../js/ink.js'

const [CELL, ACROSS, TIP] = [156, 7, 18]
const WIDE = 46
const MARKS = ['yellow', 'pink', 'green', 'blue', 'orange', 'violet']
const COLOURS = { pen: ['ink', 'black', 'red', 'blue', 'green'], pencil: ['graphite', 'red', 'blue'], chisel: MARKS, round: MARKS, eraser: ['rubber'] }
const ORDER = Object.entries(COLOURS).flatMap(([kind, colours]) => colours.map((colour) => `${kind} ${colour}`))
const SHADE = '20,22,28'
const SLANT = (-72 * Math.PI) / 180

export const BEFORE = Math.ceil((WIDE * TIP) / CELL)
export const REACH = Math.ceil(WIDE - (WIDE * TIP) / CELL)

export function cellOf(tool, settings = inkSettings) {
  const { color, tip } = settings.get(tool)
  const kind = { pen: 'pen', pencil: 'pencil', marker: tip === 'round' ? 'round' : 'chisel' }[TOOL_KIND[tool]] ?? 'eraser'
  return Math.max(ORDER.indexOf(`${kind} ${color}`), ORDER.indexOf(`${kind} ${COLOURS[kind][0]}`))
}

export async function hand() {
  const image = new Image()
  image.src = new URL('hand.webp', import.meta.url).href
  await image.decode()
  return image
}

const LINES = {
  ring(line, { across }) { line.arc(0, 0, across / 2, 0, 2 * Math.PI) },
  dot(line, { across }) { line.arc(0, 0, across / 2, 0, 2 * Math.PI) },
  edge(line, { across, thin }) { line.rect(-across / 2, -thin / 2, across, thin) },
  film(line, { across, thin }) { line.roundRect(-across / 2, -thin / 2, across, thin, 1) },
}

export function painted({ size, before, mark, cell }, scale, image) {
  const canvas = document.createElement('canvas')
  canvas.width = canvas.height = Math.round(size * scale)
  const ink = canvas.getContext('2d')
  ink.scale(canvas.width / size, canvas.height / size)
  ink.translate(before, before)
  ink.save()
  if (mark.shape === 'edge') ink.rotate(SLANT)
  ink.beginPath()
  LINES[mark.shape](ink, mark)
  ink.fillStyle = mark.fill
  ink.fill()
  ink.lineWidth = 0.75
  ink.strokeStyle = `rgba(${SHADE},${mark.line})`
  ink.stroke()
  ink.restore()
  if (image && cell !== null) {
    ink.imageSmoothingQuality = 'high'
    ink.drawImage(image, (cell % ACROSS) * CELL, Math.floor(cell / ACROSS) * CELL, CELL, CELL, (-WIDE * TIP) / CELL, (-WIDE * TIP) / CELL, WIDE, WIDE)
  }
  return canvas.toDataURL()
}

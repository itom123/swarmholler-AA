import { COVERS, lightOf } from './lights.js'
import type { Placed } from './pictures'
import type { Lit, Row, SheetSize, Small, Whole } from './notebooks'

type Mark = { isMarker: boolean; isPencil: boolean; paint: string; high: number; low: number; run: (path: (width: number) => Path2D) => void }
export type Drawing = { marks: Mark[]; rows: Row[]; lit: Lit[]; placed: Placed[] }

const STEP = 8
const NIB = 0.951
const PENCILS = new Set([1, 7, 13, 14])
const MARKERS = new Set([5, 18, 23])
const PENCIL = 0.8
const FINEST = 0.5
const RULE = 'rgb(20 24 40 / 0.16)'
const WAITING = 'rgb(20 24 40 / 0.07)'
const DOT = 'rgb(20 24 40 / 0.3)'
const INK = '#17171a'
const PITCH = { small: 52, medium: 78, large: 104 }
const DOTS = { small: 42.4, medium: 63.6, large: 84.8 }
const FIRST_LINE = 156
const MARGIN = 209
export const TYPE = "'Iowan Old Style', Charter, 'Bitstream Charter', Georgia, Cambria, 'Songti SC', 'Noto Serif CJK SC', SimSun, serif"

const CLEAR = 128
const LIKE_INK = 0.1
const DIM = 0.86
const GLOW = 0.17
const NIGHT = 0.0235
const GAMMA = 2.2
const BRIGHT = [0.213, 0.715, 0.072] as const

export const turned = (colour: number[]) => {
  const light = BRIGHT.reduce((sum, share, k) => sum + share * colour[k]!, 0)
  return colour.map((value) => 255 + value - 2 * light)
}

export function glowOf([r, g, b, a]: number[]): number[] {
  const glow = [r!, g!, b!].map((value) => 255 * (NIGHT + GLOW * (value / 255) ** (2 * GAMMA)) ** (1 / GAMMA))
  return [...turned(glow).map(Math.round), Math.sqrt(a!)]
}

export function isLikeInk(pixels: Uint8ClampedArray): boolean {
  let clear = 0
  for (let k = 3; k < pixels.length; k += 4) if (pixels[k]! < CLEAR) clear += 1
  return clear > (LIKE_INK * pixels.length) / 4
}

export function forDarkPages(pixels: Uint8ClampedArray): void {
  for (let k = 0; k < pixels.length; k += 4) {
    const colour = turned([pixels[k]! * DIM, pixels[k + 1]! * DIM, pixels[k + 2]! * DIM])
    for (let part = 0; part < 3; part += 1) pixels[k + part] = colour[part]!
  }
}

const colourOf = ([r, g, b, a]: number[]) => `rgb(${r} ${g} ${b} / ${a})`

function spanOf(moves: number[], size: number, scale: number): [number, number] {
  let y = 0
  let high = Infinity
  let low = -Infinity
  for (let k = 1; k < moves.length; k += size) {
    y += moves[k]!
    high = Math.min(high, y)
    low = Math.max(low, y)
  }
  return [high / scale, low / scale]
}

export function drawingOf(said: Small | Whole): Drawing {
  const marks = said.strokes.map((stroke): Mark => {
    const [tool, paint] = stroke
    const kind = { isMarker: MARKERS.has(tool), isPencil: PENCILS.has(tool), paint }
    if (stroke.length === 4) {
      const [, , width, moves] = stroke
      const [high, low] = spanOf(moves, 2, 1)
      return {
        ...kind, high: high - width, low: low + width,
        run(path) {
          const line = path(width * NIB)
          let x = moves[0]!
          let y = moves[1]!
          line.moveTo(x, y)
          if (moves.length < 4) line.lineTo(x + 0.01, y)
          for (let k = 2; k < moves.length; k += 2) line.lineTo((x += moves[k]!), (y += moves[k + 1]!))
        },
      }
    }
    const moves = stroke[2]
    const [high, low] = spanOf(moves, 3, STEP)
    let widest = 0
    for (let k = 2; k < moves.length; k += 3) widest = Math.max(widest, moves[k]!)
    const edge = widest / STEP
    return {
      ...kind, high: high - edge, low: low + edge,
      run(path) {
        let x = moves[0]! / STEP
        let y = moves[1]! / STEP
        let last = kind.isMarker ? edge * NIB : (moves[2]! / STEP) * NIB
        let line = path(last)
        line.moveTo(x, y)
        if (moves.length < 6) line.lineTo(x + 0.01, y)
        for (let k = 3; k < moves.length; k += 3) {
          const now = kind.isMarker ? last : (moves[k + 2]! / STEP) * NIB
          if (Math.abs(now - last) >= FINEST) {
            last = now
            line = path(now)
            line.moveTo(x, y)
          }
          line.lineTo((x += moves[k]! / STEP), (y += moves[k + 1]! / STEP))
        }
      },
    }
  })
  return { marks, rows: said.rows, lit: said.lit, placed: said.placed ?? [] }
}

function rule(pen: CanvasRenderingContext2D, { template, left, top, wide }: SheetSize, from: number, to: number, fine: number) {
  const [kind, size = 'medium'] = template.split(' ') as [string, keyof typeof PITCH | undefined]
  if (!kind) return
  const right = left + wide
  const pitch = (kind === 'dots' ? DOTS : PITCH)[size] ?? PITCH.medium
  const down = (first: number, step: number, each: (y: number) => void) => { for (let y = first + Math.max(0, Math.floor((Math.max(from, top) - first) / step)) * step; y < to; y += step) each(y) }
  const across = (each: (x: number) => void) => { for (let x = Math.ceil(left / pitch) * pitch; x < right; x += pitch) each(x) }
  pen.fillStyle = kind === 'dots' ? DOT : RULE
  if (kind === 'lines' || kind === 'margin') down(Math.max(FIRST_LINE, 2 * pitch), pitch, (y) => pen.fillRect(left, y, wide, fine))
  if (kind === 'margin') pen.fillRect(Math.max(left, -810) + MARGIN, from, fine, to - from)
  if (kind === 'grid' || kind === 'hexagon') {
    down(0, pitch, (y) => pen.fillRect(left, y, wide, fine))
    across((x) => pen.fillRect(x, from, fine, to - from))
  }
  if (kind === 'dots') down(0, pitch, (y) => across((x) => pen.fillRect(x - fine, y - fine, 2 * fine, 2 * fine)))
}

function type(pen: CanvasRenderingContext2D, [x, y, size, style, text, wide]: Row) {
  pen.fillStyle = INK
  pen.font = `${size}px ${TYPE}`
  const own = pen.measureText(text).width
  pen.save()
  pen.translate(x, y)
  if (own > 0 && wide > 0) pen.scale(wide / own, 1)
  pen.fillText(text, 0, 0)
  pen.restore()
  if (style === 'bullet' || style === 'bullet2') {
    pen.beginPath()
    pen.arc(x - 24.5, y - 10.5, 4.6, 0, 7)
    if (style === 'bullet') pen.fill()
    else { pen.lineWidth = 2; pen.strokeStyle = INK; pen.stroke() }
  }
  if (style !== 'checkbox' && style !== 'checked') return
  pen.lineWidth = 2.5
  pen.strokeStyle = INK
  pen.beginPath()
  pen.roundRect(x - 43, y - 24.5, 27, 27, 4)
  if (style === 'checked') {
    pen.moveTo(x - 37, y - 10.5)
    pen.lineTo(x - 31, y - 4.5)
    pen.lineTo(x - 21, y - 17.5)
  }
  pen.stroke()
}

function hang(pen: CanvasRenderingContext2D, { picture, corners: [left, top, overX, overY, downX, downY], part: [x, y, right, bottom] }: Placed, from: number, to: number, isDark: boolean) {
  const heights = [top, overY, downY, overY + downY - top]
  if (Math.max(...heights) < from || Math.min(...heights) > to) return
  pen.save()
  pen.transform(overX - left, overY - top, downX - left, downY - top, left, top)
  if (picture) {
    const { wide, high } = picture
    pen.imageSmoothingQuality = 'high'
    pen.drawImage(isDark ? picture.dark : picture.light, x * wide, y * high, (right - x) * wide, (bottom - y) * high, 0, 0, 1, 1)
  } else {
    pen.fillStyle = WAITING
    pen.fillRect(0, 0, 1, 1)
  }
  pen.restore()
}

export function draw(canvas: HTMLCanvasElement, sheet: SheetSize, { marks, rows, lit, placed }: Drawing, from: number, to: number, isDark = false) {
  const pen = canvas.getContext('2d')
  if (!pen) return
  const scale = canvas.width / sheet.wide
  const light = (colour: string, covers?: number) => { const own = lightOf(colour, covers); return colourOf(isDark ? glowOf(own) : own) }
  pen.setTransform(1, 0, 0, 1, 0, 0)
  pen.clearRect(0, 0, canvas.width, canvas.height)
  pen.setTransform(scale, 0, 0, scale, -sheet.left * scale, -from * scale)
  rule(pen, sheet, from, to, Math.max(1.6, 0.8 / scale))
  for (const one of placed) hang(pen, one, from, to, isDark)
  const here = marks.filter(({ high, low }) => low >= from && high <= to)

  for (const [colour, , boxes] of lit) {
    pen.fillStyle = light(colour)
    for (const [x, y, wide, high] of boxes) if (y + high >= from && y <= to) pen.fillRect(x, y, wide, high)
  }

  const paint = (group: Mark[]) => {
    const [{ isMarker, isPencil, paint: colour }] = group as [Mark]
    const paths = new Map<number, Path2D>()
    const path = (width: number) => {
      const step = Math.max(FINEST, Math.round(width / FINEST) * FINEST)
      let line = paths.get(step)
      if (!line) paths.set(step, (line = new Path2D()))
      return line
    }
    for (const mark of group) mark.run(path)
    pen.strokeStyle = isMarker ? light(colour, COVERS.marker) : colour
    pen.globalAlpha = isPencil ? PENCIL : 1
    pen.lineCap = isMarker ? 'butt' : 'round'
    pen.lineJoin = 'round'
    for (const [width, line] of paths) {
      pen.lineWidth = Math.max(width, 0.7 / scale)
      pen.stroke(line)
    }
    pen.globalAlpha = 1
  }
  const grouped = (chosen: Mark[]) => {
    let group: Mark[] = []
    for (const mark of chosen) {
      if (group.length && (group[0]!.paint !== mark.paint || group[0]!.isPencil !== mark.isPencil)) {
        paint(group)
        group = []
      }
      group.push(mark)
    }
    if (group.length) paint(group)
  }
  grouped(here.filter(({ isMarker }) => isMarker))
  for (const row of rows) if (row[1] >= from - row[2] && row[1] - row[2] <= to) type(pen, row)
  grouped(here.filter(({ isMarker }) => !isMarker))
}

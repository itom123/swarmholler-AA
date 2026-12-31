import { COLOURS, COLOURS_ON_DARK, inkColour, isDark, lookAt } from './overprint.js'

const WHOLE = { x0: 0, y0: 0, x1: 1, y1: 1 }
const DARK = [28, 26, 24]
const LINE = { person: 'solid', place: 'solid', group: 'solid', work: 'wave', term: 'dots' }
const DROP = { latin: 0.17, eastern: 0.23, down: 0.6 }
const THICK = { solid: 0.05, wave: 0.046, dots: 0.066, least: 0.95 }
const WAVE = { high: 0.05, long: 0.36 }
const DOTS = { apart: 0.24 }
const CLEAR = { near: 0.055, side: 0.06, least: 0.14 }
const COVERED = 0.42
const STRENGTH = 0.92
const REACH = 0.4

export const lineOf = (kind) => LINE[kind] ?? 'solid'
export const dropOf = ({ isDown, isWide }) => (isDown ? DROP.down : isWide ? DROP.eastern : DROP.latin)

const clamp = (value, least, most) => Math.min(most, Math.max(least, value))

function depthOf(style, along, long, { t, em }) {
  if (style === 'solid') return Math.min(1, along + 0.5, long - along + 0.5) > 0 ? { at: 0, half: t / 2 } : null
  const waves = Math.max(1, Math.round((2 * long) / (WAVE.long * em))) / 2
  const turn = (2 * Math.PI * waves) / long
  const slope = WAVE.high * em * turn * Math.cos(turn * along)
  return { at: WAVE.high * em * Math.sin(turn * along), half: (t / 2) * Math.sqrt(1 + slope * slope) }
}

function coverAt(style, along, across, long, { t, em }) {
  if (style === 'dots') {
    const count = Math.max(2, Math.round(long / (DOTS.apart * em)))
    const step = long / count
    const centre = (clamp(Math.floor(along / step), 0, count - 1) + 0.5) * step
    return clamp(t / 2 + 0.5 - Math.hypot(along - centre, across), 0, 1)
  }
  const here = depthOf(style, along, long, { t, em })
  if (!here) return 0
  const ends = clamp(Math.min(along, long - along) + 0.5, 0, 1)
  return ends * clamp(Math.min(across + 0.5, here.at + here.half) - Math.max(across - 0.5, here.at - here.half), 0, 1)
}

function openRuns(isTaken, long, em) {
  const side = Math.max(1, Math.round(CLEAR.side * em))
  const blocked = new Uint8Array(long)
  for (let k = 0; k < long; k += 1) if (isTaken[k]) for (let n = Math.max(0, k - side); n <= Math.min(long - 1, k + side); n += 1) blocked[n] = 1
  const least = CLEAR.least * em
  let from = 0
  for (let k = 0; k <= long; k += 1) {
    if (k < long && !blocked[k]) continue
    if (k - from < least && k > from && !(from === 0 && k === long)) blocked.fill(1, from, k)
    from = k + 1
  }
  return blocked
}

export function drawMarks(picture, marks, { W, H, tilt = 0, ink = 'print' }) {
  if (!marks.length) return picture
  const { width, height, piece = WHOLE } = picture
  const scale = height / (piece.y1 - piece.y0) / H
  const across = width / (piece.x1 - piece.x0) / W
  const [left, top] = [piece.x0 * W * across, piece.y0 * H * scale]
  const lean = (x) => tilt * (x - 0.5 * W) * scale
  const pen = picture.data ? null : picture.getContext('2d')
  const spots = marks.map((mark) => {
    const em = mark.size * scale
    if (mark.isDown) {
      const x = mark.x * across - left - DROP.down * em
      return { mark, em, x0: x - REACH * em, x1: x + REACH * em, y0: mark.y0 * scale - top, y1: mark.y1 * scale - top, line: x, start: mark.y0 * scale - top, long: (mark.y1 - mark.y0) * scale }
    }
    const [x0, x1] = [mark.x0 * across - left, mark.x1 * across - left]
    const line = mark.y * scale - top + lean((mark.x0 + mark.x1) / 2) + dropOf(mark) * em
    return { mark, em, x0, x1, y0: line - REACH * em, y1: line + REACH * em, line, start: x0, long: x1 - x0 }
  }).filter(({ x0, x1, y0, y1, em }) => x1 > 0 && y1 > 0 && x0 < width && y0 < height && em > 3)
  if (!spots.length) return picture
  const rows = [clamp(Math.floor(Math.min(...spots.map(({ y0, em }) => y0 - em))), 0, height), clamp(Math.ceil(Math.max(...spots.map(({ y1, em }) => y1 + em))), 0, height)]
  const image = pen ? pen.getImageData(0, rows[0], width, rows[1] - rows[0]) : { data: picture.data }
  const lift = pen ? rows[0] : 0
  const high = pen ? rows[1] - rows[0] : height
  const { data } = image
  for (const { mark, em, x0, x1, y0, y1, line, start, long } of spots) {
    const style = lineOf(mark.kind)
    const isDown = !!mark.isDown
    const body = isDown
      ? { x0: clamp(Math.floor(x1), 0, width), x1: clamp(Math.ceil(x1 + 1.1 * em), 0, width), y0: clamp(Math.floor(y0) - lift, 0, high), y1: clamp(Math.ceil(y1) - lift, 0, high) }
      : { x0: clamp(Math.floor(x0), 0, width), x1: clamp(Math.ceil(x1), 0, width), y0: clamp(Math.floor(line - 1.05 * em) - lift, 0, high), y1: clamp(Math.ceil(line + 0.1 * em) - lift, 0, high) }
    if (body.x1 - body.x0 < 3 || body.y1 - body.y0 < 3) continue
    const look = lookAt(data, width, body, em)
    const onDark = isDark(look.whole)
    const sums = look.inked ? inkColour(data, width, body, look) : [0, 0, 0, 0]
    const own = sums[3] ? sums.slice(0, 3).map((sum) => sum / sums[3]) : onDark ? [235, 233, 228] : DARK
    const colour = ink === 'print' ? own : (onDark ? COLOURS_ON_DARK : COLOURS)[ink]
    const t = Math.max(THICK.least, THICK[style] * em)
    const [from, to] = [Math.floor(start), Math.ceil(start + long)]
    const lineOver = (k) => line + (isDown ? 0 : tilt * (k - (x0 + x1) / 2))
    const deep = Math.ceil(t / 2 + (style === 'wave' ? WAVE.high * em * 1.6 : 0) + 1)
    const near = t / 2 + (style === 'wave' ? WAVE.high * em : 0) + CLEAR.near * em + 0.5
    const at = (k, n) => (isDown ? 4 * ((k - lift) * width + n) : 4 * ((n - lift) * width + k))
    const isInside = (k, n) => (isDown ? k >= lift && k < lift + high && n >= 0 && n < width : k >= 0 && k < width && n >= lift && n < lift + high)
    const isTaken = new Uint8Array(to - from)
    const least = COVERED * look.most
    for (let k = from; k < to; k += 1) {
      const centre = lineOver(k)
      for (let n = Math.floor(centre - near); n <= Math.ceil(centre + near); n += 1) {
        if (Math.abs(n + 0.5 - centre) > near || !isInside(k, n)) continue
        const spot = at(k, n)
        const column = 3 * clamp(isDown ? 0 : k - body.x0, 0, body.x1 - body.x0 - 1)
        if (Math.max(Math.abs(data[spot] - look.paper[column]), Math.abs(data[spot + 1] - look.paper[column + 1]), Math.abs(data[spot + 2] - look.paper[column + 2])) > Math.max(least, look.least)) { isTaken[k - from] = 1; break }
      }
    }
    const blocked = openRuns(isTaken, to - from, em)
    for (let k = from; k < to; k += 1) {
      if (blocked[k - from]) continue
      const centre = lineOver(k)
      for (let n = Math.floor(centre) - deep; n <= Math.ceil(centre) + deep; n += 1) {
        if (!isInside(k, n)) continue
        const cover = STRENGTH * coverAt(style, k + 0.5 - start, n + 0.5 - centre, long, { t, em })
        if (cover <= 0.004) continue
        const spot = at(k, n)
        for (let channel = 0; channel < 3; channel += 1) data[spot + channel] += (colour[channel] - data[spot + channel]) * cover
      }
    }
  }
  if (pen) pen.putImageData(image, 0, rows[0])
  return picture
}

export function sampleOf(kind) {
  const style = lineOf(kind)
  const [wide, high] = [40, 6]
  if (style === 'solid') return `<svg viewBox="0 0 ${wide} ${high}" preserveAspectRatio="none" aria-hidden="true"><path d="M0 3H${wide}"/></svg>`
  if (style === 'dots') return `<svg viewBox="0 0 ${wide} ${high}" aria-hidden="true">${Array.from({ length: 10 }, (_, k) => `<circle cx="${2 + 4 * k}" cy="3" r="0.9"/>`).join('')}</svg>`
  const waves = Array.from({ length: 6 }, (_, k) => `Q${(k + 0.5) * 6.667} ${k % 2 ? 5.2 : 0.8} ${(k + 1) * 6.667} 3`).join('')
  return `<svg viewBox="0 0 ${wide} ${high}" aria-hidden="true"><path d="M0 3${waves}"/></svg>`
}

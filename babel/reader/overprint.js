import { leadOf, straightened, turnedBack } from './straight.js'
import { write } from './typeface.js'

const WHOLE = { x0: 0, y0: 0, x1: 1, y1: 1 }
const BAND = 384
const SLICE_MS = 7
const CELL = 1.5
const STEP = 2
const AROUND = { x: 0.16, up: 0.1, down: 0.08 }
const FLAT = 3
const OWN = { up: 0.6, down: 0.08 }
const HAIR = { from: 26, most: 0.02 }
const LEAST_INK = 14
const LEAST_COVER = 0.004
const FRINGE = 0.06
const GAP = 0.2
const FULL_INK = 0.88
const GROUND = 0.42
const DARK = [28, 26, 24]
export const COLOURS = { blue: [31, 62, 122], green: [28, 88, 62], red: [142, 38, 34] }
export const COLOURS_ON_DARK = { blue: [150, 185, 240], green: [150, 214, 178], red: [240, 160, 150] }

const clamp = (value, least, most) => Math.min(most, Math.max(least, value))
const clock = () => performance.now()

function pacer(isStale) {
  let since = clock()
  return async () => {
    if (clock() - since < SLICE_MS) return
    await new Promise((done) => setTimeout(done))
    if (isStale?.()) throw new Error('stale')
    since = clock()
  }
}

const counts = new Uint32Array(256)

function middleOf(data, wide, box, channel, near = null) {
  counts.fill(0)
  let all = 0
  for (let y = box.y0; y < box.y1; y += STEP) {
    for (let x = box.x0; x < box.x1; x += STEP) {
      const value = data[4 * (y * wide + x) + channel]
      if (near !== null && Math.abs(value - near) > 46) continue
      counts[value] += 1
      all += 1
    }
  }
  if (!all) return near ?? 255
  let [sum, value] = [0, 0]
  while (value < 255 && (sum += counts[value]) * 2 < all) value += 1
  return value
}

function paperUnder(data, wide, box, h) {
  const whole = [0, 1, 2].map((channel) => middleOf(data, wide, box, channel))
  const cells = Math.max(1, Math.round((box.x1 - box.x0) / (CELL * h)))
  const long = (box.x1 - box.x0) / cells
  const found = new Float32Array(3 * cells)
  for (let k = 0; k < cells; k += 1) {
    const cell = { ...box, x0: Math.floor(box.x0 + k * long), x1: Math.ceil(box.x0 + (k + 1) * long) }
    for (let channel = 0; channel < 3; channel += 1) found[3 * k + channel] = middleOf(data, wide, cell, channel, whole[channel])
  }
  const paper = new Float32Array(3 * (box.x1 - box.x0))
  let isFlat = true
  for (let k = 0; k < 3 * cells; k += 1) if (Math.abs(found[k] - whole[k % 3]) > FLAT) isFlat = false
  for (let x = 0; x < box.x1 - box.x0; x += 1) {
    const at = clamp((x + 0.5) / long - 0.5, 0, cells - 1)
    const [one, rest] = [Math.floor(at), at - Math.floor(at)]
    const two = Math.min(cells - 1, one + 1)
    for (let channel = 0; channel < 3; channel += 1) paper[3 * x + channel] = found[3 * one + channel] * (1 - rest) + found[3 * two + channel] * rest
  }
  return { paper, whole, isFlat }
}

const ROWS = { up: 1.7, down: 0.95, least: 0.4, below: 0.1 }
const RUN_ON = { gap: 0.55, far: 3 }
const RUN_APART = { gap: 1.3, far: 8 }
const STRONG = 0.34
const WEAK = 0.14

function snug(data, wide, high, line, box, h, { before, after, left, right }, runOn = RUN_ON) {
  const [x0, x1] = [Math.round(clamp(box.x0 - runOn.far * h, Math.max(0, Math.min(left, box.x0)), box.x0)), Math.round(clamp(box.x1 + runOn.far * h, box.x1, Math.min(wide, Math.max(right, box.x1))))]
  const top = clamp(Math.round(Math.max(line.base - ROWS.up * h, before + 0.04 * h)), 0, high)
  const foot = clamp(Math.round(Math.min(line.base + ROWS.down * h, after - ROWS.least * h)), 0, high)
  if (foot - top < 6 || x1 - x0 < 6) return box
  const band = { x0, x1, y0: top, y1: foot }
  const { ink, least: faint, most, across, down } = lookAt(data, wide, band, h)
  const least = Math.max(faint, STRONG * most)
  const [from, to] = [box.x0 - x0, box.x1 - x0]
  const rows = Array.from({ length: down }, (_, y) => { let sum = 0; for (let x = from; x < to; x += 1) if (ink[y * across + x] > least) sum += 1; return sum })
  const search = (start, end, step) => {
    let best = { y: start, sum: Infinity }
    for (let y = start; step > 0 ? y <= end : y >= end; y += step) {
      if (rows[y] < best.sum) best = { y, sum: rows[y] }
      if (rows[y] <= 0.002 * (to - from)) break
    }
    return best.y
  }
  const base = clamp(Math.round(line.base) - top, 1, down - 1)
  const y0 = search(clamp(Math.round(base - ROWS.least * h), 0, down - 1), 0, -1)
  const y1 = search(clamp(Math.round(base + ROWS.below * h), 0, down - 1), down - 1, 1)
  const filled = (x) => { for (let y = y0; y < y1; y += 1) if (ink[y * across + x] > least) return true; return false }
  const gap = Math.max(2, Math.round(runOn.gap * h))
  const reach = (start, step) => {
    let [edge, empty] = [start, 0]
    for (let x = start; x >= 0 && x < across && empty < gap; x += step) {
      if (filled(x)) { edge = x; empty = 0 } else empty += 1
    }
    return edge
  }
  return { x0: Math.max(0, Math.min(box.x0, x0 + reach(clamp(from, 0, across - 1), -1) - 1)), x1: Math.min(wide, Math.max(box.x1, x0 + reach(clamp(to, 0, across - 1), 1) + 2)), y0: top + y0, y1: top + y1 + 1 }
}

export function lookAt(data, wide, box, h) {
  const { paper, whole, isFlat } = paperUnder(data, wide, box, h)
  const [across, down] = [box.x1 - box.x0, box.y1 - box.y0]
  const ink = new Uint8Array(across * down)
  const under = Int16Array.from(paper, Math.round)
  counts.fill(0)
  for (let y = 0, to = 0; y < down; y += 1) {
    let at = 4 * ((box.y0 + y) * wide + box.x0)
    for (let p = 0, end = 3 * across; p < end; p += 3, at += 4, to += 1) {
      let far = data[at] - under[p]
      if (far < 0) far = -far
      let next = data[at + 1] - under[p + 1]
      if (next < 0) next = -next
      if (next > far) far = next
      next = data[at + 2] - under[p + 2]
      if (next < 0) next = -next
      if (next > far) far = next
      ink[to] = far
      counts[far] += 1
    }
  }
  let [noise, sum] = [0, 0]
  while (noise < 255 && (sum += counts[noise]) < 0.3 * across * down) noise += 1
  const least = clamp(4.6 * noise, LEAST_INK, 42)
  let [inked, most] = [0, 255]
  for (let far = Math.ceil(least); far < 256; far += 1) inked += counts[far]
  let over = 0
  while (most > least && (over += counts[most]) < 0.06 * inked) most -= 1
  return { paper, whole, isFlat: isFlat && noise < 1, ink, least, most, across, down, inked }
}

export function inkColour(data, wide, box, { ink, most, across, down }) {
  const sums = [0, 0, 0, 0]
  for (let y = 0; y < down; y += 1) for (let x = 0; x < across; x += 1) {
    if (ink[y * across + x] < FULL_INK * most) continue
    const at = 4 * ((box.y0 + y) * wide + box.x0 + x)
    for (let channel = 0; channel < 3; channel += 1) sums[channel] += data[at + channel]
    sums[3] += 1
  }
  return sums
}

function spread(ink, across, down, least, by) {
  const isInk = new Uint8Array(across * down)
  for (let y = 0; y < down; y += 1) {
    let until = -1
    for (let x = 0; x < across; x += 1) {
      if (ink[y * across + x] > least) {
        for (let k = Math.max(until + 1, x - by); k <= Math.min(across - 1, x + by); k += 1) isInk[y * across + k] = 1
        until = Math.min(across - 1, x + by)
      }
    }
  }
  const whole = new Uint8Array(across * down)
  for (let x = 0; x < across; x += 1) {
    let until = -1
    for (let y = 0; y < down; y += 1) {
      if (isInk[y * across + x]) {
        for (let k = Math.max(until + 1, y - by); k <= Math.min(down - 1, y + by); k += 1) whole[k * across + x] = 1
        until = Math.min(down - 1, y + by)
      }
    }
  }
  return whole
}

function groundOf(data, wide, box, isInk, across, down, h) {
  const cell = Math.max(6, Math.round(GROUND * h))
  const [cols, rows] = [Math.max(1, Math.ceil(across / cell)), Math.max(1, Math.ceil(down / cell))]
  const sums = new Float32Array(4 * cols * rows)
  for (let y = 0; y < down; y += 1) for (let x = 0; x < across; x += 1) {
    if (isInk[y * across + x]) continue
    const to = 4 * (Math.floor(y / cell) * cols + Math.floor(x / cell))
    const from = 4 * ((box.y0 + y) * wide + box.x0 + x)
    sums[to] += data[from]
    sums[to + 1] += data[from + 1]
    sums[to + 2] += data[from + 2]
    sums[to + 3] += 1
  }
  const least = 0.12 * cell * cell
  const isKnown = Array.from({ length: cols * rows }, (_, k) => sums[4 * k + 3] >= least)
  for (let k = 0; k < cols * rows; k += 1) if (isKnown[k]) for (let c = 0; c < 3; c += 1) sums[4 * k + c] /= sums[4 * k + 3]
  if (!isKnown.includes(true)) return null
  while (isKnown.includes(false)) {
    const found = []
    for (let k = 0; k < cols * rows; k += 1) {
      if (isKnown[k]) continue
      const [x, y] = [k % cols, Math.floor(k / cols)]
      const near = [[x - 1, y], [x + 1, y], [x, y - 1], [x, y + 1]].filter(([u, v]) => u >= 0 && v >= 0 && u < cols && v < rows && isKnown[v * cols + u]).map(([u, v]) => v * cols + u)
      if (near.length) found.push([k, [0, 1, 2].map((c) => near.reduce((sum, one) => sum + sums[4 * one + c], 0) / near.length)])
    }
    for (const [k, colour] of found) {
      isKnown[k] = true
      colour.forEach((value, c) => { sums[4 * k + c] = value })
    }
  }
  return (x, y, c) => {
    const [u, v] = [clamp(x / cell - 0.5, 0, cols - 1), clamp(y / cell - 0.5, 0, rows - 1)]
    const [i, j] = [Math.floor(u), Math.floor(v)]
    const [i1, j1] = [Math.min(cols - 1, i + 1), Math.min(rows - 1, j + 1)]
    const [a, b] = [u - i, v - j]
    return (sums[4 * (j * cols + i) + c] * (1 - a) + sums[4 * (j * cols + i1) + c] * a) * (1 - b) + (sums[4 * (j1 * cols + i) + c] * (1 - a) + sums[4 * (j1 * cols + i1) + c] * a) * b
  }
}

function lift(data, wide, box, h, look) {
  const { paper, whole, isFlat, ink, least, across, down } = look
  if (isFlat) {
    for (let y = box.y0; y < box.y1; y += 1) for (let x = box.x0, at = 4 * (y * wide + x); x < box.x1; x += 1, at += 4) {
      data[at] = whole[0]
      data[at + 1] = whole[1]
      data[at + 2] = whole[2]
    }
    return
  }
  const isInk = spread(ink, across, down, least, Math.max(1, Math.round(FRINGE * h)))
  const ground = groundOf(data, wide, box, isInk, across, down, h)
  const high = Math.min(down, Math.max(3, Math.round(GAP * h)))
  const rows = Array.from({ length: down }, (_, y) => { let sum = 0; for (let x = 0; x < across; x += 1) sum += isInk[y * across + x]; return sum })
  let best = { from: 0, sum: Infinity }
  let sum = rows.slice(0, high).reduce((total, row) => total + row, 0)
  for (let from = 0; from + high <= down; from += 1) {
    if (sum < best.sum) best = { from, sum }
    sum += (rows[from + high] ?? 0) - rows[from]
  }
  for (let y = 0; y < down; y += 1) {
    const turn = Math.abs(y - best.from) % (2 * high)
    const row = best.from + (turn < high ? turn : 2 * high - 1 - turn)
    for (let x = 0; x < across; x += 1) {
      if (!isInk[y * across + x]) continue
      const at = 4 * ((box.y0 + y) * wide + box.x0 + x)
      const from = isInk[row * across + x] ? -1 : 4 * ((box.y0 + row) * wide + box.x0 + x)
      for (let channel = 0; channel < 3; channel += 1) {
        const under = ground ? ground(x, y, channel) : paper[3 * x + channel]
        data[at + channel] = from < 0 ? under : under + data[from + channel] - (ground ? ground(x, row, channel) : paper[3 * x + channel])
      }
    }
  }
}

export function withoutNeighbours({ ink, across, down }, low, over, under) {
  const own = ink.slice()
  const seen = new Uint8Array(across * down)
  const clear = (edge, limit, step) => {
    for (let start = 0; start < across; start += 1) {
      const first = edge * across + start
      if (seen[first] || own[first] <= low) continue
      const found = [first]
      let isOwn = false
      seen[first] = 1
      for (let k = 0; k < found.length; k += 1) {
        const [x, y] = [found[k] % across, Math.floor(found[k] / across)]
        if ((limit - y) * step <= 0) { isOwn = true; continue }
        for (let v = Math.max(0, y - 1); v <= Math.min(down - 1, y + 1); v += 1) for (let u = Math.max(0, x - 1); u <= Math.min(across - 1, x + 1); u += 1) {
          const at = v * across + u
          if (!seen[at] && own[at] > low) { seen[at] = 1; found.push(at) }
        }
      }
      if (!isOwn) for (const at of found) own[at] = 0
    }
  }
  if (over > 0) clear(0, over, 1)
  if (under < down - 1) clear(down - 1, under, -1)
  return own
}

function spriteOf(data, wide, box, { paper, ink: all, least, most, across, down }, strength, { base, h }) {
  const image = new ImageData(across, down)
  const low = Math.max(0.55 * least, WEAK * most)
  const ink = withoutNeighbours({ ink: all, across, down }, low, Math.round(base - OWN.up * h), Math.round(base + OWN.down * h))
  for (let y = 0; y < down; y += 1) for (let x = 0; x < across; x += 1) {
    const far = ink[y * across + x]
    if (far <= low) continue
    const cover = Math.min(1, (far - low) / Math.max(1, most - low))
    const from = 4 * ((box.y0 + y) * wide + box.x0 + x)
    const at = 4 * (y * across + x)
    for (let channel = 0; channel < 3; channel += 1) {
      const under = paper[3 * x + channel]
      image.data[at + channel] = clamp(under + (data[from + channel] - under) / Math.max(0.35, cover), 0, 255)
    }
    image.data[at + 3] = Math.round(255 * cover * strength)
  }
  const sheet = Object.assign(document.createElement('canvas'), { width: across, height: down })
  sheet.getContext('2d').putImageData(image, 0, 0)
  return sheet
}

function softened(cover, wide, high, times) {
  const line = new Uint8Array(Math.max(wide, high))
  for (let n = 0; n < times; n += 1) {
    for (let y = 0; y < high; y += 1) {
      const from = y * wide
      for (let x = 0; x < wide; x += 1) line[x] = cover[from + x]
      for (let x = 1; x < wide - 1; x += 1) if (line[x - 1] | line[x] | line[x + 1]) cover[from + x] = (line[x - 1] + 2 * line[x] + line[x + 1] + 2) >> 2
    }
    for (let x = 0; x < wide; x += 1) {
      for (let y = 0; y < high; y += 1) line[y] = cover[y * wide + x]
      for (let y = 1; y < high - 1; y += 1) if (line[y - 1] | line[y] | line[y + 1]) cover[y * wide + x] = (line[y - 1] + 2 * line[y] + line[y + 1] + 2) >> 2
    }
  }
}

function dotsOf(picture, tilt) {
  const { width, height, piece = WHOLE } = picture
  const pen = picture.data ? null : picture.getContext('2d')
  const image = pen ? pen.getImageData(0, 0, width, height) : picture
  const back = () => { if (pen) pen.putImageData(image, 0, 0); return picture }
  if (!tilt) return { data: image.data, width, height, lead: 0, done: back }
  const whole = width / (piece.x1 - piece.x0)
  const how = { whole, from: piece.x0 * whole, lead: leadOf(tilt, whole) }
  const made = straightened({ data: image.data, width, height }, tilt, how)
  return { ...made, lead: how.lead, done: () => { turnedBack(made.data, { data: image.data, width, height }, tilt, how); return back() } }
}

let layer = null

function layerFor(wide, high) {
  layer ??= document.createElement('canvas').getContext('2d', { willReadFrequently: true })
  const { canvas } = layer
  if (canvas.width < wide || canvas.height < high) Object.assign(canvas, { width: Math.max(wide, canvas.width), height: Math.max(high, canvas.height) })
  return layer
}

export function letGo() {
  if (layer) layer.canvas.width = layer.canvas.height = 1
  layer = null
}

export const isDark = ([r, g, b]) => 0.3 * r + 0.59 * g + 0.11 * b < 110

function printDown(pen, line, { x, toRow, scale, px, wide, low, high }) {
  for (const box of line.boxes) {
    const y = toRow(box.y)
    if (y > high || y + box.w * scale < low) continue
    pen.save()
    if (box.isWide) {
      pen.textAlign = 'center'
      pen.translate(x, y + 0.88 * px)
      if (box.text.length > 1) pen.scale(Math.min(1, (0.98 * px) / pen.measureText(box.text).width), 1)
    } else {
      pen.translate(x - 0.34 * px, y)
      pen.rotate(Math.PI / 2)
    }
    pen.fillText(box.text, 0, 0)
    if (wide > 0.05) pen.strokeText(box.text, 0, 0)
    pen.restore()
  }
}

export async function overprint(picture, sheet, { faceOf, ink = 'print', faint = 1, stroke = 0, softness = 0, weight = 0, isScan = false, isStale = null } = {}) {
  const pause = pacer(isStale)
  const { data, width, height, lead, done } = dotsOf(picture, sheet.tilt ?? 0)
  const piece = picture.piece ?? WHOLE
  const scale = picture.height / (piece.y1 - piece.y0) / sheet.H
  const across = width / (piece.x1 - piece.x0) / sheet.W
  const [left, top] = [piece.x0 * sheet.W * across, piece.y0 * sheet.H * scale - lead]
  const toX = (x) => x * across - left
  const toY = (y) => y * scale - top
  const boxOf = ({ x0, x1, y0, y1, h, dx = 0 }) => {
    const high = h * sheet.H * scale
    return {
      x0: clamp(Math.floor(toX((x0 + dx) * sheet.W) - AROUND.x * high), 0, width), x1: clamp(Math.ceil(toX((x1 + dx) * sheet.W) + AROUND.x * high), 0, width),
      y0: clamp(Math.floor(toY(y0 * sheet.H) - AROUND.up * high), 0, height), y1: clamp(Math.ceil(toY(y1 * sheet.H) + AROUND.down * high), 0, height),
    }
  }
  const isThere = ({ x0, x1, y0, y1 }) => x1 - x0 > 2 && y1 - y0 > 2
  const bases = sheet.blocks.flatMap((block) => block.lines).concat(sheet.others ?? [])
  const near = (line) => {
    const { before, after, left, right } = neighbours(line, bases)
    return { before: toY(before * sheet.H), after: toY(after * sheet.H), left: toX(left * sheet.W), right: toX(right * sheet.W) }
  }
  const ledBy = new Set(sheet.lines.filter(({ leader }) => leader).map(({ block }) => block))
  const inks = new Map()
  const sprites = new Map()
  const taken = []
  for (const block of sheet.blocks) {
    const sums = [0, 0, 0, 0]
    let under = null
    let inked = 0
    let isWhole = true
    for (const line of block.lines) {
      for (const part of [line, ...(line.initial ? [{ ...line.initial, h: line.h }] : []), ...(line.leader && ledBy.has(block) ? [{ ...line.leader, until: line.until, y0: line.y0, y1: line.y1, h: line.h, dx: line.dx }] : [])]) {
        const h = part.h * sheet.H * scale
        const box = isScan && part === line && !line.down ? snug(data, width, height, { base: toY(line.base * sheet.H) }, boxOf(acrossColumn(line, block, bases)), h, near(line), block.isEdge || block.kind === 'head' ? RUN_APART : RUN_ON) : boxOf(part)
        if (part.until) box.x1 = Math.min(box.x1, Math.round(toX((part.until + (line.dx ?? 0)) * sheet.W)))
        if (!isThere(box)) { isWhole = false; continue }
        const look = lookAt(data, width, box, h)
        under ??= look.whole
        if (look.inked > LEAST_COVER * look.ink.length) inked += 1
        if (look.inked) inkColour(data, width, box, look).forEach((value, k) => { sums[k] += value })
        if (part === line && sheet.images.length) sprites.set(line, { box, sheet: spriteOf(data, width, box, look, faint, { base: toY(line.base * sheet.H) - box.y0, h }) })
        taken.push({ box, h, look })
        await pause()
      }
    }
    if (!inked && isWhole) continue
    const onDark = under && isDark(under)
    const own = sums[3] ? sums.slice(0, 3).map((sum) => Math.round(sum / sums[3])) : onDark ? [235, 233, 228] : DARK
    inks.set(block, ink === 'print' ? own : (onDark ? COLOURS_ON_DARK : COLOURS)[ink])
  }
  for (const { box, h, look } of taken) {
    lift(data, width, box, h, look)
    await pause()
  }
  const reach = Math.max(0, ...sheet.lines.map(({ size }) => size)) * 1.3 * scale
  const rows = sheet.lines.filter(({ block }) => inks.has(block)).map((line) => (line.isDown
    ? { line, y0: toY(line.boxes[0].y) - line.size * scale, y1: toY(line.boxes.at(-1).y + line.boxes.at(-1).w) + line.size * scale }
    : { line, y0: toY(line.y) - 1.1 * line.size * scale, y1: toY(line.y) + 0.45 * line.size * scale }))
  const words = sheet.images.map((image) => ({ image, sprite: sprites.get(image.word.from), y0: toY(image.y) - reach, y1: toY(image.y) + 0.6 * reach })).filter(({ sprite }) => sprite)
  for (let from = 0; from < height; from += BAND) {
    const high = Math.min(BAND, height - from)
    const isIn = ({ y0, y1 }) => y1 > from && y0 < from + high
    const [own, copied] = [rows.filter(isIn), words.filter(isIn)]
    if (!own.length && !copied.length) continue
    const pen = layerFor(width, BAND)
    pen.setTransform(1, 0, 0, 1, 0, 0)
    pen.clearRect(0, 0, width, high)
    pen.textBaseline = 'alphabetic'
    pen.lineJoin = 'round'
    pen.imageSmoothingEnabled = true
    pen.imageSmoothingQuality = 'high'
    for (const { image: { word, x, y, k }, sprite: { box, sheet: picture } } of copied) {
      const [wx, wy] = [toX(word.x0 * sheet.W), toY(word.base * sheet.H)]
      const pad = 0.05 * word.h * sheet.H * scale
      const [sx0, sx1] = [Math.max(0, wx - box.x0 - pad), Math.min(picture.width, toX(word.x1 * sheet.W) - box.x0 + pad)]
      if (sx1 - sx0 < 1) continue
      pen.drawImage(picture, sx0, 0, sx1 - sx0, picture.height, toX(x) - (wx - box.x0 - sx0) * k, toY(y) - from - (wy - box.y0) * k, (sx1 - sx0) * k, picture.height * k)
    }
    for (const { line } of own) {
      const face = faceOf(line.block)
      const px = line.size * scale
      pen.font = face.css(px)
      const colour = `rgb(${inks.get(line.block).join(' ')})`
      pen.fillStyle = pen.strokeStyle = colour
      const hair = face.isFine ? HAIR.most * clamp(1 - line.size / HAIR.from, 0, 1) : 0
      const wide = 2 * (stroke + Math.max(weight, hair) * line.size) * scale
      pen.lineWidth = wide
      if (line.isDown) {
        printDown(pen, line, { x: toX(line.x), toRow: (y) => toY(y) - from, scale, px, wide, low: -px, high: high + px })
        continue
      }
      const y = toY(line.y) - from
      if (line.leader) for (let x = line.leader.last - line.leader.step; x > line.leader.from; x -= line.leader.step) if (x + 0.25 * line.size < line.leader.until) pen.fillText('.', toX(x), y)
      for (const box of line.boxes) {
        const x = toX(box.x)
        if (x > width || x + box.w * scale < -px) continue
        write(pen, box.text, x, y, { face, px, isOutlined: wide > 0.05 })
      }
    }
    const { data: over } = pen.getImageData(0, 0, width, high)
    let cover = null
    if (softness && own.length) {
      cover = new Uint8Array(width * high)
      for (let k = 0; k < cover.length; k += 1) cover[k] = over[4 * k + 3]
      const colours = new Uint8ClampedArray(over)
      softened(cover, width, high, softness)
      for (let k = 0, at = 0; k < cover.length; k += 1, at += 4) {
        if (!cover[k]) continue
        if (over[at + 3]) continue
        const near = [at - 4, at + 4, at - 4 * width, at + 4 * width, at - 8, at + 8, at - 4 * width - 4, at + 4 * width + 4, at - 4 * width + 4, at + 4 * width - 4].find((one) => colours[one + 3])
        if (near === undefined) { cover[k] = 0; continue }
        over[at] = colours[near]
        over[at + 1] = colours[near + 1]
        over[at + 2] = colours[near + 2]
      }
    }
    for (let k = 0, at = 0, to = 4 * from * width; at < over.length; k += 1, at += 4, to += 4) {
      const alpha = cover ? cover[k] : over[at + 3]
      if (!alpha) continue
      data[to] += ((over[at] - data[to]) * alpha) / 255
      data[to + 1] += ((over[at + 1] - data[to + 1]) * alpha) / 255
      data[to + 2] += ((over[at + 2] - data[to + 2]) * alpha) / 255
    }
    await pause()
  }
  return done()
}

function acrossColumn(line, { kind, align, lines, column }, bases) {
  if (!['body', 'note'].includes(kind) || align !== 'left' || lines.length < 2) return line
  const { left, right } = neighbours(line, bases)
  const dx = line.dx ?? 0
  return { ...line, x0: Math.min(line.x0, Math.max(column.left, left - dx)), x1: Math.max(line.x1, Math.min(column.right, right - dx)) }
}

function neighbours(raw, bases) {
  const line = raw.dx ? { ...raw, x0: raw.x0 + raw.dx, x1: raw.x1 + raw.dx } : raw
  const level = bases.filter((one) => one !== raw && one.x0 < line.x1 && one.x1 > line.x0)
  const [over, under] = [level.filter(({ base }) => base < line.base - 0.3 * line.h), level.filter(({ base }) => base > line.base + 0.3 * line.h)]
  const beside = bases.filter((one) => one !== raw && Math.abs(one.base - line.base) <= 0.3 * line.h && !(one.x0 < line.x1 && one.x1 > line.x0))
  return {
    before: Math.max(-1, ...over.map(({ base }) => base)), after: Math.min(2, ...under.map(({ base }) => base)),
    left: Math.max(-1, ...beside.filter(({ x1 }) => x1 <= line.x0).map(({ x1 }) => (x1 + line.x0) / 2)), right: Math.min(2, ...beside.filter(({ x0 }) => x0 >= line.x1).map(({ x0 }) => (x0 + line.x1) / 2)),
  }
}

export function lineInk(data, wide, high, piece, line, bases = []) {
  const scale = high / (piece.y1 - piece.y0)
  const across = wide / (piece.x1 - piece.x0)
  const h = line.h * scale
  const box = {
    x0: clamp(Math.floor((line.x0 + (line.dx ?? 0) - piece.x0) * across - AROUND.x * h), 0, wide), x1: clamp(Math.ceil((line.x1 + (line.dx ?? 0) - piece.x0) * across + AROUND.x * h), 0, wide),
    y0: clamp(Math.floor((line.y0 - piece.y0) * scale), 0, high), y1: clamp(Math.ceil((line.y1 - piece.y0) * scale), 0, high),
  }
  if (box.x1 - box.x0 < 8 || box.y1 - box.y0 < 6) return null
  const { before, after, left, right } = neighbours(line, bases)
  const own = line.down ? box : snug(data, wide, high, { base: (line.base - piece.y0) * scale }, box, h, { before: (before - piece.y0) * scale, after: (after - piece.y0) * scale, left: (left - piece.x0) * across, right: (right - piece.x0) * across })
  if (own.x1 - own.x0 < 8 || own.y1 - own.y0 < 6) return null
  const { ink, least, most, across: width, down } = lookAt(data, wide, own, h)
  const cover = ink.map((far) => (far <= 0.6 * least ? 0 : Math.min(255, (255 * (far - 0.6 * least)) / Math.max(1, most - 0.6 * least))))
  return { wide: width, high: down, ink: cover, px: h, x0: own.x0 }
}

import { boundsOf } from './fit.js'
import { lineInk } from './overprint.js'

const WHOLE = { x0: 0, y0: 0, x1: 1, y1: 1 }
const NARROW = 14
const SLACK = 0.2
const INKED = 70
const HAN = /[\u3000-\u30ff\u3400-\u9fff\uf900-\ufaff\uff00-\uff60]/
const COUNTED = /[^\p{L}\p{N}]/gu

const bare = (text) => text.normalize('NFKC').replace(COUNTED, '').toLowerCase()

export const isTranslated = (block, said) => bare(said.join('')) !== bare(block.whole)

export function sentenceAt(sheet, u, v) {
  const [x, y] = [u * sheet.W, v * sheet.H - (sheet.tilt ?? 0) * (u - 0.5) * sheet.W]
  let best = null
  for (const line of sheet.lines) for (const box of line.boxes) {
    const { x0, x1, y0, y1 } = boundsOf(line, box)
    const far = Math.max(x0 - x, x - x1, 0) + 2 * Math.max(y0 - y, y - y1, 0)
    if (far < line.size && (!best || far < best.far)) best = { far, line, k: box.k }
  }
  if (!best) return null
  const { k, line: { block } } = best
  const [from, to] = block.said.shares.find((share) => share.k === k).span
  return { block, k, text: block.whole.slice(from, to).trim() }
}

const lean = ({ tilt = 0, W, H }, x) => (tilt * (x - 0.5) * W) / H

const leaning = (placed, box) => { const by = lean(placed, (box.x0 + box.x1) / 2); return by ? { ...box, y0: box.y0 + by, y1: box.y1 + by, base: box.base + by } : box }

function sharesUnder({ read, placed }, { x0, x1, y0, y1 }) {
  const middle = (y0 + y1) / 2 - lean(placed, (x0 + x1) / 2)
  const found = []
  for (const block of placed.blocks) {
    for (const line of block.lines) {
      if (middle < line.y0 - 0.1 * line.h || middle > line.y1 + 0.1 * line.h || x1 < line.x0 + (line.dx ?? 0) || x0 > line.x1 + (line.dx ?? 0)) continue
      block.at.forEach((spot, i) => {
        if (spot < line.a || spot >= line.b) return
        const centre = (read.words.xs[spot] + read.words.xe[spot]) / 2
        if (centre > x0 && centre < x1) for (const share of block.said.shares) if (i >= share.a && i < share.b && !found.some((one) => one.share === share)) found.push({ block, share })
      })
    }
  }
  return found
}

export function movedTo(leaf, box) {
  const { placed: { lines, images, W, H } } = leaf
  if (images.length) {
    const rows = new Map()
    for (const { word, x, y, k } of images) {
      const centre = (word.x0 + word.x1) / 2
      const middle = (box.y0 + box.y1) / 2 - lean(leaf.placed, (box.x0 + box.x1) / 2)
      if (centre < box.x0 || centre > box.x1 || middle < word.y0 || middle > word.y1) continue
      const own = { x0: x / W, x1: (x + word.px * k) / W, y0: (y - word.up * k) / H, y1: (y + word.down * k) / H, base: y / H, h: word.h * k, block: word.from }
      const row = rows.get(y)
      if (row) Object.assign(row, { x0: Math.min(row.x0, own.x0), x1: Math.max(row.x1, own.x1) })
      else rows.set(y, own)
    }
    return [...rows.values()].map((one) => leaning(leaf.placed, one))
  }
  return sharesUnder(leaf, box).flatMap(({ block, share }) => lines.filter((line) => line.block === block && line.boxes.some(({ k }) => k === share.k)).map((line) => {
    const own = line.boxes.filter(({ k }) => k === share.k).map((one) => boundsOf(line, one))
    return leaning(leaf.placed, {
      x0: Math.min(...own.map(({ x0 }) => x0)) / W, x1: Math.max(...own.map(({ x1 }) => x1)) / W,
      y0: Math.min(...own.map(({ y0 }) => y0)) / H, y1: Math.max(...own.map(({ y1 }) => y1)) / H, base: line.y / H, h: line.size / H, isDown: line.isDown,
    })
  }))
}

export function closest(leaf, stroke, alongLine) {
  const xs = stroke.pts.filter((_, k) => k % 2 === 0)
  const ys = stroke.pts.filter((_, k) => k % 2 === 1)
  const middle = (Math.min(...ys) + Math.max(...ys)) / 2
  const boxes = movedTo(leaf, { x0: Math.min(...xs), x1: Math.max(...xs), y0: middle, y1: middle })
  if (!boxes.length) return [stroke]
  const { W, H } = leaf.placed
  return boxes.map(({ x0, x1, y0, y1, base, h, isDown }) => {
    if (isDown) {
      const made = alongLine({ place: W / H, str: '' }, { line: { a: Math.round(1000 * x0), h, pitch: 1.6 * h, down: true }, a: 0, b: 0, x0, x1, y0, y1 }, stroke.tool)
      return { ...stroke, pts: made.pts, wf: made.wf, tip: made.tip }
    }
    const line = { a: Math.round(1000 * base), base, h, pitch: 1.6 * h }
    const made = alongLine({ place: W / H, str: '' }, { line, a: 0, b: 0, x0, x1 }, stroke.tool)
    return { ...stroke, pts: made.pts, wf: made.wf, w: stroke.w * Math.min(1.4, Math.max(0.6, h / (leaf.placed.blocks[0]?.h || h))) }
  })
}

function filledColumns({ wide, high, ink }) {
  const filled = new Uint8Array(wide)
  for (let y = 0; y < high; y += 1) for (let x = 0; x < wide; x += 1) if (ink[y * wide + x] > INKED) filled[x] = 1
  return filled
}

const wideOf = (letter) => (/[iljtfrI.,:;'’‘!|()[\]\-]/.test(letter) ? 0.58 : /[mwMW—…]/.test(letter) ? 1.55 : /\p{Lu}/u.test(letter) ? 1.32 : 1)

function holesOf(filled, first, end) {
  const holes = []
  for (let x = first; x < end; x += 1) if (!filled[x]) { if (holes.at(-1)?.[1] === x) holes.at(-1)[1] = x + 1; else holes.push([x, x + 1]) }
  return holes
}

function commonGap(holes, count, px) {
  const widths = holes.map(([a, b]) => b - a).sort((one, other) => other - one).slice(0, count)
  return Math.max(0.08 * px, widths[Math.floor(widths.length / 2)] ?? 0.25 * px)
}

export function wordsIn(ink, guesses, px = ink.px, texts = guesses.map(([from, to]) => 'n'.repeat(Math.max(1, Math.round((2 * (to - from)) / px))))) {
  const filled = filledColumns(ink)
  const [first, end] = [filled.indexOf(1), filled.lastIndexOf(1) + 1]
  if (first < 0 || guesses.length < 2) return first < 0 ? guesses : [[first, end]]
  const holes = holesOf(filled, first, end)
  const count = guesses.length
  if (holes.length < count - 1) return guesses
  const gap = commonGap(holes, count - 1, px)
  const weights = texts.map((text) => [...text].reduce((sum, letter) => sum + wideOf(letter), 0))
  const unit = (end - first - gap * (count - 1)) / weights.reduce((sum, weight) => sum + weight, 0)
  const spots = [[first, first], ...holes, [end, end]]
  const loss = spots.map(([a, b]) => { const short = Math.max(0, 1 - (b - a) / gap); return NARROW * short * short })
  loss[0] = loss[spots.length - 1] = 0
  let row = [{ at: 0, cost: 0, from: null }]
  weights.forEach((weight, k) => {
    const goal = weight * unit
    const slack = SLACK * Math.sqrt(goal * px) + 0.04 * px
    const next = new Map()
    for (const one of row) {
      for (let at = one.at + 1; at < spots.length; at += 1) {
        const wide = spots[at][0] - spots[one.at][1]
        if (wide > goal + 5 * slack) break
        if (k === count - 1 ? at !== spots.length - 1 : at === spots.length - 1) continue
        const cost = one.cost + ((wide - goal) / slack) ** 2 + loss[at]
        if (!(next.get(at)?.cost <= cost)) next.set(at, { at, cost, from: one })
      }
    }
    row = [...next.values()]
  })
  if (!row.length) return guesses
  const cuts = []
  for (let one = row[0]; one; one = one.from) cuts.unshift(one.at)
  return cuts.slice(1).map((at, k) => [spots[cuts[k]][1], spots[at][0]])
}

export function ownWords({ words, blocks }, picture) {
  const { width, height } = picture
  const data = picture.data ?? picture.getContext('2d').getImageData(0, 0, width, height).data
  const [xs, xe] = [Float32Array.from(words.xs), Float32Array.from(words.xe)]
  const bases = words.lines
  for (const { line, scale } of blocks.flatMap((block) => block.lines.map((line) => ({ line, scale: block.scale ?? 1 })))) {
    const text = words.str.slice(line.a, line.b)
    if (HAN.test(text) || line.left) continue
    const spans = [...text.matchAll(/\S+/g)].map((found) => [line.a + found.index, line.a + found.index + found[0].length])
    const ink = lineInk(data, width, height, WHOLE, line, bases)
    if (!ink || !spans.length) continue
    const parts = wordsIn(ink, spans.map(([a, b]) => [words.xs[a] * width - ink.x0, words.xe[b - 1] * width - ink.x0]), scale * ink.px, spans.map(([a, b]) => words.str.slice(a, b)))
    spans.forEach(([a, b], k) => {
      const [from, to] = [(parts[k][0] + ink.x0) / width, (parts[k][1] + ink.x0) / width]
      for (let i = a; i < b; i += 1) {
        xs[i] = Math.min(to, Math.max(from, xs[i]))
        xe[i] = Math.min(to, Math.max(from, xe[i]))
      }
      xs[a] = from
      xe[b - 1] = to
    })
  }
  return { ...words, xs, xe }
}

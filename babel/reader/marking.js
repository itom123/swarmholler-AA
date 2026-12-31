import { boxes } from '../js/text.js'
import { boundsOf } from './fit.js'
import { dropOf } from './nameline.js'

const EASTERN = /[\u2e80-\u9fff\uac00-\ud7af\uf900-\ufaff]/
const LETTERED = /[\p{Script=Latin}\p{Script=Cyrillic}\p{Script=Greek}\p{Script=Arabic}\p{Script=Hebrew}]/u
const UNSEEN = /\u200f/g
const BELOW = 0.12
const TOUCH = { up: 0.82, down: 0.34 }

const takes = (block) => !!block && !block.isEdge && !block.isEntry && block.kind !== 'head'

export function printedText({ blocks }) {
  let text = ''
  const spots = []
  for (const block of blocks.filter(takes)) {
    for (let i = 0; i < block.text.length; i += 1) spots.push(block.at[i])
    text += block.text
    text += '\n\n'
    spots.push(null, null)
  }
  return { text, spots }
}

export function printedMarks({ words }, { spots }, found, { W, H }) {
  return found.flatMap(({ id, kind, a, b }) => {
    const own = spots.slice(a, b).filter((spot) => spot !== null)
    if (!own.length) return []
    const runs = []
    for (const spot of own) {
      const last = runs.at(-1)
      if (last && spot >= last[1] && spot - last[1] < 4) last[1] = spot + 1
      else runs.push([spot, spot + 1])
    }
    const parts = runs.flatMap(([from, to]) => boxes(words, from, to)).filter(({ line }) => !line.turned)
    const isWide = EASTERN.test(words.str.slice(runs[0][0], runs.at(-1)[1]))
    return parts.map(({ line, x0, x1, y0, y1 }) => (line.down
      ? { id, kind, line, isDown: true, isWide: true, x: ((line.x0 + line.x1) / 2) * W, y0: y0 * H, y1: y1 * H, size: line.h * H }
      : { id, kind, line, isWide, x0: x0 * W, x1: x1 * W, y: line.base * H, size: line.h * H }))
  })
}

export function placedText({ lines }) {
  let text = ''
  const spots = []
  const put = (letters, spot) => { for (let i = 0; i < letters.length; i += 1) { text += letters[i]; spots.push(spot ? { ...spot, i } : null) } }
  let last = null
  for (const line of lines) {
    if (!takes(line.block)) continue
    if (last) put(last.block === line.block ? '\n' : '\n\n', null)
    line.boxes.forEach((box, k) => {
      const before = line.boxes[k - 1]
      if (before && LETTERED.test(before.text) && LETTERED.test(box.text) || before && !before.isWide && !box.isWide) put(' ', null)
      put(box.text, { line, box })
    })
    last = line
  }
  return { text, spots }
}

export function placedMarks({ faceRuler }, { spots }, found) {
  return found.flatMap(({ id, kind, a, b }) => {
    const parts = []
    for (const spot of spots.slice(a, b)) {
      if (!spot || UNSEEN.test(spot.box.text[spot.i])) { UNSEEN.lastIndex = 0; continue }
      const last = parts.at(-1)
      if (last?.box === spot.box) last.to = spot.i + 1
      else parts.push({ line: spot.line, box: spot.box, from: spot.i, to: spot.i + 1 })
    }
    const rows = []
    for (const { line, box, from, to } of parts) {
      const [low, high] = part(box, from, to, line, faceRuler)
      const row = rows.at(-1)
      if (row?.line === line) Object.assign(row, { low: Math.min(row.low, low), high: Math.max(row.high, high), isWide: row.isWide && (box.isWide || EASTERN.test(box.text)) })
      else rows.push({ line, low, high, isWide: box.isWide || EASTERN.test(box.text) })
    }
    return rows.map(({ line, low, high, isWide }) => (line.isDown
      ? { id, kind, isDown: true, isWide: true, x: line.x, y0: low, y1: high, size: line.size }
      : { id, kind, isWide, x0: low, x1: high, y: line.y, size: line.size }))
  })
}

function part(box, from, to, line, faceRuler) {
  const start = line.isDown ? box.y : box.x
  if (!from && to === box.text.length) return [start, start + box.w]
  const measure = faceRuler(line.block)
  const text = box.text.replace(UNSEEN, '')
  const all = measure(text) || 1
  const [a, b] = [measure(text.slice(0, from)) / all, measure(text.slice(0, to)) / all]
  return /[\u0590-\u08ff]/.test(text) ? [start + (1 - b) * box.w, start + (1 - a) * box.w] : [start + a * box.w, start + b * box.w]
}

export function touchBoxes(marks, { W, H, tilt = 0 }) {
  return marks.map((mark) => {
    if (mark.isDown) {
      const { x0, x1 } = boundsOf({ isDown: true, x: mark.x, size: mark.size }, { y: 0, w: 0 })
      return { x0: (x0 - dropOf(mark) * mark.size * 0.4) / W, x1: x1 / W, y0: mark.y0 / H, y1: mark.y1 / H }
    }
    const lean = tilt * ((mark.x0 + mark.x1) / 2 - 0.5 * W)
    return { x0: mark.x0 / W, x1: mark.x1 / W, y0: (mark.y + lean - TOUCH.up * mark.size) / H, y1: (mark.y + lean + Math.max(BELOW, TOUCH.down) * mark.size) / H }
  })
}

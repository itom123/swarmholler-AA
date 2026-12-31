import { unitsIn } from './flow.js'

const LARGER = 1.7
const DOUBT = 1.35
const LONG = 14
const LEAST_LINES = 3
const USUAL_RATE = 2.2
const KNOWN = 0.6
const LEAST_LETTERS = 3
const SAME_PLACE = 0.0006
const BESIDE = { before: 0.5, after: 1.6, under: 0.34 }
const INK = { up: 0.74, down: 0.22 }
const LETTER = /[\p{L}\p{N}]/u
const ALONE = /^[AIOYEÀÉÓ]$/
const WHOLE_WORD = /^(?:\p{L}{3,}|am|do|go)(?!\p{L})/u
const CAP = /^["'“”‘’«»„¿¡(\[]{0,2}\s?\p{L}["'’]?$/u

export function spotsOf(items, viewport, place) {
  const own = viewport.width / viewport.height
  const [across, down] = own > place ? [1, place / own] : [own / place, 1]
  return items.filter(({ str }) => str.trim()).map(({ str, transform }) => {
    const [x, y] = viewport.convertToViewportPoint(transform[4], transform[5])
    return { str, x: (1 - across) / 2 + (x / viewport.width) * across, base: (1 - down) / 2 + (y / viewport.height) * down, h: (Math.hypot(transform[2], transform[3]) * viewport.scale * down) / viewport.height }
  })
}

const middle = (values) => [...values].sort((one, other) => one - other)[values.length >> 1]
const isPlain = (line) => !line.turned && !line.left && !line.down
const textOf = ({ str }, { a, b }) => str.slice(a, b).trim()
const isCap = (words, line) => line.b - line.a < 6 && CAP.test(textOf(words, line))

function rateOf(words, line) {
  let a = line.a
  while (a < line.b && /\s/.test(words.str[a])) a += 1
  const rest = words.str.slice(a + 1, line.b).trim()
  if ((rest.match(/[\p{L}\p{N}]/gu)?.length ?? 0) < LEAST_LETTERS) return null
  const wide = ((line.x1 - words.xs[a + 1]) * (words.place || 0.66)) / unitsIn(rest)
  return wide > 0 ? { rate: line.h / wide, isLong: rest.length >= LONG } : null
}

export function isUneven(words) {
  if (!words?.lines?.length || words.down) return false
  const lines = words.lines.filter(isPlain)
  const rates = lines.map((line) => rateOf(words, line))
  const long = rates.filter((one) => one?.isLong).map(({ rate }) => rate)
  const usual = long.length >= LEAST_LINES ? Math.min(middle(long), 1.4 * USUAL_RATE) : USUAL_RATE
  return rates.some((one) => one && one.rate > DOUBT * usual)
    || lines.some((line, k) => isCap(words, line) && [lines[k - 1], lines[k + 1]].some((other) => other && line.h > LARGER * other.h))
}

function lettersIn(words, line, spots) {
  const found = []
  for (const spot of spots) {
    if (spot.base < line.y0 || spot.base > line.y1 + 0.02) continue
    const first = spot.str[0]
    for (let i = line.a; i < line.b; i += 1) {
      if (Math.abs(words.xs[i] - spot.x) > SAME_PLACE || words.str[i] !== first) continue
      for (let k = i; k < Math.min(line.b, i + spot.str.length); k += 1) found[k - line.a] = spot
      break
    }
  }
  return found
}

function most(spots, valueOf) {
  const sorted = [...spots].sort((one, other) => valueOf(one) - valueOf(other))
  return valueOf(sorted[sorted.length >> 1])
}

function partsOf(words, line, spots) {
  const { a, b } = line
  const found = lettersIn(words, line, spots)
  const letters = []
  for (let i = a; i < b; i += 1) if (LETTER.test(words.str[i])) letters.push(i)
  const known = letters.filter((i) => found[i - a])
  if (known.length < Math.max(LEAST_LETTERS, KNOWN * letters.length)) return [line]
  const h = most(known.map((i) => found[i - a]), (spot) => spot.h)
  if (line.h <= LARGER * h) return [line]
  const isUsual = (i) => found[i - a] && found[i - a].h <= LARGER * h
  const base = most(known.filter(isUsual).map((i) => found[i - a]), (spot) => spot.base)
  const start = letters.find(isUsual)
  let end = start
  while (end > a && (/\s/.test(words.str[end - 1]) || isUsual(end - 1) || !found[end - 1 - a] && !LETTER.test(words.str[end - 1]))) end -= 1
  const cap = { ...line, b: end, x1: Math.max(...words.xe.slice(a, Math.max(end, a + 1))) }
  while (cap.b > a && /\s/.test(words.str[cap.b - 1])) cap.b -= 1
  if (cap.b === a || !isCap(words, cap)) return [{ ...line, h, base }]
  let from = end
  while (/\s/.test(words.str[from])) from += 1
  return [{ ...cap, x1: words.xe[cap.b - 1] }, { ...line, a: from, x0: words.xs[from], h, base, y0: base - INK.up * h, y1: base + INK.down * h }]
}

function isBeside(cap, line, { place }) {
  const em = line.h / (place || 0.66)
  const gap = line.x0 - cap.x1
  return isPlain(line) && line.h * LARGER < cap.h && gap > -BESIDE.before * em && gap < BESIDE.after * em && line.base > cap.y0 && line.base < cap.base + BESIDE.under * line.h
}

function capFirst(words, lines) {
  const order = [...lines]
  for (let k = 0; k < order.length; k += 1) {
    const cap = order[k]
    const next = order[k + 1]
    if (!isPlain(cap) || !isCap(words, cap) || !next || cap.h <= LARGER * next.h) continue
    let first = k
    while (first && order[first - 1].b - order[first - 1].a > 2 && isBeside(cap, order[first - 1], words)) first -= 1
    if (first === k) continue
    order.splice(k, 1)
    order.splice(first, 0, cap)
  }
  return order
}

export function evenSizes(words, spots) {
  const parts = words.lines.flatMap((line) => (isPlain(line) ? partsOf(words, line, spots) : [line]))
  const lines = capFirst(words, parts)
  const begins = (line, next) => !!next && isCap(words, line) && isBeside(line, next, words)
  if (lines.length === words.lines.length && lines.every((line, k) => line === words.lines[k] && !(begins(line, lines[k + 1]) && lines[k + 1].a !== line.b))) return words
  const [str, xs, xe] = [[], [], []]
  const add = (i) => { str.push(words.str[i]); xs.push(words.xs[i]); xe.push(words.xe[i]) }
  const moved = lines.map((line, k) => {
    const a = str.length
    for (let i = line.a; i < line.b; i += 1) add(i)
    const b = str.length
    const next = lines[k + 1]
    const isJoined = begins(line, next)
    const isWord = isJoined && next.a - line.b === 1 && ALONE.test(textOf(words, line)) && WHOLE_WORD.test(textOf(words, next))
    if (isWord) add(line.b)
    else if (!isJoined) { str.push('\n'); xs.push(line.x1); xe.push(line.x1) }
    return { ...line, a, b }
  })
  return { ...words, str: str.join(''), xs, xe, lines: moved }
}

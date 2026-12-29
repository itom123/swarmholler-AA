const SEED = 14
const FEW = 24
const ALIKE = 0.72
const LONGER = 1.5
const BREAK = 1500
const DRIFT = 24
const FULL_MM = 25.4 / 227
const PAPER_MM = 130
const GAP = 0.012
const EDGE = 0.012
const LEAST_ROOM = 0.05
const FARTHEST = 0.1
const HEAD_FOOT = 0.03
const FINE = 100
const STEP = 8

const SIGNS = /[\p{L}\p{N}]/u
const known = new Map()

function bareSign(sign) {
  if (!known.has(sign)) known.set(sign, [...sign.normalize('NFKD').toLowerCase()].filter((part) => SIGNS.test(part)).join(''))
  return known.get(sign)
}

export function bare(text) {
  let str = ''
  const at = []
  for (let k = 0; k < text.length;) {
    const sign = String.fromCodePoint(text.codePointAt(k))
    const part = bareSign(sign)
    for (let j = 0; j < part.length; j += 1) at.push(k)
    str += part
    k += sign.length
  }
  return { str, at }
}

export function readBook(pages) {
  const parts = pages.map((text) => bare(text ?? ''))
  const starts = []
  let length = 0
  for (const { str } of parts) {
    starts.push(length)
    length += str.length
  }
  return { str: parts.map(({ str }) => str).join(''), parts, starts, pages, length }
}

function pageAt({ starts }, place) {
  let [low, high] = [0, starts.length - 1]
  while (low < high) {
    const middle = (low + high + 1) >> 1
    if (starts[middle] <= place) low = middle
    else high = middle - 1
  }
  return low
}

function pieces(book, from, to) {
  const found = []
  for (let k = pageAt(book, from); k < book.starts.length && book.starts[k] < to; k += 1) {
    const { at, str } = book.parts[k]
    const [a, b] = [Math.max(0, from - book.starts[k]), Math.min(str.length, to - book.starts[k])]
    if (a < b) found.push({ page: k + 1, a: at[a], b: at[b - 1] + String.fromCodePoint(book.pages[k].codePointAt(at[b - 1])).length })
  }
  return found
}

function everywhere(str, wanted, most = 400) {
  const found = []
  for (let at = str.indexOf(wanted); at >= 0 && found.length < most; at = str.indexOf(wanted, at + 1)) found.push(at)
  return found
}

function sameBefore(str, at, before) {
  let k = 0
  while (k < before.length && at - 1 - k >= 0 && str[at - 1 - k] === before[before.length - 1 - k]) k += 1
  return k
}

function sameAfter(str, at, after) {
  let k = 0
  while (k < after.length && str[at + k] === after[k]) k += 1
  return k
}

function likeness(one, other) {
  const pairs = new Map()
  for (let k = 0; k + 1 < one.length; k += 1) pairs.set(one.slice(k, k + 2), (pairs.get(one.slice(k, k + 2)) ?? 0) + 1)
  let shared = 0
  for (let k = 0; k + 1 < other.length; k += 1) {
    const left = pairs.get(other.slice(k, k + 2)) ?? 0
    if (left) shared += 1
    pairs.set(other.slice(k, k + 2), left - 1)
  }
  return (2 * shared) / Math.max(1, one.length + other.length - 2)
}

function best(book, places, length, { before, after }, near) {
  const rated = places.map((at) => ({ at, same: sameBefore(book.str, at, before) + sameAfter(book.str, at + length, after) })).sort((a, b) => b.same - a.same)
  const [first, second] = rated
  if (!second || first.same > second.same && (near == null || first.same >= SEED)) return first.at
  const equal = rated.filter(({ same }) => same === first.same || near != null && first.same < SEED)
  if (near == null) return equal.length > 1 && length < FEW ? null : equal[0].at
  return equal.reduce((one, other) => (Math.abs(other.at - near) < Math.abs(one.at - near) ? other : one)).at
}

function seeded(book, wanted, near) {
  const votes = new Map()
  const seeds = []
  const step = Math.max(1, Math.floor((wanted.length - SEED) / 24))
  for (let k = 0; k + SEED <= wanted.length; k += step) {
    for (const at of everywhere(book.str, wanted.slice(k, k + SEED), 12)) {
      seeds.push({ k, at })
      const line = Math.round((at - k) / DRIFT)
      for (const one of [line - 1, line, line + 1]) votes.set(one, (votes.get(one) ?? 0) + 1)
    }
  }
  if (!seeds.length) return []
  const top = Math.max(...votes.values())
  const lines = [...votes].filter(([, count]) => count === top).map(([line]) => line * DRIFT)
  const start = near == null ? lines[0] : lines.reduce((one, other) => (Math.abs(other - near) < Math.abs(one - near) ? other : one))
  const mine = seeds.filter(({ k, at }) => at - k > start - 2 * DRIFT && at - k < start + BREAK).sort((a, b) => a.k - b.k || a.at - b.at)
  const chain = []
  for (const seed of mine) {
    const last = chain.at(-1)
    if (!last || seed.k > last.k && seed.at > last.at && seed.at - last.at < seed.k - last.k + BREAK) chain.push(seed)
  }
  const runs = []
  for (const { k, at } of chain) {
    const run = runs.at(-1)
    if (run && pageAt(book, at) === pageAt(book, run.to) && at - run.to < 3 * step + DRIFT) Object.assign(run, { to: at + SEED, k: k + SEED })
    else runs.push({ from: at, to: at + SEED, start: k, k: k + SEED })
  }
  if (!runs.length) return []
  const [first, last] = [runs[0], runs.at(-1)]
  if (first.start <= step + DRIFT) first.from = Math.max(book.starts[pageAt(book, first.from)], first.from - first.start)
  if (wanted.length - last.k <= step + DRIFT) last.to = Math.min(book.length, last.to + wanted.length - last.k)
  const said = runs.map(({ from, to }) => book.str.slice(from, to)).join('')
  return likeness(said, wanted) >= ALIKE && said.length < LONGER * wanted.length ? runs : []
}

export function locate(book, { t, b = '', a = '' }, near = null) {
  const [wanted, before, after] = [t, b, a].map((text) => bare(text ?? '').str)
  if (wanted) {
    const places = everywhere(book.str, wanted)
    const at = places.length ? best(book, places, wanted.length, { before, after }, near) : null
    if (at !== null) return { at, pieces: pieces(book, at, at + wanted.length) }
    if (!places.length && wanted.length > SEED) {
      const runs = seeded(book, wanted, near)
      if (runs.length) return { at: runs[0].from, pieces: runs.flatMap(({ from, to }) => pieces(book, from, to)) }
    }
  }
  if (before.length + after.length < SEED) return null
  for (const [text, isBefore] of [[before.slice(-FEW), true], [after.slice(0, FEW), false]]) {
    const places = text.length >= SEED ? everywhere(book.str, text) : []
    if (!places.length || places.length > 1 && near == null) continue
    const at = places.length === 1 ? places[0] : places.reduce((one, other) => (Math.abs(other - near) < Math.abs(one - near) ? other : one))
    const spot = isBefore ? at + text.length - 1 : at
    return { at: spot, pieces: pieces(book, spot, spot + 1), isNear: true }
  }
  return null
}

export function locateAll(book, notes) {
  const first = notes.map((note) => locate(book, note))
  const sure = first.map((found, k) => (found ? { k, at: found.at } : null)).filter(Boolean)
  return notes.map((note, k) => {
    const [before, after] = [sure.findLast((one) => one.k < k), sure.find((one) => one.k > k)]
    const near = before && after ? (before.at + after.at) / 2 : before?.at ?? after?.at ?? null
    if (near === null) return first[k]
    return locate(book, note, near) ?? first[k]
  })
}

export function spotOf(words, { a, b }) {
  const middle = Math.floor((a + b - 1) / 2)
  const line = words.lines.find((one) => middle >= one.a && middle < one.b) ?? words.lines.reduce((one, other) => (Math.abs(other.a - middle) < Math.abs(one.a - middle) ? other : one), words.lines[0])
  return line ?? null
}

export function boxesOf(words, { a, b }) {
  return words.lines.flatMap((line) => {
    let [from, to] = [Math.max(a, line.a), Math.min(b, line.b)]
    while (from < to && /\s/.test(words.str[from])) from += 1
    while (to > from && /\s/.test(words.str[to - 1])) to -= 1
    return from < to ? [{ x0: words.xs[from], x1: words.xe[to - 1], y0: line.y0, y1: line.y1, line }] : []
  })
}

function unpacked(moves, unit) {
  const rows = []
  let [x, y] = [0, 0]
  for (let k = 0; k < moves.length; k += 3) {
    x += moves[k]
    y += moves[k + 1]
    rows.push([x / unit, y / unit, moves[k + 2] / unit])
  }
  return rows
}

export function loosened({ t, s }) {
  const [em, unit] = [44, 8]
  const rows = s.map(([tool, paint, moves]) => [tool, paint, unpacked(moves, FINE).map(([x, y, width]) => [(x * em) / 2, y * em, width * em])])
  const all = rows.flatMap(([, , points]) => points)
  const [left, top] = [0, 1].map((k) => Math.min(...all.map((row) => row[k])))
  const [right, foot] = [0, 1].map((k) => Math.max(...all.map((row) => row[k])))
  const packed = (points) => {
    let before = [0, 0]
    return points.flatMap(([x, y, width]) => {
      const now = [Math.round((x - left) * unit), Math.round((y - top) * unit)]
      const move = [now[0] - before[0], now[1] - before[1], Math.max(1, Math.round(width * unit))]
      before = now
      return move
    })
  }
  return { k: 'note', t, w: Math.max(1, right - left), h: Math.max(1, foot - top), s: rows.map(([tool, paint, points]) => [tool, paint, packed(points)]) }
}

export function onWords(words, piece, { t, s }, place) {
  const letters = []
  for (let k = piece.a; k < piece.b; k += 1) if (!/[\s\u00ad]/.test(words.str[k])) letters.push(k)
  if (!letters.length) return []
  const signs = [...t].map((sign, k) => ({ sign, k })).filter(({ sign }) => sign !== ' ')
  const lineOf = (k) => words.lines.find((line) => k >= line.a && k < line.b)
  const share = (at) => {
    let k = signs.findLastIndex((one) => one.k <= at)
    if (k < 0) k = 0
    return [Math.min(letters.length - 1, Math.round((k * letters.length) / signs.length)), at - signs[k].k]
  }
  return s.flatMap(([tool, paint, moves]) => {
    const parts = []
    for (const [at, down, width] of unpacked(moves, FINE)) {
      const [n, rest] = share(Math.min(t.length - 1e-6, Math.max(0, at)))
      const letter = letters[n]
      const line = lineOf(letter)
      if (!line) continue
      const em = line.h
      const wide = words.xe[letter] - words.xs[letter]
      const out = at < 0 ? at : at > t.length ? at - t.length : 0
      const x = words.xs[letter] + Math.min(1, Math.max(0, rest)) * wide + (out * em) / 2 / place
      if (parts.at(-1)?.line !== line) parts.push({ line, points: [] })
      parts.at(-1).points.push([x, line.base + down * em, (width * em) / place])
    }
    return parts.filter(({ points }) => points.length > 1 || parts.length === 1).map(({ points }) => ({ tool, paint, points }))
  })
}

export function besideLines(words, piece, { e, s }, place) {
  const boxes = boxesOf(words, piece)
  if (!boxes.length) return []
  const [top, foot, em] = [boxes[0].y0, boxes.at(-1).y1, boxes[0].line.h]
  const lines = words.lines.filter(({ h }) => h > 0.8 * em)
  const edge = e ? Math.max(...lines.map(({ x1 }) => x1)) : Math.min(...lines.map(({ x0 }) => x0))
  return s.map(([tool, paint, moves]) => ({ tool, paint, points: unpacked(moves, FINE).map(([x, y, width]) => [edge + (x * em) / place, top + y * (foot - top), (width * em) / place]) }))
}

export function marginOf(words, isRight) {
  const sizes = words.lines.flatMap(({ h, a, b }) => Array(Math.max(0, b - a)).fill(h)).sort((one, other) => one - other)
  const usual = sizes[sizes.length >> 1] ?? 0
  const lines = words.lines.filter(({ h, a, b, x0, x1 }) => h > 0.5 * usual && (b - a > 3 || x0 > FARTHEST && x1 < 1 - FARTHEST))
  const [x0, x1] = lines.length ? [Math.min(...lines.map((line) => line.x0)), Math.max(...lines.map((line) => line.x1))] : [0.13, 0.87]
  const own = isRight ? 1 - x1 : x0
  const other = isRight ? x0 : 1 - x1
  const isOut = own >= LEAST_ROOM || own >= other
  const right = isOut ? isRight : !isRight
  return right ? { left: x1 + GAP, right: 1 - EDGE, isRight: true } : { left: EDGE, right: x0 - GAP, isRight: false }
}

export function layInMargin(notes, { left, right, isRight }, place, taken = []) {
  const room = Math.max(LEAST_ROOM, right - left)
  const natural = FULL_MM / PAPER_MM
  const made = notes.map((note) => {
    const scale = Math.min(natural, room / Math.max(1, note.w))
    return { ...note, scale, wide: note.w * scale, high: note.h * scale * place }
  }).sort((one, other) => one.v - other.v)
  const [from, to] = [HEAD_FOOT, 1 - HEAD_FOOT]
  const all = made.reduce((sum, { high }) => sum + high + GAP, 0)
  const fit = Math.min(1, (to - from) / Math.max(0.01, all))
  let free = from
  for (const one of made) {
    Object.assign(one, { scale: one.scale * fit, wide: one.wide * fit, high: one.high * fit })
    one.y = Math.max(free, one.v - Math.min(one.high / 2, 0.02))
    for (const [a, b] of taken) if (one.y < b && one.y + one.high > a && one.wide > room - 0.035) one.y = b
    free = one.y + one.high + GAP
  }
  let last = to
  for (const one of [...made].reverse()) {
    one.y = Math.max(from, Math.min(one.y, last - one.high))
    last = one.y - GAP
  }
  return made.map((one) => ({ ...one, x: isRight ? left : right - one.wide }))
}

export function drawnAt({ s, x, y, scale }, place) {
  return s.map(([tool, paint, moves]) => ({ tool, paint, points: unpacked(moves, STEP).map(([across, down, width]) => [x + across * scale, y + down * scale * place, width * scale]) }))
}


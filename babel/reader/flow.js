const LEVEL = 0.4
const LARGER = 1.12
const SMALLER = 0.92
const APART = 1.45
const FAR = 2.6
const INITIAL = 1.7
const WIDE_WORDS = { gap: [0.6, 3], rows: 3, few: 1.2, many: 3.5, even: 0.4, column: 0.6 }
const SOLID = [1.12, 0.84]
const STRAIGHT = 0.006
const SAME_PLACE = 0.0005
const TWICE = 0.8
const RAISED = { letters: 4, up: 0.75, gap: 0.6, least: 0.12 }
const MARGIN = { number: /^\s*\S{0,2}\d+\S{0,2}\s+/, letter: /\s+[\p{Ll}\p{Lu}]\s*$/u, gap: 1 }
const COLUMNS = { rows: 3, gap: 1 }
const FILLED = 0.9
const NOTE = /^\s*\d{1,3}\s*$/
const NOTED = /[\p{L}\p{P}]\s*$/u
const UNEVEN = 1.5
const LONG_LINE = 14
const DRIFT = [0.008, 0.12]
const TIGHT = 1.45
const RUNNING = /^\W{0,2}\d{1,4}\W{0,2}\s+\S*\p{L}|\p{L}\S*\s+\W{0,2}\d{1,4}\W{0,2}$/u
const ROUGH = { near: 0.09, off: 0.025, share: 0.3 }
const SPREAD = { gap: 9, lap: 3, near: 6.5 }
const STACKED = { least: 12, share: 0.7 }
const INDENT = [0.45, 9]
const SHORT = 0.18
const OVERLAP = 0.3
const FEW_LETTERS = 0.45
const HEAD_LETTERS = 160
const VERSE_LINES = 4
const VERSE_SHORT = 0.7
const VERSE = { capitals: 0.85, least: 6, off: 0.05, stops: 0.6, long: 90 }
const BY_HAND = { least: 4, gap: 0.1, share: 0.85, edge: 0.7 }
const CAPITAL = /^["'“‘«]?\p{Lu}/u
const QUOTED = 1.1
const EDGE = { top: 0.14, foot: 0.86, least: 0.6 }
const CUT_ROOM = 0.14
const READABLE = 0.45
const CODE = /[()[\]{}=<>^`|\\]/g
const CODED = 0.09
const YEARS = /(?<!\S)[([](?:1\d|20)\d\d[\d()[\],;:/^–-]*[)\]]/gu
const OTHER_SCRIPT = /[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\uf900-\ufaff\p{Script=Arabic}\p{Script=Hebrew}\p{Script=Devanagari}\p{Script=Thai}]/gu
const WORD = /^[^\p{L}\p{N}]*\p{L}{2,}(?:['’\-–—./]\p{L}+)*['’]?[^\p{L}\p{N}]*\d{0,3}[^\p{L}\p{N}]*$/u
const LAST_NUMBER = /(\p{L}[.!?][)'’”"»]?)\s(\d{1,3})$/u
const NOTE_NUMBER = /(\p{L}{3,})([.,;:!?]?[)\]'’”"»]{0,2}[.,;:!?]?)(\d{1,3})(?=[\s)\]]|$)/gu
const NOTE_AFTER = /(?<=\p{L})([.,;:!?][)\]'’”"»]{0,2}|[)\]’”»])\s(\d{1,3})(?=\s|$)/gu
const NOTE_START = /^\s*(\d{1,3})[.)]?\s/
const SAID = 40
const REAL_WORD = /(?<![\p{L}\p{N}])\p{L}{3,}(?![\p{L}\p{N}])/u
const LETTER = /\p{L}/u
const LETTERS = /\p{L}/gu
const COUNTED = /[\p{L}\p{N}]/gu
const NUMBER = /^[\s\p{P}\p{S}]*(?:\d{1,5}|[ivxlcdm]{1,8})[\s\p{P}\p{S}]*$/iu
const LEADER = /^(.*?\p{L}.*?)(\s*(?:[.·…‧]\s*){4,}|\s{3,})\s*(\d{1,5}|[ivxlc]{1,7})\s*$/iu
const DOT = /[.·…‧]/
const BROKEN = /[-\u2010\u00ad¬]$/u
const HAN = /[\u3000-\u30ff\u3400-\u9fff\uf900-\ufaff\uff00-\uff60]/
const STOPS = /[.!?…。！？]["'”’»›)\]」』）]*\d{0,3}$/u
const NOTE_MARK = /^\s*(?:[\d*†‡§]{1,3}|[a-z]\))[\s.)]/u
const LIST_NUMBER = /^\s*(?:\d{1,3}(?:\.\d{1,3})*|[IVXLC]{1,6})$/
const CLOSERS = '"\'”’»›)]」』）】》'
const WIDE_STOP = '。！？'
const SHORT_WORDS = new Set('mr mrs ms dr prof st ste vol vols no nos nr pp p cf ed eds trans fig figs ch chap sec art al op vs etc e.g i.e ibid viz approx ca c fl b d jr sr rev gen col capt lt sgt hon messrs mme mlle m mm bd hrsg z.b d.h u.a bzw usw vgl s sog evtl geb gest jh nach p.ej sr sra dra ud uds pág págs núm art.cit loc.cit cit n t'.split(' '))

const median = (values) => [...values].sort((a, b) => a - b)[values.length >> 1]
const count = (text) => text.match(COUNTED)?.length ?? 0

export function sentencesIn(text) {
  const ends = []
  for (let k = 0; k < text.length; k += 1) {
    const letter = text[k]
    if (!'.!?…'.includes(letter) && !WIDE_STOP.includes(letter)) continue
    let end = k + 1
    while (end < text.length && ('.!?…'.includes(text[end]) || WIDE_STOP.includes(text[end]) || CLOSERS.includes(text[end]))) end += 1
    if (WIDE_STOP.includes(letter)) {
      ends.push(end)
      k = end - 1
      continue
    }
    const mark = /^\d{1,3}(?=\s|$)/.exec(text.slice(end))
    if (mark && !/\d$/.test(text.slice(0, k))) end += mark[0].length
    const rest = /^\s+(["'“‘«‹„(\[¿¡—–-]*\s?)(.)/u.exec(text.slice(end))
    if (!rest || !/[\p{Lu}\p{Lo}\p{N}]/u.test(rest[2])) { k = end - 1; continue }
    if (letter === '.') {
      if (LIST_NUMBER.test(text.slice(ends.at(-1) ?? 0, k))) { k = end - 1; continue }
      const word = /([\p{L}.]+)$/u.exec(text.slice(0, k))?.[1] ?? ''
      const joined = /(?<=\p{Ll})\p{Lu}\p{L}*$/u.exec(word)?.[0] ?? word
      if (/^\p{Lu}$/u.test(word) || /^(?:\p{L}\.)+\p{L}$/u.test(word) || SHORT_WORDS.has(word.toLowerCase()) || SHORT_WORDS.has(joined.toLowerCase())) { k = end - 1; continue }
    }
    ends.push(end)
    k = end - 1
  }
  if (ends.at(-1) !== text.length) ends.push(text.length)
  const found = []
  let from = 0
  for (const end of ends) {
    if (text.slice(from, end).trim()) found.push([from + /^\s*/.exec(text.slice(from, end))[0].length, end])
    from = end
  }
  if (found.length > 1 && !LETTER.test(text.slice(...found.at(-1)))) found.splice(-2, 2, [found.at(-2)[0], found.at(-1)[1]])
  return found
}

const isInitial = (before, line) => before.b === line.a && before.b - before.a < 5 && before.h > INITIAL * line.h

function withInitials(lines) {
  const found = []
  let open = null
  for (const line of lines) {
    const before = found.at(-1)
    if (before && isInitial(before, line)) {
      const { x0, x1, y0, y1 } = before
      found[found.length - 1] = { ...line, a: before.a, x0: Math.min(x0, line.x0), initial: { x0, x1, y0, y1 } }
      open = { ...before, lead: Math.max(0, line.x0 - x0) }
    } else if (open && line.x0 > open.x1 - 0.5 * line.h && line.x0 < open.x1 + 4 * line.h && line.base > open.y0 && line.base < open.y1) found.push({ ...line, lead: open.lead })
    else {
      open = null
      found.push(line)
    }
  }
  return found
}

const edgeOf = ({ x0, lead = 0 }) => x0 - lead

function wideGaps(near, { h }, place) {
  const rows = []
  for (const line of [...near].sort((one, other) => one.base - other.base)) {
    const row = rows.at(-1)
    if (row && line.base - row[0].base < 0.4 * h) row.push(line)
    else rows.push([line])
  }
  const isWide = (gap) => gap * place > WIDE_WORDS.gap[0] * h && gap * place < WIDE_WORDS.gap[1] * h
  const gaps = rows.reduce((sum, row) => sum + row.sort((one, other) => one.x0 - other.x0).slice(1).filter((line, k) => isWide(line.x0 - row[k].x1)).length, 0)
  return rows.length > WIDE_WORDS.rows ? gaps / rows.length : 0
}

function isCrossed(lines, from, to, line, place) {
  const middle = (from + to) / 2
  const near = lines.filter((other) => Math.abs(other.base - line.base) < SPREAD.near * line.h && Math.abs(other.base - line.base) > 0.5 * line.h)
  const over = near.filter(({ x0, x1 }) => x0 < middle - 0.01 && x1 > middle + 0.01)
  const isLevel = (one, other) => Math.abs(other.base - one.base) < 0.4 * line.h
  const open = new Map(near.filter((one) => one.x1 <= middle).flatMap((one) => {
    const after = near.filter((other) => other.x0 >= middle && isLevel(one, other)).map(({ x0 }) => x0)
    return after.length ? [[Math.round((2 * one.base) / line.h), Math.min(...after)]] : []
  }))
  if (over.length > open.size) return true
  const gaps = open.size ? wideGaps(near, line, place) : 0
  if (gaps < (over.length ? WIDE_WORDS.few : WIDE_WORDS.many)) return false
  if (over.length && gaps > WIDE_WORDS.many) return true
  const starts = [...open.values()]
  const edge = median(starts)
  return starts.filter((x0) => Math.abs(x0 - edge) * place < WIDE_WORDS.even * line.h).length < WIDE_WORDS.column * starts.length
}

export function inOrder(words) {
  const { lines, str, xs, xe } = words
  if (words.down || lines.some((line, k) => k && line.a < lines[k - 1].b)) return words
  const order = lines.map((_, k) => k)
  const place = words.place || 0.66
  const isBefore = (left, right) => left.x1 <= right.x0 + 0.2 * right.h || left.x0 < right.x0 && left.x1 < right.x1 && (left.x1 - right.x0) * place < SPREAD.lap * Math.min(left.h, right.h)
  const isTurned = (right, left) => !right.turned && !left.turned && !right.down && !left.down && Math.abs(right.base - left.base) < 0.5 * Math.max(right.h, left.h) && isBefore(left, right)
    && right.x0 - left.x1 < SPREAD.gap * left.h && isCrossed(lines, left.x1, right.x0, left, words.place || 0.66)
  for (let k = 1; k < lines.length; k += 1) if (isTurned(lines[order[k - 1]], lines[order[k]])) [order[k - 1], order[k]] = [order[k], order[k - 1]]
  if (order.every((one, k) => one === k)) return words
  const first = lines[0].a
  const spots = Array.from({ length: first }, (_, k) => k)
  const moved = order.map((one) => {
    const line = lines[one]
    const a = spots.length
    for (let at = line.a; at < (lines[one + 1]?.a ?? str.length); at += 1) spots.push(at)
    return { ...line, a, b: a + line.b - line.a }
  })
  return { ...words, str: spots.map((at) => str[at]).join(''), xs: spots.map((at) => xs[at]), xe: spots.map((at) => xe[at]), lines: moved }
}

function onOneRow(before, line, lines, words) {
  if (!before || line.a - before.b > 2 || line.a < before.b || isInitial(before, line)) return false
  const high = Math.max(before.h, line.h)
  const [first, next] = [before, line].map(({ a, b }) => words.str.slice(a, b).trim())
  const gap = (line.x0 - before.x1) * (words.place || 0.66)
  const isRaised = Math.min(first.length, next.length) <= RAISED.letters && !LETTER.test(first.length < next.length ? first : next)
  const isSpeck = !count(next) && line.x0 > before.x0 && line.x1 < before.x1
  if (isSpeck && Math.abs(before.base - line.base) < 0.35 * high) return true
  const isNext = gap > -0.3 * high && gap < 1.2 * high
  const step = Math.min(...[before.base, ...(isNext ? [before.end ?? before.base] : [])].map((base) => Math.abs(base - line.base)))
  if (step > (isRaised ? RAISED.up : isNext ? 0.55 : 0.35) * high || line.x0 < before.x0) return false
  if (isRaised && Math.abs(gap) < RAISED.gap * high) return true
  if (Math.max(before.h, line.h) > UNEVEN * Math.min(before.h, line.h)) return gap > -0.3 * high && gap < SPREAD.gap * line.h && isCrossed(lines, before.x1, line.x0, line, words.place || 0.66)
  if (gap <= 0.8 * high) return gap > -SPREAD.lap * line.h
  const isAlone = !lines.some((other) => { const far = Math.abs(other.base - line.base); return far > 0.5 * line.h && far < 2.6 * line.h })
  if (isAlone && gap < 4 * high && !NUMBER.test(first) && !NUMBER.test(next)) return true
  return gap < SPREAD.gap * line.h && isCrossed(lines, before.x1, line.x0, line, words.place || 0.66)
}

function inRows(lines, words) {
  const found = []
  for (const line of lines) {
    const before = found.at(-1)
    if (!onOneRow(before, line, lines, words)) { found.push(line); continue }
    const main = line.b - line.a > before.b - before.a ? line : before
    const isNote = main === before && NOTE.test(words.str.slice(line.a, line.b)) && NOTED.test(words.str.slice(before.a, before.b)) && before.base - line.base > RAISED.least * before.h
    found[found.length - 1] = { ...before, b: line.b, x1: Math.max(before.x1, line.x1), y0: Math.min(before.y0, line.y0), y1: Math.max(before.y1, line.y1), base: main.base, end: LETTER.test(words.str.slice(line.a, line.b)) ? line.base : before.end ?? before.base, h: main.h, skips: bothOf(before.skips, line.skips), notes: bothOf(before.notes, isNote ? rangeOf(line.a, line.b) : line.notes) }
  }
  return found
}

function pairsIn(lines) {
  return lines.flatMap((line) => {
    const after = lines.filter((other) => other.x0 > line.x1 && Math.abs(other.base - line.base) < LEVEL * line.h).map(({ x0 }) => x0)
    return after.length ? [[line.x0, Math.min(...after)]] : []
  })
}

function inColumns(rows, lines, words) {
  const pairs = pairsIn(lines)
  if (pairs.length < COLUMNS.rows) return rows
  const { str, xs, xe } = words
  const isNear = (one, other) => Math.abs(one - other) < STRAIGHT
  const isEdge = (x0, edge) => {
    const alike = pairs.filter(([left, right]) => isNear(left, x0) && isNear(right, edge)).length
    return alike >= COLUMNS.rows && alike > lines.filter((line) => line.x0 < edge - STRAIGHT && line.x1 > edge + STRAIGHT).length
  }
  const isCell = (text) => REAL_WORD.test(text) && !NUMBER.test(text)
  const cut = (line) => {
    for (let at = line.a + 1; at < line.b; at += 1) {
      if (/\s/.test(str[at]) || !/\s/.test(str[at - 1])) continue
      const end = line.a + str.slice(line.a, at).trimEnd().length
      if (end === line.a || (xs[at] - xe[end - 1]) * (words.place || 0.66) < COLUMNS.gap * line.h) continue
      if (!isCell(str.slice(line.a, end)) || !isCell(str.slice(at, line.b)) || !isEdge(line.x0, xs[at])) continue
      return [{ ...line, b: end, x1: xe[end - 1] }, ...cut({ ...line, a: at, x0: xs[at] })]
    }
    return [line]
  }
  return rows.flatMap(cut)
}

export const unitsIn = (text) => [...text].reduce((sum, letter) => sum + (HAN.test(letter) ? 2 : /[iljtfrI.,:;'’‘!|()[\]\s-]/.test(letter) ? 0.58 : /[mwMW—…]/.test(letter) ? 1.5 : /\p{Lu}/u.test(letter) ? 1.32 : 1), 0)

function evenHeights(lines, words) {
  const place = words.place || 0.66
  const wide = lines.map((line) => { const text = words.str.slice(line.a, line.b).trim(); return text.length < LONG_LINE ? 0 : ((line.x1 - line.x0) * place) / unitsIn(text) })
  const pairs = lines.slice(1).map((_, k) => [k, k + 1]).filter(([k, next]) => wide[k] && wide[next] && Math.abs(wide[k] / wide[next] - 1) < ROUGH.near)
  const isRough = pairs.length > 4 && pairs.filter(([k, next]) => Math.abs(lines[k].h / lines[next].h - 1) > ROUGH.off).length > ROUGH.share * pairs.length
  const rate = median(lines.map(({ h }, k) => (wide[k] ? h / wide[k] : 0)).filter(Boolean))
  if (!rate) return lines
  const isWritten = lines.map(({ a, b }) => count(words.str.slice(a, b)) > RAISED.letters)
  const stepOf = (line) => Math.min(...lines.filter((other, k) => isWritten[k] && sharesColumn(line, other)).map(({ base }) => Math.abs(base - line.base)).filter((step) => step > LEVEL * line.h))
  const inRoom = (line, high) => {
    const step = high > line.h ? stepOf(line) : Infinity
    return high > SOLID[0] * step ? Math.max(line.h, SOLID[1] * step) : high
  }
  const guess = lines.map((line, k) => (isRough && wide[k] ? inRoom(line, rate * wide[k]) : line.h))
  const alike = (k, other) => (wide[k] ? Math.abs(wide[other] / wide[k] - 1) < (isRough ? 0.16 : 0.1) : isRough && Math.abs(guess[other] / guess[k] - 1) < 0.35)
  const isTight = (k, other) => { const step = Math.abs(lines[other]?.base - lines[k].base); return wide[other] && step > 0.3 * guess[other] && step < TIGHT * guess[other] }
  return lines.map((line, k) => {
    if (isRough && isTight(k, k - 1) && isTight(k, k + 1) && Math.abs(guess[k - 1] / guess[k + 1] - 1) < 0.16) return { ...line, h: median([guess[k - 1], guess[k], guess[k + 1]]) }
    const others = [-2, -1, 1, 2].map((step) => k + step).filter((other) => wide[other] && alike(k, other) && Math.abs(lines[other].base - line.base) < 5 * line.h && Math.abs(guess[other] / guess[k] - 1) < 0.4)
    if (others.length < 2 && !isRough || !others.length) return { ...line, h: guess[k] }
    return { ...line, h: median([...others.map((other) => guess[other]), ...(wide[k] ? [guess[k]] : [])]) }
  })
}

function withoutMargins(lines, words) {
  const long = lines.filter(({ a, b }) => b - a > 24)
  if (long.length < 5) return lines
  return lines.map((line) => {
    const beside = long.filter((other) => other !== line && Math.min(other.x1, line.x1) - Math.max(other.x0, line.x0) > 0.5 * (other.x1 - other.x0))
    if (beside.length < 4) return line
    const edgeAt = (share, name) => beside.map((other) => other[name]).sort((one, other) => one - other)[Math.floor(share * beside.length)]
    const [left, right] = [edgeAt(0.3, 'x0'), edgeAt(0.7, 'x1')]
    const text = words.str.slice(line.a, line.b)
    const lone = MARGIN.letter.exec(text)
    const isLone = lone && (words.xs[line.a + text.trimEnd().length - 1] - words.xe[line.a + lone.index - 1]) * (words.place || 0.66) > MARGIN.gap * line.h
    const isItem = line.h > SMALLER * median(beside.map(({ h }) => h)) && beside.some((other) => Math.abs(other.x0 - line.x0) < STRAIGHT && other.base - line.base > LEVEL * line.h && other.base - line.base < FAR * line.h && !MARGIN.number.test(words.str.slice(other.a, other.b)))
    const [first, last] = [isItem ? null : MARGIN.number.exec(text), /\s\S*\d\S{0,2}\s*$/.exec(text) ?? (isLone ? lone : null)]
    const cut = { ...line }
    if (last && line.x1 > right + 0.02 && words.xs[line.a + last.index + 1] > right - 0.004) Object.assign(cut, { b: line.a + last.index, x1: words.xe[line.a + last.index - 1] ?? right })
    if (first && line.x0 < left - 0.02 && words.xe[line.a + first[0].trimEnd().length - 1] < left + 0.004 && first[0].length < text.length) Object.assign(cut, { a: line.a + first[0].length, x0: words.xs[line.a + first[0].length] ?? left })
    return cut
  })
}

function spacedOut(words, a, b) {
  const text = words.str.slice(a, b)
  const parts = text.split(/\s+/)
  if (parts.length < 4 || parts.filter((part) => part.length === 1).length < 0.7 * parts.length || !LETTER.test(text)) return null
  const gaps = []
  for (let i = a + 1; i < b - 1; i += 1) if (/\s/.test(words.str[i])) gaps.push([i, words.xs[i + 1] - words.xe[i - 1]])
  const usual = median(gaps.map(([, gap]) => gap))
  const isWide = ([i, gap]) => gap > usual * 1.55 + 0.001 || /\p{Ll}/u.test(words.str[i - 1]) && /\p{Lu}/u.test(words.str[i + 1])
  return new Set(gaps.filter((one) => !isWide(one)).map(([i]) => i))
}

const rangeOf = (from, to) => new Set(Array.from({ length: Math.max(0, to - from) }, (_, k) => from + k))
const bothOf = (one, other) => (one && other ? new Set([...one, ...other]) : one ?? other)

function onlyOnce(lines, words) {
  const isTwin = (one, other) => Math.abs(one.base - other.base) < 0.35 * one.h && Math.abs(one.x0 - other.x0) < 0.02 && words.str.slice(one.a, one.b).trim() === words.str.slice(other.a, other.b).trim()
  const isSamePlace = (one, other) => ['x0', 'x1', 'base'].every((name) => Math.abs(one[name] - other[name]) < SAME_PLACE)
  const copies = new Set(lines.filter((line, k) => lines.some((other, at) => at < k && isSamePlace(line, other) && isTwin(line, other))))
  const isWholeTwice = 2 * copies.size > TWICE * lines.length
  return lines.filter((line, k) => !(isWholeTwice && copies.has(line)) && !lines.slice(Math.max(0, k - 3), k).some((other) => isTwin(line, other))).map((line, k, all) => {
    const before = all[k - 1]
    if (!before || Math.abs(before.base - line.base) > 0.35 * line.h || line.x0 < before.x0 || line.x0 > before.x1 - 0.3 * line.h) return line
    const [end, text] = [words.str.slice(before.a, before.b).trimEnd(), words.str.slice(line.a, line.b)]
    const long = Array.from({ length: Math.min(end.length, text.length - 1) }, (_, at) => at + 1).findLast((at) => end.endsWith(text.slice(0, at))) ?? 0
    if (!long || Math.abs((words.xe[line.a + long - 1] ?? 0) - before.x1) > line.h) return line
    return { ...line, skips: rangeOf(line.a, line.a + long), x0: words.xs[line.a + long] ?? before.x1 }
  })
}

function leaderOf(words, a, [, title, dots, number]) {
  const from = a + title.length
  const places = [...dots].flatMap((letter, k) => (DOT.test(letter) ? [from + k] : []))
  const until = words.xs[words.str.indexOf(number, from + dots.length)] ?? words.xe[from + dots.length]
  if (places.length < 4) return { until }
  const [first, last] = [words.xs[places[0]], words.xe[places.at(-1)]]
  const count = places.reduce((sum, at) => sum + (words.str[at] === '…' ? 3 : 1), 0)
  return { until, leader: { x0: first, x1: last, step: (last - first) / count } }
}

function linesOf(words) {
  const flat = onlyOnce(words.lines.filter((line) => !line.turned && !line.down), words)
  return evenHeights(withoutMargins(withInitials(inColumns(inRows(flat, words), flat, words)), words), words).map((line) => {
    let [a, b] = [line.a, line.b]
    while (a < b && /\s/.test(words.str[a])) a += 1
    while (b > a && /\s/.test(words.str[b - 1])) b -= 1
    const text = words.str.slice(a, b)
    const leader = LEADER.exec(text)
    if (leader) b = a + leader[1].trimEnd().length
    const skips = bothOf(line.skips, spacedOut(words, a, b))
    const own = skips ? [...words.str.slice(a, b)].filter((_, k) => !skips.has(a + k)).join('') : words.str.slice(a, b)
    return { ...line, ...(leader && !line.left ? leaderOf(words, a, leader) : {}), a, b, text: own, skips, x0: line.left ? line.x0 : words.xs[a] ?? line.x0, x1: leader && !line.left ? words.xe[b - 1] : line.x1, isEntry: !!leader }
  }).filter(({ text }) => text)
}

function withDrift(lines) {
  const long = lines.filter(({ a, b, left }) => b - a > 20 && !left)
  if (long.length < 8) return lines
  const slopes = []
  long.forEach((line, k) => {
    for (const other of long.slice(k + 1, k + 14)) {
      const down = other.base - line.base
      if (down < 0.04) continue
      slopes.push((other.x0 - line.x0) / down, (other.x1 - line.x1) / down)
    }
  })
  const drift = slopes.length > 20 ? median(slopes) : 0
  if (Math.abs(drift) < DRIFT[0] || Math.abs(drift) > DRIFT[1]) return lines
  return lines.map((line) => {
    const dx = drift * (line.base - 0.5)
    return { ...line, x0: line.x0 - dx, x1: line.x1 - dx, dx, drift }
  })
}

const sharesColumn = (one, other) => Math.min(one.x1, other.x1) - Math.max(one.x0, other.x0) > OVERLAP * Math.min(one.x1 - one.x0, other.x1 - other.x0)

const isTitle = (line, lines) => line.text.length < 90 && RUNNING.test(line.text) && !lines.some((other) => other !== line && other.base < line.base - 0.3 * line.h && LETTER.test(other.text))

function runsOf(lines) {
  const runs = []
  let run = null
  for (const line of lines) {
    const last = run?.at(-1)
    const step = last ? line.base - last.base : 0
    const isSame = last && Math.abs(last.x0 - line.x0) < 0.012 && Math.abs(last.x1 - line.x1) < 0.012 && step < 1.8 * Math.min(last.h, line.h)
    const alike = last && Math.max(line.h, last.h) < (isSame ? UNEVEN : LARGER) * Math.min(line.h, last.h)
    const isFolio = run?.length === 1 && last.base < EDGE.top && NUMBER.test(last.text)
    if (last && alike && !line.isEntry && !last.isEntry && !isFolio && !isTitle(last, lines) && step > LEVEL * line.h && step < FAR * line.h && sharesColumn(last, line)) run.push(line)
    else runs.push(run = [line])
  }
  return runs
}

function isPoem(run, right) {
  if (run.length < VERSE.least || run.some(({ text }) => BROKEN.test(text) || text.length > VERSE.long)) return false
  const share = (test) => run.filter(test).length / run.length
  const wide = right - Math.min(...run.map(({ x0 }) => x0))
  return share(({ text }) => CAPITAL.test(text)) >= VERSE.capitals && share(({ x1 }) => right - x1 > VERSE.off * wide) >= VERSE_SHORT && share(({ text }) => STOPS.test(text)) < VERSE.stops
}

function parted(run, edge) {
  if (run.length < 2) return [run]
  if (isPoem(run, edge)) {
    const usual = median(run.slice(1).map((line, k) => line.base - run[k].base))
    return run.reduce((parts, line, k) => { if (!k || line.base - run[k - 1].base > APART * usual) parts.push([]); parts.at(-1).push(line); return parts }, []).map((part) => Object.assign(part, { isPoem: true }))
  }
  const steps = run.slice(1).map((line, k) => line.base - run[k].base)
  const usual = median(steps)
  const [left, right] = [Math.min(...run.map(edgeOf)), Math.max(...run.map(({ x1 }) => x1))]
  const wide = right - left
  const { h } = run[0]
  const tab = h * run[0].place
  const isIn = (line) => edgeOf(line) - left > INDENT[0] * tab && edgeOf(line) - left < INDENT[1] * tab
  const inner = run.filter(isIn).length
  const later = run.filter((line, k) => k && !STOPS.test(run[k - 1].text) && right - run[k - 1].x1 < SHORT * wide && (/^\p{Ll}/u.test(line.text) || HAN.test(line.text[0])))
  const hangs = inner > 0.55 * run.length && run.some((line) => !isIn(line)) && later.filter(isIn).length >= 0.5 * later.length
  const starts = hangs ? (line) => !isIn(line) : (line, before) => isIn(line) && !(/^\p{Ll}/u.test(line.text) && !STOPS.test(before.text)) && !(isIn(before) && Math.abs(edgeOf(before) - edgeOf(line)) < 0.3 * tab && !STOPS.test(before.text))
  const isLastNumber = (line, before) => isIn(line) && NUMBER.test(line.text) && STOPS.test(line.text) && LETTER.test(before.text) && right - before.x1 < SHORT * wide && Math.abs(edgeOf(before) - edgeOf(line)) < 0.3 * tab
  const parts = [[run[0]]]
  for (let k = 1; k < run.length; k += 1) {
    const [before, line] = [run[k - 1], run[k]]
    const ends = STOPS.test(before.text) && right - before.x1 > SHORT * wide
    if (steps[k - 1] > APART * usual || starts(line, before) && !isLastNumber(line, before) || ends && !/^\p{Ll}/u.test(line.text)) parts.push([])
    parts.at(-1).push(line)
  }
  return parts
}

function isBrokenByHand(lines, { left, right }) {
  const early = lines.slice(1).filter(({ text }, k) => {
    const { x0, x1, text: before } = lines[k]
    return right - x1 > (text.split(/\s/)[0].length + 1) * ((x1 - x0) / before.length) + BY_HAND.gap * (right - left)
  }).length
  return lines.length >= BY_HAND.least && early >= BY_HAND.share * (lines.length - 1)
}

function isVerse(lines, { left, right }, edge) {
  if (lines.length < VERSE_LINES || lines.some(({ text }) => BROKEN.test(text))) return false
  if (isBrokenByHand(lines, { left, right: Math.max(right, edge) })) return true
  const short = lines.filter(({ x1 }) => right - x1 > SHORT * (right - left)).length
  return short >= VERSE_SHORT * lines.length && lines.filter(({ text }) => CAPITAL.test(text)).length >= VERSE_SHORT * lines.length
}

const spreadOf = (values) => Math.max(...values) - Math.min(...values)

function alignOf(lines, { left, right }) {
  const [before, after] = [Math.min(...lines.map((line) => edgeOf(line) - left)), Math.min(...lines.map(({ x1 }) => right - x1))]
  const wide = right - left
  const isStraight = lines.length > 2 && Math.max(...lines.slice(1).map(({ x0 }) => x0)) - Math.min(...lines.slice(1).map(({ x0 }) => x0)) < STRAIGHT
  if (!isStraight && Math.min(before, after) > 0.04 * wide && Math.abs(before - after) < 0.06 * wide) return 'middle'
  const isEvenRight = spreadOf(lines.map(({ x1 }) => x1)) <= Math.max(STRAIGHT, spreadOf(lines.map(({ x0 }) => x0)))
  return !isStraight && isEvenRight && before > 0.25 * wide && after < 0.03 * wide ? 'right' : 'left'
}

function isUnder(line, before) {
  return Math.min(line.x1, before.x1) - Math.max(line.x0, before.x0) > 0.5 * Math.max(line.x1 - line.x0, before.x1 - before.x0)
}

function possible(lines) {
  const steps = lines.slice(1).flatMap((line, k) => (isUnder(line, lines[k]) ? [line.base - lines[k].base] : []))
  if (steps.length < 2) return lines
  const pitch = median(steps)
  if (pitch <= 0 || median(lines.map(({ h }) => h)) <= SOLID[0] * pitch) return lines
  return Object.assign(lines.map((line) => ({ ...line, h: Math.min(line.h, SOLID[1] * pitch) })), { isPoem: lines.isPoem })
}

function join(words, lines) {
  let text = ''
  const at = []
  const starts = []
  lines.forEach((line, k) => {
    if (k) {
      const isBroken = BROKEN.test(text) && /^\p{Ll}/u.test(line.text)
      if (isBroken) {
        text = text.slice(0, -1)
        at.pop()
      } else if (!(HAN.test(text.at(-1)) && HAN.test(line.text[0]))) {
        text += ' '
        at.push(line.a)
      }
    }
    starts.push(text.length)
    for (let i = line.a; i < line.b; i += 1) {
      if (words.str[i] === '\u00ad' && i < line.b - 1 || line.skips?.has(i)) continue
      const isNote = line.notes?.has(i)
      const isSpace = /\s/.test(words.str[i])
      if (isSpace && (isNote || text.endsWith(' '))) continue
      if (isNote && text.endsWith(' ')) {
        text = text.slice(0, -1)
        at.pop()
      }
      text += isNote ? raised(words.str[i]) : isSpace ? ' ' : words.str[i]
      at.push(i)
    }
  })
  return { text, at, starts }
}

const boxOf = (lines) => ({ x0: Math.min(...lines.map(({ x0 }) => x0)), x1: Math.max(...lines.map(({ x1 }) => x1)), y0: Math.min(...lines.map(({ y0 }) => y0)), y1: Math.max(...lines.map(({ y1 }) => y1)) })

function kindOf(lines, text, { size, column, edge, foot, isAlone, isUnder }) {
  const high = median(lines.map(({ h }) => h))
  if (isVerse(lines, column, edge)) return 'verse'
  if (high < SMALLER * size) return lines[0].base > foot && (NOTE_MARK.test(text) || lines[0].base > 0.6) ? 'note' : 'caption'
  const isFilled = lines.length > 2 && lines.slice(1, -1).every(({ x0, x1 }) => x1 - x0 > FILLED * (column.right - column.left)) && alignOf(lines, column) === 'left'
  const isShort = count(text) < HEAD_LETTERS && lines.length < 5 && !isFilled
  if (isShort && high > LARGER * size && (high > 1.35 * size || !isUnder)) return 'head'
  if (isShort && isAlone && !/[.,;:]$/.test(text) && (alignOf(lines, column) === 'middle' || text === text.toUpperCase() && LETTER.test(text))) return 'head'
  return 'body'
}

function withInset(block) {
  const { lines, column, align, h, x1 } = block
  const x0 = Math.min(...lines.map(edgeOf))
  const least = QUOTED * h * lines[0].place
  const isFar = x0 - column.left > INDENT[1] * h * lines[0].place
  if (lines.length < 2 && !isFar || align !== 'left' || block.kind === 'head' || block.isEntry || x0 - column.left < least) return block
  if (lines.length < 2) return { ...block, column: { left: x0, right: column.right }, inset: x0 - column.left, indent: 0 }
  const right = lines.length > 2 && column.right - x1 > least ? x1 : column.right
  return { ...block, column: { left: x0, right }, inset: x0 - column.left }
}

const raised = (digits) => [...digits].map((digit) => '⁰¹²³⁴⁵⁶⁷⁸⁹'[digit]).join('')
const withNoteMarks = (text, known) => text.replace(NOTE_AFTER, (all, stop, digits) => (known.has(digits) ? `${stop} ${raised(digits)}` : all)).replace(NOTE_NUMBER, (all, word, stop, digits) => (SHORT_WORDS.has(word.toLowerCase()) ? all : `${word}${stop}${raised(digits)}`)).replace(LAST_NUMBER, (all, stop, digits) => `${stop} ${raised(digits)}`)

export function isReadable(text) {
  const wide = text.match(OTHER_SCRIPT)?.length ?? 0
  const all = text.replace(/\s/g, '').length
  if (wide > 0.3 * all) return true
  const good = text.split(/\s+/).filter((word) => WORD.test(word) && !/\p{Ll}\p{Lu}\p{Lu}|\p{Ll}\p{Lu}.*\p{Ll}\p{Lu}/u.test(word))
  if ((text.replace(YEARS, '').match(CODE)?.length ?? 0) > CODED * all) return false
  return good.some((word) => (word.match(LETTERS)?.length ?? 0) > 2) && good.join('').length > READABLE * all
}

export function blocksOf(words) {
  if (!words?.lines?.length) return []
  const stacked = words.down ? words.lines.filter(({ down }) => down) : stackedLines(words)
  if (stacked) return downwards(words, stacked)
  const lines = withDrift(linesOf(words)).map((line) => ({ ...line, place: 1 / (words.place || 0.66) }))
  if (!lines.length) return []
  const sizes = lines.filter(({ text }) => LETTER.test(text)).flatMap(({ h, text }) => Array(Math.ceil(count(text) / 8)).fill(h))
  const size = sizes.length ? median(sizes) : lines[0].h
  const usual = lines.filter(({ h }) => h > SMALLER * size && h < LARGER * size)
  const wholeColumn = (line) => {
    const same = usual.filter((other) => sharesColumn(line, other))
    const from = same.length > 2 ? same : [line]
    return { left: Math.min(...from.map(({ x0 }) => x0)), right: Math.max(...from.map(({ x1 }) => x1)) }
  }
  const foot = Math.max(0, ...usual.filter(({ text }) => count(text) > 20).map(({ base }) => base))
  const known = new Set(lines.filter(({ h, base }) => h < SMALLER * size && base > 0.4).map(({ text }) => NOTE_START.exec(text)?.[1]).filter(Boolean))
  const blocks = []
  for (const run of runsOf(lines)) {
    const whole = wholeColumn(run[0])
    const ends = usual.filter((other) => sharesColumn(run[0], other)).map(({ x1 }) => x1).sort((one, other) => one - other)
    const edge = ends[Math.floor(BY_HAND.edge * ends.length)] ?? 0
    for (const own of parted(run, Math.max(whole.right, ...run.map(({ x1 }) => x1)))) {
      const isEdge = run.length === 1 && (own[0].base < EDGE.top || own[0].base > EDGE.foot)
      const part = isEdge && own[0].h < EDGE.least * size ? own.map((line) => ({ ...line, h: EDGE.least * size })) : possible(own)
      const { text: plain, at, starts } = join(words, part)
      const text = withNoteMarks(plain, known)
      const letters = text.match(LETTERS)?.length ?? 0
      const isSaid = text.length < SAID && STOPS.test(text) && REAL_WORD.test(text) && !text.match(CODE)
      if (!letters || !isSaid && (letters < FEW_LETTERS * text.replace(/\s/g, '').length || !isReadable(text))) continue
      if (isEdge && NUMBER.test(text)) continue
      const column = !own.isPoem && run.length > 2 && alignOf(run, wholeColumn(part[0])) === 'left' ? { left: Math.min(...run.map(({ x0 }) => x0)), right: Math.max(...run.map(({ x1 }) => x1)) } : wholeColumn(part[0])
      const kind = part[0].isEntry ? 'caption' : own.isPoem ? 'verse' : kindOf(part, text, { size, column, edge, foot, isAlone: run.length < 3, isUnder: lines.some((other) => sharesColumn(other, part[0]) && part[0].base - other.base > 0.4 * other.h && part[0].base - other.base < TIGHT * other.h) })
      blocks.push(withInset({
        kind, text, at, starts, lines: part, drift: part[0].drift ?? 0, ...boxOf(part), column, align: alignOf(part, column), h: median(part.map(({ h }) => h)),
        indent: part.length > 1 ? Math.max(0, edgeOf(part[0]) - Math.min(...part.slice(1).map(edgeOf))) : Math.max(0, edgeOf(part[0]) - column.left),
        isEntry: part[0].isEntry, isEdge,
      }))
    }
  }
  return blocks
}

function stackedLines({ lines, str }) {
  const letters = lines.filter(({ a, b, turned }) => !turned && str.slice(a, b).trim().length <= 2)
  if (letters.length < STACKED.least || letters.length < STACKED.share * lines.length) return null
  const columns = []
  for (const line of letters) {
    const column = columns.at(-1)
    const last = column?.at(-1)
    const step = last && line.base - last.base
    const isUnder = last && Math.abs(line.x0 + line.x1 - last.x0 - last.x1) < 0.6 * (last.x1 - last.x0) && step > 0.5 * last.h && step < 2.4 * last.h
    if (isUnder) column.push(line)
    else columns.push([line])
  }
  if (columns.filter((column) => column.length > 2).reduce((sum, column) => sum + column.length, 0) < STACKED.share * letters.length) return null
  return columns.map((column) => ({ ...column[0], ...boxOf(column), a: column[0].a, b: column.at(-1).b, h: median(column.map(({ h }) => h)), down: true }))
}

function downwards(words, lines) {
  const rows = lines.map((line) => ({ ...line, text: words.str.slice(line.a, line.b).replace(/\s+/g, '') })).filter(({ text }) => text)
  if (!rows.length) return []
  const h = median(rows.map((line) => line.h))
  const tiers = []
  for (const line of rows) {
    const last = tiers.at(-1)?.at(-1)
    if (last && line.x0 < last.x0) tiers.at(-1).push(line)
    else tiers.push([line])
  }
  return tiers.flatMap((tier) => {
    const { y0, y1, x0, x1 } = boxOf(tier)
    const parts = []
    tier.forEach((line, k) => {
      const before = tier[k - 1]
      const isNew = !before || line.y0 - y0 > 0.6 * h && line.y0 - y0 < 4 * h || STOPS.test(before.text) && y1 - before.y1 > 1.5 * h
      if (isNew) parts.push([line])
      else parts.at(-1).push(line)
    })
    return parts.map((part) => {
      let text = ''
      const at = []
      for (const line of part) for (let i = line.a; i < line.b; i += 1) if (!/\s/.test(words.str[i])) { text += words.str[i]; at.push(i) }
      return { kind: 'body', text, at, lines: part, ...boxOf(part), tier: { x0, x1, y0, y1 }, column: { left: x0, right: x1 }, align: 'left', h, indent: Math.max(0, part[0].y0 - y0), isDown: true }
    })
  }).filter(({ text }) => LETTER.test(text))
}

const flows = ({ kind, isEdge }) => kind === 'body' && !isEdge
function runsOn(block) {
  if (STOPS.test(block.text)) return false
  if (block.isDown) return block.tier.y1 - block.lines.at(-1).y1 < 1.5 * block.h
  return BROKEN.test(block.text) || block.column.right - block.lines.at(-1).x1 < SHORT * (block.column.right - block.column.left)
}

const isSmall = ({ text }) => /^["'“‘«(]?\p{Ll}/u.test(text)
const isInset = ({ indent, isDown, h }) => indent > (isDown ? 0.4 * h : 0.002)
const goesOn = (block) => isSmall(block) || !isInset(block) && (HAN.test(block.text[0]) || !/^["'“‘«]?\p{Lu}/u.test(block.text))

function glue(first, second) {
  if (BROKEN.test(first) && /^\p{Ll}/u.test(second)) return [first.slice(0, -1), second]
  return HAN.test(first.at(-1)) && HAN.test(second[0]) ? [first, second] : [`${first} `, second]
}

function isApart(last, block, own) {
  if (own.has(last) !== own.has(block)) return true
  if (last.isDown) return block.tier !== last.tier && block.tier.y0 !== last.tier.y0
  return block.y0 < last.y0
}

export function chain(blocks, before, after) {
  const own = new Set(blocks)
  const flow = [before?.findLast(flows), ...blocks.filter(flows), after?.find(flows)].filter(Boolean)
  const groups = []
  flow.forEach((block, k) => {
    const last = flow[k - 1]
    const isJoined = last && !!last.isDown === !!block.isDown && runsOn(last) && goesOn(block) && (isApart(last, block, own) || isSmall(block) && !last.isDown)
    if (isJoined) groups.at(-1).push(block)
    else groups.push([block])
  })
  const places = new Map()
  for (const group of groups) {
    let text = ''
    const spans = group.map((block, k) => {
      if (!k) {
        text = block.text
        return [0, text.length]
      }
      const [one, two] = glue(text, block.text)
      text = one + two
      return [one.length, text.length]
    })
    spans.forEach((span, k) => { if (k < spans.length - 1) span[1] = spans[k + 1][0] })
    const cuts = group.flatMap((block, k) => (k && own.has(block) && own.has(group[k - 1]) ? [spans[k][0]] : []))
    group.forEach((block, k) => places.set(block, { whole: text, from: spans[k][0], to: spans[k][1], cuts }))
  }
  return blocks.map((block) => {
    const { whole, from, to, cuts } = places.get(block) ?? { whole: block.text, from: 0, to: block.text.length, cuts: [] }
    return { ...block, whole, from, to, cuts, sentences: block.kind === 'verse' ? rowsOf(block) : sentencesIn(whole) }
  })
}

const rowsOf = ({ text, starts }) => starts.map((from, k) => [from, from + text.slice(from, starts[k + 1]).trimEnd().length])

export function moveLines(blocks, words, by) {
  const raw = words.lines.filter((line) => by.has(line))
  const pieceOn = ({ a, b, base }) => raw.filter((line) => line.a < b && line.b > a).sort((one, other) => Math.abs(one.base - base) - Math.abs(other.base - base) || other.b - other.a - one.b + one.a)[0]
  const offset = (line) => by.get(pieceOn(line)) ?? 0
  const lower = (line, y) => ({ ...line, base: line.base + y, y0: line.y0 + y, y1: line.y1 + y, ...(line.initial ? { initial: { ...line.initial, y0: line.initial.y0 + y, y1: line.initial.y1 + y } } : {}) })
  for (const block of blocks) {
    if (block.isDown) continue
    block.lines = block.lines.map((line) => lower(line, offset(line)))
    Object.assign(block, { y0: Math.min(...block.lines.map(({ y0 }) => y0)), y1: Math.max(...block.lines.map(({ y1 }) => y1)) })
  }
  return { ...words, lines: words.lines.map((line) => (by.has(line) ? lower(line, by.get(line)) : line)) }
}

export const pieceOf = ({ kind, whole, sentences }) => ({ kind, text: sentences.map(([from, to]) => whole.slice(from, to).trim()) })

export function cutAt(text, share, room = CUT_ROOM) {
  if (share <= 0) return 0
  if (share >= 1) return text.length
  const goal = share * text.length
  let best = null
  for (let k = 1; k < text.length; k += 1) {
    const [last, next] = [text[k - 1], text[k]]
    const isWord = /\s/.test(last) || HAN.test(last) && !/[，。、；：？！）》」』”’…]/.test(next) && !/[（《「『“‘]/.test(last)
    if (!isWord) continue
    const isPause = /[,;:.!?，。、；：？！]["'”’»)」』]*\s?$/u.test(text.slice(Math.max(0, k - 3), k))
    const far = Math.abs(k - goal) - (isPause ? room * text.length : 0)
    if (!best || far < best.far) best = { k, far }
  }
  return best && Math.abs(best.k - goal) < 0.5 * text.length ? best.k : Math.round(goal)
}

function cutterOf({ cuts = [] }, text, from, long) {
  const inner = cuts.filter((spot) => spot > from && spot < from + long)
  const made = [from, ...inner, from + long].map((spot) => cutAt(text, (spot - from) / long))
  const isCrowded = made.some((at, k) => k && at <= made[k - 1])
  return (spot) => cutAt(text, (spot - from) / long, isCrowded && inner.includes(spot) ? 0 : CUT_ROOM)
}

export function sharesOf(block, said) {
  const spans = []
  if (said.length !== block.sentences.length) spans.push([block.sentences[0][0], block.sentences.at(-1)[1]])
  else block.sentences.forEach((span, k) => { if (said[k] || !spans.length) spans.push([...span]); else spans.at(-1)[1] = span[1] })
  const texts = said.length === block.sentences.length ? said.filter((text, k) => text || !k) : [said.join(' ')]
  return spans.map(([from, to], k) => {
    const long = Math.max(1, to - from)
    const [start, end] = [block.from, block.to].map(cutterOf(block, texts[k], from, long))
    const [a, b] = [Math.max(from, block.from) - block.from, Math.min(to, block.to) - block.from]
    return { k, span: [from, to], text: texts[k].slice(start, end).trim(), a, b, isWhole: from >= block.from && to <= block.to, isOpen: start > 0, runsOn: end < texts[k].length }
  }).filter(({ text, a, b }) => text && b > a)
}

const SCRIPTS = [['ko', /[\uac00-\ud7af]/g], ['ja', /[\u3040-\u30ff]/g], ['zh', /[\u3400-\u9fff]/g], ['ru', /\p{Script=Cyrillic}/gu], ['el', /\p{Script=Greek}/gu], ['ar', /\p{Script=Arabic}/gu], ['he', /\p{Script=Hebrew}/gu], ['hi', /\p{Script=Devanagari}/gu], ['th', /\p{Script=Thai}/gu]]
const SMALL_WORDS = {
  en: 'the and of to in that is was he for it with as his on be at by had not are but from',
  fr: 'le la les de des et un une est que qui dans pour pas sur au du il elle ce ne se en',
  de: 'der die das und ist nicht ein eine zu den von mit sich des auf für als dem im auch es',
  es: 'el la los las de que y en un una es no por con para se del su al lo como más',
  it: 'il la di che e un una non per è del con si della le da i sono nel al gli come',
  pt: 'o a os as de que e do da em um uma não para com se no na por mais ao dos',
  nl: 'de het een en van in is dat niet te zijn op met voor die aan hij er ook als maar',
  la: 'et in est non ad cum ut quod qui sed ex si quae per esse aut ab atque enim',
  sv: 'och att det som en på är av för med den till inte har de om ett han var',
  da: 'og at det som en på er af for med den til ikke har de om et han var der',
  pl: 'i w na z do nie się że to jest o po jak od za co przez dla ale',
}
const smallWords = Object.entries(SMALL_WORDS).map(([id, words]) => [id, new Set(words.split(' '))])
const FEW_WORDS = 6

export function languageOf(text) {
  const letters = text.match(LETTERS)?.length ?? 0
  if (letters < 12) return null
  for (const [id, pattern] of SCRIPTS) if ((text.match(pattern)?.length ?? 0) > (id === 'ja' || id === 'ko' ? 0.12 : 0.4) * letters) return id
  const counts = new Map(smallWords.map(([id]) => [id, 0]))
  for (const word of text.toLowerCase().match(/\p{L}+/gu) ?? []) for (const [id, own] of smallWords) if (own.has(word)) counts.set(id, counts.get(id) + 1)
  const [[best, count]] = [...counts].sort(([, one], [, other]) => other - one)
  return count >= FEW_WORDS ? best : null
}

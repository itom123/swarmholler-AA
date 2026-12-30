const LETTER = /[\p{L}\p{N}]/u
const SAFE = new Set(['http:', 'https:', 'mailto:'])
const WHOLE = 0.5
const THIN = 0.002
const LEVEL = 0.4
const BESIDE = 0.02
const DRIFT = 60
const FEWEST = 3
const FEWEST_OF_OURS = 2
const LEFT_OUT = 8
const MOST_LINES = 5
const STRANGE = 0.02
const SPACES = /\s+/g

export function webAddress(address) {
  try {
    const url = new URL(address.trim().replace(SPACES, '%20').replace(/^\/\//, 'https://'))
    return SAFE.has(url.protocol) && (url.hostname || url.pathname.includes('@')) ? url.href : null
  } catch { return null }
}

export function onSheet({ width, height, place }) {
  const own = width / height
  const [across, down] = own > place ? [1, place / own] : [own / place, 1]
  return (x, y) => [(1 - across) / 2 + (x / width) * across, (1 - down) / 2 + (y / height) * down]
}

const around = (points) => {
  const [us, vs] = [0, 1].map((way) => points.map((point) => Math.min(1, Math.max(0, point[way]))))
  return { x0: Math.min(...us), x1: Math.max(...us), y0: Math.min(...vs), y1: Math.max(...vs) }
}

const corners = (list) => Array.from({ length: list.length >> 1 }, (_, k) => [list[2 * k], list[2 * k + 1]])

export function fromPdf(notes, { toView, ...sheet }) {
  const spot = onSheet(sheet)
  const boxOf = (points) => around(points.map(([x, y]) => spot(...toView(x, y))))
  return notes.flatMap(({ subtype, rect, quadPoints, url, dest }) => {
    const to = url ? webAddress(url) : dest
    if (subtype !== 'Link' || !to) return []
    const [x0, y0, x1, y1] = rect
    const areas = quadPoints?.length ? Array.from({ length: quadPoints.length / 8 }, (_, k) => corners([...quadPoints.slice(8 * k, 8 * k + 8)])) : [[[x0, y0], [x1, y0], [x0, y1], [x1, y1]]]
    const boxes = areas.map(boxOf).filter((box) => box.x1 - box.x0 > THIN && box.y1 - box.y0 > THIN)
    const size = boxes.reduce((sum, box) => sum + (box.x1 - box.x0) * (box.y1 - box.y0), 0)
    return boxes.length && size < WHOLE ? [{ boxes, ...(url ? { url: to } : { dest: to }) }] : []
  })
}

const lower = (letter) => { const low = letter.toLowerCase(); return letter.length > 1 ? '\ufffd' : low.length > 1 ? letter : low }

const lettersOf = ({ str }, { a, b }) => {
  const found = []
  for (let k = a; k < b; k += 1) {
    const letter = String.fromCodePoint(str.codePointAt(k))
    if (LETTER.test(letter)) found.push({ k, end: k + letter.length, letter: lower(letter), isFirst: k === a || !LETTER.test(str[k - 1]) })
    k += letter.length - 1
  }
  return found
}

function linesAt({ lines }, { left, right, base }) {
  return lines.filter((line) => !line.turned && Math.abs(line.base - base) < LEVEL * line.h && line.x1 > left - BESIDE && line.x0 < right + BESIDE).sort((a, b) => a.x0 - b.x0)
}

function rowsOn(rows, { width, height }) {
  const blocks = new Map()
  for (let k = 0; k + 4 < rows.length; k += 5) {
    const [block, at, left, right, base] = rows.slice(k, k + 5)
    if (!blocks.has(block)) blocks.set(block, { at, rows: [] })
    blocks.get(block).rows.push({ left: left / width, right: right / width, base: base / height })
  }
  return blocks
}

function find(letters, said, wanted, guess, { isTable }) {
  const isWhole = (from, count) => letters[from].isFirst && (from + count >= letters.length || letters[from + count].isFirst || letters[from + count].k > letters[from + count - 1].end)
  const places = []
  for (let from = said.indexOf(wanted); from >= 0; from = said.indexOf(wanted, from + 1)) places.push(from)
  if (isTable) {
    const whole = places.filter((from) => isWhole(from, wanted.length))
    return whole.length === 1 ? { from: whole[0], count: wanted.length } : null
  }
  const near = places.filter((from) => Math.abs(from - guess) <= DRIFT)
  if (near.length) {
    const far = (from) => Math.abs(from - guess) + (isWhole(from, wanted.length) ? 0 : 1.5)
    return { from: near.reduce((one, other) => (far(other) < far(one) ? other : one)), count: wanted.length }
  }
  for (let from = Math.max(0, guess - 2); from < Math.min(said.length, guess + DRIFT); from += 1) if (wanted.startsWith(said.slice(from))) return { from, count: said.length - from }
  return null
}

export function byBlock(links) {
  const found = new Map()
  for (const link of links) {
    if (!found.has(link.block)) found.set(link.block, [])
    found.get(link.block).push({ ...link, words: [...link.words].map(lower).join('') })
  }
  return found
}

export function fromText(rows, words, links, { boxes, ...sheet }) {
  const found = []
  for (const [block, { at, rows: lines }] of rowsOn(rows, sheet)) {
    const wanted = links.get(block)
    if (!wanted) continue
    const seen = new Set()
    const letters = lines.flatMap((row) => linesAt(words, row)).filter((line) => !seen.has(line) && seen.add(line)).flatMap((line) => lettersOf(words, line))
    const said = letters.map(({ letter }) => letter).join('')
    for (const { at: start, words: whole, isTable, to } of wanted) {
      const before = Math.max(0, at - start)
      const part = whole.slice(before)
      if (!part || start - at > said.length) continue
      const place = find(letters, said, part, Math.max(0, start - at), { isTable })
      if (!place) continue
      const [first, last] = [letters[place.from], letters[place.from + place.count - 1]]
      found.push({ boxes: boxes(words, first.k, last.end).map(({ x0, x1, y0, y1 }) => ({ x0, x1, y0, y1 })), ...(typeof to === 'string' ? { url: to } : { place: to }) })
    }
  }
  return found
}

export function isFor({ lines }, lengths) {
  let [all, strange] = [0, 0]
  for (const rows of lines) {
    for (let k = 0; k + 4 < rows.length; k += 5) {
      if (rows[k] < 0) continue
      all += 1
      if (!(rows[k] < lengths.length) || rows[k + 1] > lengths[rows[k]]) strange += 1
    }
  }
  return strange <= STRANGE * all
}

const isAfter = ([block, letter], [other, place]) => block > other || block === other && letter > place

export function spotsOf({ lines, places }, height) {
  const blocks = new Map()
  lines.forEach((rows, n) => {
    for (let k = 0; k + 4 < rows.length; k += 5) {
      if (!blocks.has(rows[k])) blocks.set(rows[k], [])
      blocks.get(rows[k]).push({ at: rows[k + 1], page: n + 1, v: rows[k + 4] / height })
    }
  })
  const pageWith = (place) => {
    let best = null
    for (let n = 0; 2 * n + 1 < places.length; n += 1) {
      const start = [places[2 * n], places[2 * n + 1]]
      if (start[0] >= 0 && !isAfter(start, place) && (!best || isAfter(start, best.start))) best = { start, page: n + 1, v: 0 }
    }
    return best && { page: best.page, v: best.v }
  }
  return ([block, letter]) => blocks.get(block)?.reduce((best, row) => (row.at <= letter && (!best || row.at > best.at) ? row : best), null) ?? (block < 0 ? null : pageWith([block, letter]))
}

const spoken = (text) => [...text.normalize('NFC').toLowerCase()].filter((letter) => LETTER.test(letter)).join('')

export function fromContents(words, outline, { isOurs = false } = {}) {
  const lines = words.lines.filter(({ down, turned }) => !down && !turned).map((line) => ({ ...line, said: spoken(words.str.slice(line.a, line.b)) })).filter(({ said }) => said)
  const titles = outline.map(({ title, page }) => ({ title: spoken(title), page }))
  const reads = (k, title) => {
    let said = ''
    for (let count = 1; count <= MOST_LINES && k + count <= lines.length; count += 1) {
      said += lines[k + count - 1].said
      if (said.startsWith(title)) return /^[\divxlc]*$/.test(said.slice(title.length)) ? count : 0
      if (said.length < 4 || !title.startsWith(said)) return 0
    }
    return 0
  }
  const shortest = isOurs ? 1 : 2
  let best = []
  for (let first = 0; first < titles.length; first += 1) {
    const chain = []
    for (let k = 0, i = first; k < lines.length && i < titles.length;) {
      let [next, count] = [i, 0]
      while (!count && next < Math.min(titles.length, i + (chain.length ? LEFT_OUT : 1))) {
        count = titles[next].title.length >= shortest && titles[next].page ? reads(k, titles[next].title) : 0
        next += 1
      }
      if (count) chain.push({ lines: lines.slice(k, k + count), page: titles[next - 1].page })
      if (count) i = next
      k += count || 1
    }
    if (chain.length > best.length) best = chain
    if (best.length >= lines.length - 1) break
  }
  if (best.length < (isOurs ? FEWEST_OF_OURS : FEWEST)) return []
  const edge = Math.max(...lines.map(({ x1 }) => x1))
  return best.map(({ lines: own, page }) => ({ boxes: own.map(({ x0, x1, y0, y1 }, k) => ({ x0, x1: isOurs && k === own.length - 1 ? edge : x1, y0, y1 })), page }))
}

export function under(links, [u, v], { across, down, slack }) {
  let best = null
  for (const link of links) {
    for (const { x0, x1, y0, y1 } of link.boxes) {
      const far = Math.hypot(Math.max(0, x0 - u, u - x1) * across, Math.max(0, y0 - v, v - y1) * down)
      const size = (x1 - x0) * (y1 - y0)
      if (far <= slack && (!best || far < best.far - 0.5 || Math.abs(far - best.far) <= 0.5 && size < best.size)) best = { link, far, size }
    }
  }
  return best?.link ?? null
}

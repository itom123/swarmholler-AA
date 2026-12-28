import { Book } from '../js/type/compose.js'
import { LNUM, SUP } from '../js/type/faces.js'
import { unzip } from '../js/type/markup.js'
import '../js/type/worker.js'
import { ALOUD, OPENING, printsOf, ROOM, SIGNS, signsIn } from './prints.js'
import { repack } from './repack.js'

const QUIET = [0.34, 0.34, 0.34]
const NUMBER = 0.78
const AWAY = 1
const TICK = { up: 0.72, down: 0.2, room: 0.14, back: 0.06, wide: 0.045 }
const HEAD_ROOM = 2.6
const HEAD_GAP = 1.3
const VALUES = [[100, 'c'], [90, 'xc'], [50, 'l'], [40, 'xl'], [10, 'x'], [9, 'ix'], [5, 'v'], [4, 'iv'], [1, 'i']]

const names = new Map()
const split = new WeakSet()
const tick = { isTick: true }
let free = 0
let done = null
let asked = false

const about = new WeakMap()

function ours(book) {
  if (!about.has(book)) about.set(book, {})
  return about.get(book)
}

const nameOf = (sign) => names.get(sign)
const short = (value) => Number(value.toFixed(4))
const latest = (signs) => signs.at(-1)
const roman = (text) => { let [rest, sum] = [text.toLowerCase(), 0]; for (const [value, sign] of VALUES) while (rest.startsWith(sign)) [rest, sum] = [rest.slice(sign.length), sum + value]; return sum }

function apart(runs) {
  return runs.flatMap((run) => {
    if (!run.t || run.t.search(SIGNS) < 0) return [run]
    const made = []
    let at = 0
    for (const { 0: found, index } of run.t.matchAll(SIGNS)) {
      if (index > at) made.push({ ...run, t: run.t.slice(at, index) })
      if (signsIn(found).length) made.push({ t: found, s: SUP | LNUM, sec: 1, isPrint: true })
      at = index + found.length
    }
    if (at < run.t.length) made.push({ ...run, t: run.t.slice(at) })
    return made
  })
}

const joined = (runs) => runs.reduce((made, run) => {
  const last = made.at(-1)
  if (run.isPrint && last?.isPrint) last.t += run.t
  else made.push({ ...run })
  return made
}, [])

function toFront(runs) {
  const k = runs.findIndex(({ isPrint }) => isPrint)
  if (k < 1) return runs
  const before = runs.slice(0, k).map(({ t = '' }) => t).join('')
  const isLabel = ALOUD.test(before.trim()) || OPENING.exec(`${before} A`)?.[0].trim() === before.trim()
  return isLabel ? [runs[k], ...runs.slice(0, k), ...runs.slice(k + 1)] : runs
}

const isWords = ({ isPrint, t, br }) => !isPrint && !br && (t === undefined || t.trim() !== '')

function without(runs, held) {
  return apart(runs).filter((run) => {
    if (run.isPrint) held.push(run)
    return !run.isPrint
  })
}

function sort(story) {
  if (split.has(story)) return
  split.add(story)
  let held = []
  for (const block of story.blocks) {
    for (const cell of (block.rows ?? []).flat()) {
      const runs = apart(cell.runs)
      if (runs.some(isWords)) [cell.runs, held] = [joined([...held, ...toFront(runs)]), []]
      else cell.runs = without(runs, held)
    }
    if (block.cap) block.cap = without(block.cap, held)
    if (!block.runs) continue
    if (block.k !== 'p') {
      const own = []
      block.runs = without(block.runs, own)
      block.begins = signsOf(own)
      held.push(...own)
      continue
    }
    const runs = apart(block.runs)
    if (runs.some(isWords)) [block.runs, held] = [joined([...held, ...toFront(runs)]), []]
    else {
      held.push(...runs.filter(({ isPrint }) => isPrint))
      block.runs = []
      block.isEmpty = true
    }
  }
  for (const note of story.notes.values()) for (const block of note) if (block.runs) block.runs = without(block.runs, [])
}

const { arrange, contentsPages, footFolio, front, items, make, margin, one, page, putLine, putWords, runningHead } = Book.prototype
const isOurs = (item) => item.margin && signsIn(item.margin).length > 0

Book.prototype.items = function (runs, how) {
  const made = items.call(this, runs, how)
  for (const [k, item] of made.entries()) if (k && isOurs(item) && made[k - 1].s) item.w = TICK.room
  return made
}

Book.prototype.arrange = function (story, look) {
  sort(story)
  return arrange.call(this, story, look).filter(({ isEmpty }) => !isEmpty)
}

const signsOf = (runs) => runs.filter(({ isPrint }) => isPrint).flatMap(({ t }) => signsIn(t))

function begun({ blocks }) {
  const starts = new Map()
  let now = null
  blocks.forEach((block, i) => {
    const runs = block.k === 'p' ? block.runs : (block.rows ?? []).flat().flatMap((cell) => cell.runs)
    const signs = block.begins ?? signsOf(runs)
    const opening = block.begins ?? signsOf(runs.slice(0, Math.max(0, runs.findIndex(isWords))))
    starts.set(i, latest(opening) ?? now)
    if (block.k === 'p' && opening.length) for (let k = i - 1; blocks[k]?.k === 'h' && !blocks[k].begins?.length; k -= 1) starts.set(k, latest(opening))
    now = latest(signs) ?? now
  })
  return starts
}

function lineOf({ items, ln }, before) {
  const { a, b } = ln
  let now = before
  for (const item of items.slice(0, a)) if (isOurs(item)) now = latest(signsIn(item.margin))
  const found = []
  let hasWords = false
  for (const item of items.slice(a, b + 1)) {
    if (item.t && !hasWords) found.push(now)
    hasWords ||= !!item.t
    if (!isOurs(item)) continue
    now = latest(signsIn(item.margin))
    if (hasWords) found.push(now)
  }
  return found
}

function named(book) {
  const starts = begun(book.story)
  const tables = new Map()
  let last = null
  return book.pages.map((page) => {
    const rows = page.rows ?? []
    const before = (i) => starts.get(i) ?? null
    const words = rows.flatMap((row) => {
      if (row.head) return [before(row.i)]
      if (row.set) return lineOf({ items: row.set.items, ln: row.set.ls[row.k] }, before(row.i))
      const found = (row.cells ?? []).flatMap(({ l }) => (l ? lineOf(l, tables.get(row.i) ?? before(row.i)) : []))
      if (found.length) tables.set(row.i, Math.max(...found))
      return found
    })
    if (page.first) words.push(before(page.from))
    const found = (words.length ? words : rows.filter(({ im }) => im).map(({ i }) => before(i))).filter((sign) => sign !== null)
    if (!found.length) return last === null ? [] : [last].map(nameOf)
    const [from, to] = [Math.min(...found), Math.max(...found)]
    last = to
    return [from, to].map(nameOf)
  })
}

const together = ([from, to]) => (from === undefined ? '' : from === to || to === undefined ? from : `${from}–${to}`)

Book.prototype.front = function (...how) {
  ours(this).isFront = true
  try { return front.apply(this, how) } finally { ours(this).isFront = false }
}

Book.prototype.page = function (pdf) {
  if (this.pages && ours(this).printed === undefined) {
    const printed = named(this)
    ours(this).printed = printed.some((names) => names.length) ? printed : null
    ours(this).starts = ours(this).printed && begun(this.story)
  }
  return page.call(this, pdf)
}

Book.prototype.contentsPages = function (pdf, list) {
  if (!ours(this).printed) return contentsPages.call(this, pdf, list)
  ours(this).listed = list.map(({ i }) => ours(this).starts.get(i)).map((sign) => (sign === undefined || sign === null ? '' : nameOf(sign)))
  const shown = list.map((line, k) => ({ ...line, page: k }))
  try { return contentsPages.call(this, pdf, shown) } finally { ours(this).listed = null }
}

Book.prototype.one = function (text, ...how) {
  return one.call(this, ours(this).listed && /^\d+$/.test(text) ? ours(this).listed[text - 1] : text, ...how)
}

const folioOf = (book, folio) => (ours(book).printed ? (ours(book).isFront ? '' : together(ours(book).printed[folio - 1] ?? [])) : folio)

Book.prototype.footFolio = function (pdf, n, folio) {
  return footFolio.call(this, pdf, n, ours(this).isHead ? folio : folioOf(this, folio))
}

Book.prototype.runningHead = function (pdf, n, folio, ...titles) {
  const name = folioOf(this, folio)
  const { headStyle, head } = this.look
  const isTitled = !!titles[n % 2 ? 0 : 1]
  const isBeside = ours(this).printed && isTitled && head !== 'none' && head !== 'folio' && headStyle.side && !headStyle.foot
  const size = headStyle?.folio || 0.96
  const wide = isBeside && name ? this.one(name, LNUM, this.S * size).w * size + HEAD_GAP : 0
  ours(this).aside = isBeside ? (name ? Math.max(0, wide - HEAD_ROOM) : -HEAD_ROOM) * this.S * (n % 2 ? 1 : -1) : 0
  ours(this).isHead = true
  try { return runningHead.call(this, pdf, n, name, ...titles) } finally { ours(this).isHead = false; ours(this).aside = 0 }
}

Book.prototype.putWords = function (pdf, line, x, ...how) {
  const by = ours(this).aside || 0
  ours(this).aside = 0
  return putWords.call(this, pdf, line, x + by, ...how)
}

Book.prototype.putLine = function (pdf, how) {
  const { items, ln, size, y } = how
  const inside = []
  let hasWords = false
  for (let k = ln.a; k <= ln.b; k += 1) {
    if (items[k].t) hasWords = true
    if (!isOurs(items[k])) continue
    if (hasWords) inside.push(k)
    else ours(this).lines?.push({ y, x: 0, signs: signsIn(items[k].margin) })
  }
  if (!inside.length) return putLine.call(this, pdf, how)
  const { image } = pdf
  const kept = inside.map((k) => items[k])
  for (const k of inside) items[k] = { w: TICK.room, im: tick, tall: 0, at: items[k].at, hr: 0 }
  const { W } = this
  const { lines } = ours(this)
  let count = 0
  pdf.image = function (picture, x, ...rest) {
    if (!picture.isTick) return image.call(this, picture, x, ...rest)
    lines?.push({ y, x: x / W, signs: signsIn(kept[count].margin) })
    count += 1
    const { ink } = this.at.st
    this.ink(QUIET)
    this.line([[x - TICK.back * size, y - TICK.up * size], [x - TICK.back * size, y + TICK.down * size]], TICK.wide * size)
    this.ink(ink.split(' ').map(Number))
  }
  try { return putLine.call(this, pdf, how) } finally {
    delete pdf.image
    inside.forEach((k, i) => { items[k] = kept[i] })
  }
}

function numberAt(book, pdf, text, x, y, side) {
  const { run } = pdf
  pdf.run = function (face, size, at, base, sorts, places, says, ...rest) { return run.call(this, face, size, at, base, sorts, places, says.map(() => ''), ...rest) }
  const line = book.one(text, LNUM, book.S * NUMBER)
  const wide = (AWAY * book.S + line.w * line.size) / book.W
  ours(book).reach = Math.max(ours(book).reach ?? 0, wide)
  try { putWords.call(book, pdf, line, x, y, side) } finally { delete pdf.run }
}

Book.prototype.margin = function (pdf, edge, x) {
  const { S, look } = this
  const { lines = [] } = ours(this)
  ours(this).lines = []
  const n = pdf.pages.length - 1
  const isLeft = this.cols > 1 ? x < this.leftOf(n) + 1 : n % 2 === 1
  const at = isLeft ? x - AWAY * S : (this.cols > 1 ? x + this.M : x + this.F) + AWAY * S
  pdf.ink(QUIET)
  for (const y of new Set(lines.map((line) => line.y))) {
    const here = lines.filter((line) => line.y === y)
    numberAt(this, pdf, here.map(({ signs }) => nameOf(latest(signs))).join(' '), at, y, isLeft ? 'r' : 'l')
    for (const { signs, x: from } of here) ours(this).begins?.push(...signs.map((sign) => [n, short(y / this.H), short(from), nameOf(sign)]))
  }
  pdf.ink(look.ink)
  const others = [...edge].map(([y, list]) => [y, list.filter((text) => !signsIn(text).length)]).filter(([, list]) => list.length)
  return margin.call(this, pdf, new Map(others), x)
}

const labelOf = (name, n) => {
  const [, before, last] = /^(.*?)([^–]*)$/.exec(name)
  if (!last) return { from: n, style: 'r', start: n + 1 }
  const isDigits = /^\d+$/.test(last)
  const style = isDigits ? 'D' : last === last.toLowerCase() ? 'r' : 'R'
  return { from: n, style: before ? `${style} /P (${before.replace('–', '\\205')})` : style, start: isDigits ? Number(last) : roman(last) }
}

Book.prototype.make = function (how) {
  ours(this).begins = []
  ours(this).lines = []
  done = null
  const made = make.call(this, how)
  if (!ours(this).printed) return made
  const labels = [...Array(made.front).fill(''), ...ours(this).printed.map(together)]
  while (labels.length < made.pages) labels.push('')
  const last = made.pages - 1
  if (made.rtl) labels.reverse()
  made.pdf.labels = labels.map(labelOf)
  done = { labels, reach: short(ours(this).reach ?? 0), begins: ours(this).begins.map(([page, ...where]) => [(made.rtl ? last - page : page) + 1, ...where]) }
  return made
}

const ends = new Map()
const send = self.postMessage.bind(self)
self.postMessage = (message, ...how) => {
  const { map, about: story } = message.done ?? {}
  if (map && done) map.prints = done
  if (story?.kind === 'epub' && asked) story.prints = done ? 1 : 0
  const end = (message.done || message.failed) && ends.get(message.id)
  ends.delete(end && message.id)
  end?.()
  return send(message, ...how)
}

async function prepared(file) {
  const bytes = new Uint8Array(file.bytes)
  try {
    if (free > ROOM) free = 0
    const prints = await printsOf(unzip(bytes), free)
    if (!prints) return file
    prints.labels.forEach((name, k) => names.set(free + k, name))
    free += prints.labels.length
    return { ...file, bytes: repack(bytes, prints.changed) }
  } catch (failure) {
    console.warn('book', failure.message)
    return file
  }
}

const take = self.onmessage
let queue = Promise.resolve()
let quiet = Promise.resolve()
self.onmessage = (event) => {
  const { data } = event
  if (data.pictured) return take(event)
  queue = queue.then(async () => {
    const { withPrints, ...rest } = data
    const file = withPrints && rest.file ? await prepared(rest.file) : rest.file
    await quiet
    asked = withPrints
    let end
    quiet = new Promise((over) => { end = over })
    ends.set(rest.id, end)
    done = null
    take({ data: withPrints ? { ...rest, key: `${rest.key} prints`, file } : rest })
  })
}

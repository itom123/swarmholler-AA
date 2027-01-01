import { Book } from '../js/type/compose.js'
import { LNUM, openFace, SUP } from '../js/type/faces.js'
import { unzip } from '../js/type/markup.js'
import { STYLES } from '../js/type/styles.js'
import '../js/type/worker.js'
import { isChinese, isSimplified, ownWord, ownWords, withGap } from './chinese.js'
import { EDITION, LABEL, manuscript } from './manuscript.js'
import { ALOUD, DROP, highest, OPENING, ROOM, SIGNS, signsIn, SPLIT } from './prints.js'
import { repack } from './repack.js'
import { lend, namesOf, packsIn, sortsFor } from './sorts.js'

const QUIET = [0.34, 0.34, 0.34]
const NUMBER = 0.78
const AWAY = 1
const TICK = 0.14
const HEAD_ROOM = 2.6
const BLANK_HEAD = 0.2
const RIGHTS = { size: 0.94, left: 3, most: 7000 }
const SHORT_PAGE = 600
const SURE = 0.5
const CHANCE = 0.6
const FEW_HEADS = 3
const LOWEST = 2
const FOR_VERSE = 'classic'
const RIGHTS_HEAD = /^(?:copyright(?: page| notice)?|imprint|impressum|colophon)$/i
const SAYS_RIGHTS = /©|\bISBN\b|all rights reserved|first published/i
const CLOSER = [1, 0.93, 0.86, 0.8]
const FEW = 0.34
const NOTE = { space: 0.03, most: 0.9 }
const UNNAMED = /^(?:dedication|epigraph|half[- ]?title(?: page)?|title(?: ?page)?|frontispiece|(?:front |back )?cover(?: ?page)?|widmung|motto|dédicace|épigraphe|dedica|epigrafe)$/i
const NOTES = /^(?:(?:end|foot)?notes|anmerkungen|note|notas)\b/i
const BACK_MATTER = /^(?:(?:end)?notes|index|references|bibliography|works cited|further reading|glossary|abbreviations|anmerkungen|register|literatur(?:verzeichnis)?|bibliographie|bibliografia|note|indice)\b/i
const VALUES = [[100, 'c'], [90, 'xc'], [50, 'l'], [40, 'xl'], [10, 'x'], [9, 'ix'], [5, 'v'], [4, 'iv'], [1, 'i']]

const names = new Map()
const split = new WeakSet()
const tick = { isTick: true }
let free = 0
let done = null
let asked = 0
let extra = null
let sorts = null

const extras = new Map()
const lent = new Map()
for (const style of Object.values(STYLES)) {
  if (style.noteRule === 'none') style.noteRule = 'full'
  if (style.title?.left) style.title.subI = 1
}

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

const LETTERS = /[\p{L}\p{N}]/gu
const said = (runs) => (runs ?? []).map(({ t = '' }) => t).join('')
const flat = (text) => text.toLowerCase().normalize('NFD').replace(/[^\p{L}\p{N}]+/gu, '')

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
    if (block.k === 'img') block.isDropped = !!block.alt?.includes(DROP)
    if (!block.runs) continue
    if (block.k !== 'p') {
      const own = []
      block.isDropped = said(block.runs).includes(DROP)
      block.splits = said(block.runs).replace(SIGNS, (sign) => (sign.includes(SPLIT) ? '\u0000' : '')).split('\u0000')[0].match(LETTERS)?.length ?? 0
      if (!said(block.runs).includes(SPLIT)) block.splits = 0
      block.runs = without(block.runs, own)
      block.begins = signsOf(own)
      held.push(...own)
      continue
    }
    block.isDropped = said(block.runs).includes(DROP)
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

const { arrange, contentsPages, fillPage, footFolio, front, items, make, margin, numeral, one, opening, page, printOpening, printRows, putLine, putWords, runningHead, tracked } = Book.prototype
const isOurs = (item) => item.margin && signsIn(item.margin).length > 0

const isNew = (book) => ours(book).edition === EDITION
const widthOf = (book, text) => book.type.width(text, SUP | LNUM) + NOTE.space

Book.prototype.items = function (runs, how) {
  const made = items.call(this, runs, how)
  if (!isNew(this)) for (const [k, item] of made.entries()) if (k && isOurs(item) && made[k - 1].s) item.w = TICK
  const { calls } = ours(this)
  if (calls) for (const item of made) if (item.note && !item.mute && calls.has(item.note)) item.w = widthOf(this, calls.get(item.note))
  return made
}

Book.prototype.tracked = function (runs, ...how) {
  return tracked.call(this, ours(this).isSimple ? runs.map((run) => ({ ...run, t: ownWord(run.t) })) : runs, ...how)
}

function cutAfter(runs, count) {
  const parts = [[], []]
  let left = count
  for (const run of runs) {
    if (!left || run.t === undefined) {
      parts[left ? 0 : 1].push(run)
      continue
    }
    let k = 0
    while (k < run.t.length && left) {
      if (/[\p{L}\p{N}]/u.test(run.t[k])) left -= 1
      k += 1
    }
    if (k) parts[0].push({ ...run, t: run.t.slice(0, k) })
    if (k < run.t.length) parts[1].push({ ...run, t: run.t.slice(k) })
  }
  const title = parts[1]
  while (title.length && title[0].t !== undefined) {
    title[0] = { ...title[0], t: title[0].t.replace(/^[\s.:–—-]+/, '') }
    if (title[0].t) break
    title.shift()
  }
  return parts
}

function labelLength(block, numbers) {
  if (block.splits) return block.splits
  const text = said(block.runs).trim()
  const [, label, rest] = /^(.{1,34}?)\s*[:.–—]\s+(.{2,})$/.exec(block.title ?? '') ?? []
  if (label && LABEL.test(label) && flat(label + rest) === flat(text)) return label.match(LETTERS).length
  const number = /^(\d{1,2})[.:]?\s+\p{L}/u.exec(text)?.[1]
  return number && numbers.has(Number(number)) ? number.length : 0
}

function chapterNumbers(blocks) {
  const all = blocks.filter(({ k, open }) => k === 'h' && open).map(({ runs }) => Number(/^(\d{1,2})[.:]?\s+\p{L}/u.exec(said(runs).trim())?.[1])).filter(Boolean)
  const isRow = all.length > 2 && all.every((number, k) => !k || number === all[k - 1] + 1)
  return new Set(isRow ? all : [])
}

function chapters(blocks) {
  const groups = []
  for (const block of blocks) {
    if (block.k === 'h' && block.open || !groups.length) groups.push([])
    groups.at(-1).push(block)
  }
  return groups
}

function titled(group) {
  return group.map((block, k) => {
    const before = group[k - 1]
    const isTitle = block.k === 'p' && before?.k === 'h' && before.title && flat(before.title) !== flat(said(before.runs)) && flat(before.title) === flat(said(before.runs) + said(block.runs))
    return isTitle ? { ...block, k: 'h', lvl: before.lvl, depth: before.depth, toc: before.toc, title: '', open: false, join: true, cls: undefined, align: undefined, begins: signsOf(block.runs), runs: block.runs.filter(({ isPrint }) => !isPrint) } : block
  })
}

const beginsAPage = (block) => block?.begins?.length > 0 || !!block?.runs?.[0]?.isPrint

function sectioned(blocks) {
  const depths = new Map()
  blocks.forEach((block, k) => {
    if (block.k !== 'h' || !block.open || !block.toc) return
    const depth = block.depth ?? 0
    const seen = depths.get(depth) ?? { all: 0, begins: 0 }
    depths.set(depth, { all: seen.all + 1, begins: seen.begins + (beginsAPage(block) || blocks[k + 1]?.k !== 'img' && beginsAPage(blocks[k + 1])) })
  })
  const rate = (depth) => { const { all, begins } = depths.get(depth); return begins / all }
  const levels = [...depths.keys()].sort((a, b) => a - b)
  if (!levels.length || rate(levels[0]) < SURE) return blocks
  const from = levels.slice(1).find((depth) => depths.get(depth).all >= FEW_HEADS && rate(depth) < CHANCE)
  if (from === undefined) return blocks
  return blocks.map((block) => (block.k === 'h' && block.open && block.toc && (block.depth ?? 0) >= from ? { ...block, open: false, lvl: Math.min(LOWEST, (block.depth ?? 0) - from + 1) } : block))
}

function backMatter(head, rest, name) {
  const kept = NOTES.test(name) ? rest.filter((block, k) => block.k !== 'h' || rest[k + 1] && rest[k + 1].k !== 'h') : rest
  return [head, ...kept.map((block) => (block.k === 'h' && block.join ? { ...block, join: false, open: false, lvl: 1, depth: (head.depth ?? 0) + 1, quiet: true } : block))]
}

function withLabel(head, rest, numbers) {
  const length = rest[0]?.k === 'h' && rest[0].join ? 0 : labelLength(head, numbers)
  const [label, title] = length ? cutAfter(head.runs, length) : [[], []]
  if (!said(title).trim()) return [head, ...rest]
  return [{ ...head, runs: label, splits: 0 }, { ...head, runs: title, splits: 0, begins: [], open: false, join: true }, ...rest]
}

function shaped(blocks, rights) {
  const numbers = chapterNumbers(blocks)
  let isBlank = false
  return chapters(blocks).flatMap((whole) => {
    const group = titled(whole.filter(({ isDropped }) => !isDropped))
    const [head, ...rest] = group
    if (group.length < whole.length && group.every(({ k }) => k === 'h')) return []
    if (head.k !== 'h' || !head.open) return group
    const name = said(head.runs).trim()
    const words = rest.map(({ runs }) => said(runs).trim()).filter(Boolean)
    const isRights = RIGHTS_HEAD.test(name)
    const isUnnamed = isRights || UNNAMED.test(name)
    const length = words.join(' ').length
    if (isUnnamed && length < RIGHTS.most && SAYS_RIGHTS.test(words.join('\n'))) {
      rights.push(...words)
      return []
    }
    const wasBlank = isBlank
    isBlank = isUnnamed && length < SHORT_PAGE
    if (isUnnamed) {
      if (!rest.some(({ k }) => k !== 'h')) return []
      return wasBlank && isBlank ? rest : [{ ...head, runs: head.runs.filter(({ n }) => n) }, ...rest]
    }
    return BACK_MATTER.test(name) ? backMatter(head, rest, name) : withLabel(head, rest, numbers)
  })
}

function callsOf(story) {
  const calls = new Map()
  const all = [...story.blocks, ...[...story.notes.values()].flat()].flatMap((block) => [...(block.runs ?? []), ...(block.cap ?? []), ...(block.rows ?? []).flat().flatMap((cell) => cell.runs)]).filter(({ n }) => n)
  for (const { n, was } of all) {
    const label = /\d{1,4}|[*†‡§¶]{1,3}/.exec(was ?? '')?.[0]
    if (label && !calls.has(n)) calls.set(n, label)
  }
  return calls.size && calls.size >= NOTE.most * new Set(all.map(({ n }) => n)).size ? calls : null
}

function creditsOf(more, src) {
  const [title, ...lines] = more?.credits ?? []
  if (!title) return []
  return [{ k: 'h', lvl: 0, depth: 0, open: true, extra: 1, src, runs: [{ t: title, s: 0 }] }, ...lines.map((t) => ({ k: 'p', cls: 'small', flat: 1, extra: 1, src, runs: [{ t, s: 0 }] }))]
}

Book.prototype.arrange = function (story, look) {
  sort(story)
  Object.assign(ours(this), { edition: asked, extra, isSimple: !!story.han && asked === EDITION && isSimplified(story) })
  const made = arrange.call(this, story, look).filter(({ isEmpty }) => !isEmpty)
  if (!isNew(this)) return made
  if (!look.numerals && look.notes !== 'end') {
    const calls = callsOf(story)
    ours(this).calls = calls && { has: (id) => calls.has(id.split('·')[0]), get: (id) => calls.get(id.split('·')[0]) }
  }
  if (!STYLES[look.id]) return made.filter(({ isDropped }) => !isDropped)
  const rights = []
  const shape = shaped(look.id === FOR_VERSE ? made : sectioned(made), rights)
  if (rights.length) ours(this).extra = { subtitle: '', others: [], ...extra, rights: [rights.join('\n'), extra?.rights].filter(Boolean).join('\n\n') }
  return [...shape, ...creditsOf(extra, made.at(-1)?.src ?? 0)]
}

function afterThePicture(book, i) {
  const rows = ours(book).moved ?? []
  const at = rows.findIndex((row) => row.i === i && !book.rowsOf(i).includes(row))
  const next = at < 0 ? null : rows.slice(at + 1).find((row) => book.rowsOf(row.i).includes(row))
  return next ? [next.i, book.rowsOf(next.i).indexOf(next)] : [i + 1, 0]
}

Book.prototype.fillPage = function (i, k, ...how) {
  const [block, row] = k < 0 ? afterThePicture(this, i) : [i, k]
  const made = fillPage.call(this, block, row, ...how)
  if (made.rows[0]?.im || made.rows[1]?.im) ours(this).moved = made.rows
  return made
}

Book.prototype.numeral = function (n) {
  return ours(this).numbers?.(n) ?? numeral.call(this, n)
}

function withNumbers(book, ids, job) {
  const { calls } = ours(book)
  if (!calls) return job()
  ours(book).numbers = (n) => calls.has(ids[n - 1] ?? '') ? calls.get(ids[n - 1]) : undefined
  try { return job() } finally { ours(book).numbers = null }
}

Book.prototype.printRows = function (pdf, p, ...how) {
  const ids = [...new Set(p.foot.filter(({ id, first }) => first && !this.mute(id)).map(({ id }) => id))]
  for (const row of p.rows) for (const id of row.notes ?? []) if (!ids.includes(id) && !this.mute(id)) ids.push(id)
  return withNumbers(this, ids, () => printRows.call(this, pdf, p, ...how))
}

Book.prototype.opening = function (heads) {
  if (isNew(this) && heads.every(({ runs }) => !said(runs).trim())) return { lines: Math.round(this.N * BLANK_HEAD), parts: [], mark: null, notes: [] }
  return opening.call(this, heads)
}

Book.prototype.printOpening = function (pdf, made, ...how) {
  const ids = made.parts.flatMap(({ l }) => l.words.filter(({ note }) => note).map(({ note }) => note))
  let at = 0
  const { calls } = ours(this)
  if (!calls || !ids.length) return printOpening.call(this, pdf, made, ...how)
  ours(this).numbers = () => { const id = ids[at] ?? ids.at(-1); at += 1; return calls.has(id) ? calls.get(id) : undefined }
  try { return printOpening.call(this, pdf, made, ...how) } finally { ours(this).numbers = null }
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
      if (highest(found) !== null) tables.set(row.i, highest(found))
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
  const { extra: more } = ours(this)
  const { story, set } = this
  if (!isNew(this) || !more || !STYLES[this.look.id]) return front.apply(this, how)
  const rights = more.rights ? [`${more.rights}\n`] : story.rights
  this.story = { ...story, rights, subtitle: story.subtitle || more.subtitle, others: story.others?.length ? story.others : more.others }
  this.set = function (runs, about) {
    const text = said(runs)
    if (!more.rights) return set.call(this, runs, about)
    const size = about.size * RIGHTS.size
    const lines = text.trimEnd().split('\n').flatMap((t) => (t ? set.call(this, [{ ...runs[0], t }], { size, width: this.F, center: false, justify: false, hyph: false }).map((line) => ({ ...line, last: true })) : [null]))
    const room = Math.floor((this.N * this.L) / (about.size * 1.28)) - RIGHTS.left
    return lines.length > room ? lines.filter(Boolean) : lines
  }
  try { return front.apply(this, how) } finally {
    delete this.set
    this.story = story
  }
}

Book.prototype.page = function (pdf) {
  if (this.pages && ours(this).printed === undefined) {
    const printed = named(this)
    ours(this).printed = printed.some((names) => names.length) ? printed : null
    ours(this).starts = ours(this).printed && begun(this.story)
  }
  return page.call(this, pdf)
}

function onFewerPages(book, pdf, list, job) {
  const { S, L, N } = book
  const before = pdf.pages.length
  for (const share of CLOSER) {
    Object.assign(book, { S: S * (1 + share) / 2, L: L * share, N: N / share })
    pdf.pages.length = before
    ours(book).rows = []
    job()
    const pages = ours(book).rows.slice(before)
    const isTight = share === CLOSER.at(-1)
    if (pages.length < 2 || pages.at(-1) > FEW * pages[0] || isTight) {
      if (!isTight || pages.length < 2) break
      Object.assign(book, { S, L, N })
      pdf.pages.length = before
      job()
      break
    }
  }
  Object.assign(book, { S, L, N })
}

Book.prototype.contentsPages = function (pdf, list) {
  const { printed, starts } = ours(this)
  const named = isNew(this) && this.story.han ? list.map((line) => ({ ...line, title: withGap(line.title) })) : list
  const shown = printed ? named.map((line, k) => ({ ...line, page: k })) : named
  if (printed) ours(this).listed = list.map(({ i }) => starts.get(i)).map((sign) => (sign === undefined || sign === null ? '' : nameOf(sign)))
  const job = () => contentsPages.call(this, pdf, shown)
  try {
    if (isNew(this) && STYLES[this.look.id]) onFewerPages(this, pdf, shown, job)
    else job()
  } finally { Object.assign(ours(this), { listed: null, rows: null }) }
}

Book.prototype.one = function (text, ...how) {
  const said = ours(this).listed && /^\d+$/.test(text) ? ours(this).listed[text - 1] : text
  return one.call(this, said, ...how) || { words: [], w: 0, size: how[1], gap: 0 }
}

const folioOf = (book, folio) => (ours(book).printed ? '' : folio)

Book.prototype.footFolio = function (pdf, n, folio) {
  return footFolio.call(this, pdf, n, ours(this).isHead ? folio : folioOf(this, folio))
}

Book.prototype.runningHead = function (pdf, n, folio, ...titles) {
  const { headStyle, head } = this.look
  const isBeside = ours(this).printed && titles[n % 2 ? 0 : 1] && head !== 'none' && head !== 'folio' && headStyle.side && !headStyle.foot
  ours(this).aside = isBeside ? HEAD_ROOM * this.S * (n % 2 ? -1 : 1) : 0
  ours(this).isHead = true
  try { return runningHead.call(this, pdf, n, folioOf(this, folio), ...titles) } finally { Object.assign(ours(this), { isHead: false, aside: 0 }) }
}

Book.prototype.putWords = function (pdf, line, x, ...how) {
  const by = ours(this).aside || 0
  ours(this).aside = 0
  return putWords.call(this, pdf, line, x + by, ...how)
}

Book.prototype.putLine = function (pdf, how) {
  const { rows } = ours(this)
  if (rows) rows[pdf.pages.length - 1] = (rows[pdf.pages.length - 1] ?? 0) + 1
  const { items, ln, y } = how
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
  for (const k of inside) items[k] = { w: isNew(this) ? 0 : TICK, im: tick, tall: 0, at: items[k].at, hr: 0 }
  const { W } = this
  const { lines } = ours(this)
  let count = 0
  pdf.image = function (picture, x, ...rest) {
    if (!picture.isTick) return image.call(this, picture, x, ...rest)
    lines?.push({ y, x: x / W, signs: signsIn(kept[count].margin) })
    count += 1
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
  if (sorts && isNew(this)) lend(this.type, sorts, this.look.han0 === 'kai')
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
  if (story?.kind === 'epub' && asked) Object.assign(story, { prints: done ? 1 : 0, ...(asked > 1 && { edition: asked }) })
  const end = (message.done || message.failed) && ends.get(message.id)
  ends.delete(end && message.id)
  end?.()
  return send(message, ...how)
}

const INDEX = new URL('../assets/type/han.txt', import.meta.url)
let packs = null

async function got(name) {
  const answer = await fetch(new URL(name, INDEX))
  if (!answer.ok) throw new Error(`${name} is missing`)
  return answer
}

const openSorts = (name) => openFace(name, async (one) => new Uint8Array(await (await got(`${one}.bin`)).arrayBuffer()))

function packsOnce() {
  packs ??= got('han.txt').then((answer) => answer.text()).then(packsIn)
  packs.catch(() => { packs = null })
  return packs
}

async function sortsOf(archive, { subtitle, others, rights, credits, aside }) {
  const words = [await namesOf(archive), subtitle, ...others, rights, ...credits, aside].join('\n')
  return sortsFor(isChinese(words) ? words + ownWords : words, packsOnce, openSorts).catch(() => null)
}

async function prepared(file, key, edition) {
  const bytes = new Uint8Array(file.bytes)
  try {
    if (free > ROOM) free = 0
    const archive = unzip(bytes)
    const copy = await manuscript(archive, free, edition)
    if (copy && edition === EDITION) lent.set(key, await sortsOf(archive, copy))
    if (!copy?.changed.size) return file
    const { labels, changed, subtitle, others, rights, credits } = copy
    labels?.forEach((name, k) => names.set(free + k, name))
    free += labels?.length ?? 0
    extras.set(key, { subtitle, others, rights, credits })
    return { ...file, bytes: repack(bytes, changed) }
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
    const { edition = 0, ...rest } = data
    const key = edition ? `${rest.key} ${edition}` : rest.key
    const file = edition && rest.file ? await prepared(rest.file, key, edition) : rest.file
    await quiet
    asked = edition
    extra = extras.get(key) ?? null
    sorts = lent.get(key) ?? null
    let end
    quiet = new Promise((over) => { end = over })
    ends.set(rest.id, end)
    done = null
    take({ data: { ...rest, key, file } })
  })
}

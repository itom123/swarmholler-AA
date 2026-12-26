import { firstInside, fromOf, onRight, pagesAt, spreadOf, startOf } from '../js/leaves.js'
import { openBookPdf } from '../js/pdfdoc.js'
import { readPage } from '../js/text.js'

const LETTERS = 24
const MOST_PROBES = 8
const FEW_LINES = 5
const NEXT_TO_IT = [0, 1, -1, 2, -2, 3]
const PATIENCE_MS = 4000
const LIMIT_MS = 12_000

const clamp = (n, low, high) => Math.min(high, Math.max(low, n))
const bare = (text) => text.normalize('NFKC').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '')
const allPages = (book) => book.turned ?? book.pages
const inOrder = (book, n) => (book.rtl ? allPages(book) + 1 - n : n)

export function probesOf(text) {
  const lines = text.split('\n').filter((line) => line.trim())
  const print = bare((lines.length > FEW_LINES ? lines.slice(1, -1) : lines).join(''))
  const room = print.length - LETTERS
  const count = room < 0 ? 0 : Math.min(MOST_PROBES, 1 + Math.floor(room / LETTERS))
  return Array.from({ length: count }, (_, k) => Math.round((k * room) / Math.max(1, count - 1))).map((at) => print.slice(at, at + LETTERS))
}

function* outward(middle, last) {
  for (let k = 0; k < last; k += 1) {
    if (middle + k <= last) yield middle + k
    if (k && middle - k >= 1) yield middle - k
  }
}

export async function pageWith(probes, textOf, expected, last, patience = PATIENCE_MS) {
  const end = performance.now() + patience
  const found = async (page) => {
    const text = bare(await textOf(page))
    return probes.flatMap((probe, k) => (text.includes(probe) ? [k] : []))
  }
  let perhaps = null
  for (const page of outward(expected, last)) {
    if (performance.now() > end) break
    const there = await found(page)
    if (there.length < Math.min(2, probes.length)) {
      if (there.length) perhaps ??= page
      continue
    }
    let [start, first] = [page, there[0]]
    while (first > 0 && start > 1) {
      const earlier = (await found(start - 1))[0]
      if (!(earlier < first)) break
      ;[start, first] = [start - 1, earlier]
    }
    return start
  }
  return perhaps
}

export function pageRead(book) {
  const from = fromOf(book)
  const spread = book.spread ?? 0
  const { left, right } = pagesAt(from, book.pages, spread)
  const both = book.rtl ? right || left : left || right
  return clamp(book.side == null ? both || 1 : 2 * spread + from - 1 + book.side, firstInside(from), book.pages)
}

function spotOn(book, page, alone) {
  const from = fromOf(book)
  const n = clamp(page, firstInside(from), book.pages)
  return { spread: spreadOf(from, n), ...(alone && { side: onRight(from, n) ? 1 : 0 }) }
}

async function search(before, next, page, expected, opening) {
  const opened = await Promise.all(opening)
  const [old, young] = [before, next].map((book, k) => async (at) => (await readPage(opened[k], inOrder(book, at))).str)
  for (const by of NEXT_TO_IT) {
    if (page + by < 1 || page + by > allPages(before)) continue
    const probes = probesOf(await old(page + by))
    if (!probes.length) continue
    const last = allPages(next)
    const found = await pageWith(probes, young, clamp(expected + by, 1, last), last)
    return found && clamp(found - by, 1, last)
  }
  return null
}

const inTime = (job, ms) => new Promise((done, fail) => {
  const timer = setTimeout(done, ms)
  job.then(done, fail).finally(() => clearTimeout(timer))
})

export async function samePlace(before, next, fileOf, limit = LIMIT_MS) {
  if ((before.spread ?? 0) === startOf(before)) return { spread: startOf(next) }
  const page = inOrder(before, pageRead(before))
  const expected = clamp(Math.round(((page - 0.5) / allPages(before)) * allPages(next) + 0.5), 1, allPages(next))
  const opening = [before, next].map(async (book) => openBookPdf(await (await fileOf(book.id)).arrayBuffer(), book))
  const found = await inTime(search(before, next, page, expected, opening), limit).catch((failure) => console.warn('book', failure.message))
  for (const doc of opening) doc.then((one) => one.destroy(), () => {})
  return spotOn(next, inOrder(next, found || expected), before.side != null)
}

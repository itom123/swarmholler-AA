import * as engine from '../js/store.js?engine'
import { ask, packMarks, pageTags, tagOfMarks, unpackMarks } from './account.js'
import * as files from './files.js'
import { change, entryOf, isSettledNow, noted, NOTHING, settleWith, unsettle, write } from './ledger.js'
import { alike, hasStayed, isWhole, mergeBook, mergeMarks, plain, same } from './merge.js'
import { host } from './realm.js'

const SOON_MS = 4000
const LATER_MS = 20_000
const LAST_WORDS = 60_000
const MOST_TRIES = 4
const MOST_MARKS = 8 * 1024 * 1024
const FIRST_PAGES = 3
const CHECK_MS = 1500

const books = new Map()
const places = new Map()
const lines = new Map()
const apart = new Set()
let hand = { isOpen: () => false, isBusy: () => false, save: () => {}, show: () => {}, adopt: null }
let dropFile = files.remove
let timer = 0
let due = Infinity

export const bookOf = (id) => books.get(id)
export const dropFileWith = (job) => { dropFile = job }

export function inHand(made) {
  hand = made
  for (const id of apart) void refresh(id).catch(() => {})
}

const placeIn = (book) => `${book.spread ?? 0} ${book.side ?? ''}`

function keep(book) {
  books.set(book.id, book)
  places.set(book.id, placeIn(book))
  return book
}

export const know = (list) => list.map((book) => (books.has(book.id) && hand.isOpen(book.id) ? books.get(book.id) : keep(book)))

function inLine(id, job) {
  const turn = (lines.get(id) ?? Promise.resolve()).then(job)
  lines.set(id, turn.catch(() => {}))
  return turn
}

function plan(ms) {
  const at = Date.now() + ms
  if (at >= due) return
  clearTimeout(timer)
  due = at
  timer = setTimeout(() => { due = Infinity; void flush() }, ms)
}

const isNews = (id) => !entryOf(id)?.revision || !same(plain(books.get(id)), entryOf(id).book)

function waits(id) {
  const { gone, marked = 0, over = 0 } = entryOf(id) ?? NOTHING
  return !!gone || books.has(id) && (marked > over || isNews(id))
}

function isSettled(id) {
  const { gone, marked } = entryOf(id) ?? NOTHING
  return !gone && !marked && (!books.has(id) || !isNews(id))
}

const everyId = () => new Set([...books.keys(), ...noted()])
const allSettled = () => [...everyId()].every(isSettled)
const fromNothing = (id, patch) => write(id, { ...NOTHING, marked: (entryOf(id)?.marked ?? 0) + 1, ...patch })

export function note(book, marked = false) {
  if (books.has(book.id) && places.get(book.id) !== placeIn(book)) book.placeAt = Date.now()
  keep(book)
  unsettle()
  const { gone, revision, marked: count = 0 } = entryOf(book.id) ?? NOTHING
  if (gone) fromNothing(book.id, { revision })
  else if (marked) change(book.id, { marked: count + 1 })
  plan(marked ? SOON_MS : LATER_MS)
}

export function begin(book) {
  note(book)
  if (!entryOf(book.id)?.revision) change(book.id, { book: plain(book) })
}

export function noteMarks(id) {
  if (books.has(id)) note(books.get(id), true)
}

export function gone(id) {
  const { revision } = entryOf(id) ?? NOTHING
  books.delete(id)
  unsettle()
  write(id, revision ? { revision, gone: Date.now() } : null)
  if (revision) void inLine(id, () => send(id)).catch(() => plan(LATER_MS))
}

async function forget(id) {
  books.delete(id)
  write(id, null)
  await dropFile(id)
  await engine.deleteBook(id)
}

function rewrite(book, next) {
  for (const key of Object.keys(book)) if (!(key in next) && key !== 'id' && key !== 'outline') delete book[key]
  for (const [key, value] of Object.entries(next)) if (!same(book[key], value)) book[key] = value
  return book
}

async function joinMarks(record, before) {
  const { id } = record
  const theirs = await unpackMarks(record.marks)
  hand.save(id)
  const ours = await engine.getMarks(id)
  const joined = mergeMarks(before, ours, theirs)
  let changed = false
  for (const page of new Set([...ours.keys(), ...joined.keys()])) {
    const strokes = joined.get(page) ?? []
    if (same(strokes, ours.get(page) ?? [])) continue
    await engine.putMarks(id, page, strokes)
    changed = true
  }
  const more = tagOfMarks(joined) !== record.marksTag
  change(id, { tag: record.marksTag, pages: pageTags(theirs), wanted: false, ...(more && { marked: Math.max(1, entryOf(id)?.marked ?? 0) }) })
  return changed
}

async function settleRemoval({ id, revision, at }, entry, here) {
  if (!here) {
    write(id, null)
    return false
  }
  const readSince = (entry.marked || isNews(id)) && (here.openedAt ?? 0) > at
  if (!hand.isOpen(id) && !readSince) {
    await forget(id)
    return true
  }
  fromNothing(id, { revision })
  plan(LATER_MS)
  return false
}

async function takeOther(record, entry, here) {
  const { id, revision, book: theirs } = record
  const old = entry.book
  const newer = (theirs.openedAt ?? 0) > (here.openedAt ?? 0)
  const theySet = !old || !alike(old, theirs)
  const weSet = !old || !alike(old, here)
  if (record.marksTag === entry.tag && (!theySet || weSet && !newer)) {
    change(id, { revision, book: theirs, marked: (entry.marked ?? 0) + 1 })
    return { done: true }
  }
  if (!entry.marked && !hand.isOpen(id)) {
    const { text } = here
    await engine.turnBook(keep(rewrite(here, theirs)), await engine.getMarks(id))
    if (text) await dropFile(id)
    change(id, { revision, book: theirs, wanted: record.marksTag !== entry.tag })
    return { done: true, changed: true }
  }
  if (!hand.adopt) {
    apart.add(id)
    return { done: true }
  }
  const stayed = hasStayed(old, here, entry.revision ? 0 : FIRST_PAGES)
  await hand.adopt(id, theirs).catch((failure) => console.warn('book', failure.message))
  const marked = entryOf(id)?.marked ?? 0
  if (!alike(here, theirs) && hand.isOpen(id)) {
    apart.add(id)
    return { done: true }
  }
  if (!alike(here, theirs)) {
    change(id, { revision, book: theirs, marked: Math.max(1, marked) })
    if ('marks' in record) await joinMarks(record, {})
    return { done: true }
  }
  const ours = marked > 1
  if (!ours) change(id, { marked: 0 })
  return { base: stayed ? plain(here) : null, pages: ours ? {} : pageTags(await engine.getMarks(id)) }
}

async function settle(record, before) {
  const { id, revision } = record
  hand.save(id)
  const entry = { ...NOTHING, ...entryOf(id) }
  const here = books.get(id)
  const late = revision === entry.revision && entry.wanted && 'marks' in record
  if (revision === entry.revision && !late || revision < entry.revision && revision >= before) return false
  apart.delete(id)
  if (revision < entry.revision) Object.assign(entry, NOTHING, { marked: (entry.marked ?? 0) + 1 })
  if (entry.gone && !record.removed && record.at <= entry.gone) {
    write(id, { ...entry, revision })
    plan(0)
    return false
  }
  if (record.removed) return settleRemoval(record, entry, here)
  if (!isWhole(record.book)) {
    if (here) fromNothing(id, { revision })
    return false
  }
  if (!here) {
    write(id, { ...NOTHING, revision, book: record.book, wanted: !!record.marksTag })
    await engine.putBook(keep({ ...record.book, id }))
    if (record.marks) await joinMarks(record, {})
    return true
  }
  let { book: base, pages } = entry
  let changed = false
  if (!alike(here, record.book)) {
    const other = await takeOther(record, entry, here)
    if (other.done) return !!other.changed
    ;({ base, pages } = other)
    changed = true
  }
  const place = () => [here.spread ?? 0, here.side ?? null]
  const [then, next] = [place(), mergeBook(base, plain(here), record.book, entry.revision ? 0 : FIRST_PAGES)]
  if (!same(next, plain(here))) {
    await engine.putBook(keep(rewrite(here, next)))
    changed = true
  }
  const news = late || record.marksTag !== entry.tag
  const marked = Math.max(revision < before ? entry.marked : 0, entryOf(id)?.marked ?? 0)
  change(id, { revision, book: record.book, pages, tag: entry.tag, marked, wanted: news })
  const inked = news && 'marks' in record && await joinMarks(record, pages)
  if (waits(id)) plan(LATER_MS)
  if (hand.isOpen(id)) {
    if (changed || inked) void Promise.resolve(hand.show(id, { moved: !same(then, place()), inked })).catch((failure) => console.warn('book', failure.message))
    if (news && !('marks' in record)) void refresh(id).catch(() => {})
  }
  return changed || inked
}

async function look(id) {
  const { revision } = entryOf(id) ?? NOTHING
  if (!revision) return false
  try {
    return await settle(await ask('GET', `/${id}`), revision)
  } catch (failure) {
    if (failure.code === 'no_item' && !hand.isOpen(id)) {
      await forget(id)
      return true
    }
    if (failure.code !== 'not_found') throw failure
    fromNothing(id)
    plan(0)
    return false
  }
}

export const refresh = (id) => inLine(id, () => look(id))

export async function bringMarks(id) {
  if (entryOf(id)?.wanted && books.has(id)) await refresh(id)
}

async function send(id, tries = 0) {
  hand.save(id)
  const entry = { ...NOTHING, ...entryOf(id) }
  if (entry.gone) {
    await ask('DELETE', `/${id}`)
    if (entryOf(id)?.gone) write(id, null)
    return
  }
  if (apart.has(id)) {
    if (hand.isOpen(id) || !hand.adopt) return
    await look(id)
  }
  if (!waits(id)) return
  if (entry.wanted && entry.marked) await look(id)
  const { revision: base, tag, marked = 0, over = 0 } = { ...NOTHING, ...entryOf(id) }
  if (!books.has(id)) return
  const body = { base, book: plain(books.get(id)) }
  const marks = marked > over ? await engine.getMarks(id) : null
  const packed = marks && await packMarks(marks)
  const tooMany = packed?.data?.length > MOST_MARKS
  if (packed && !tooMany && packed.tag !== tag) body.marks = packed.data ? packed : null
  try {
    if (tooMany) throw Object.assign(new Error('There are too many notes for the account.'), { status: 413 })
    const { revision } = await ask('PUT', `/${id}`, body)
    const now = { ...NOTHING, ...entryOf(id) }
    write(id, { ...now, revision, book: body.book, ...(marks && { tag: packed.tag, pages: pageTags(marks), marked: Math.max(0, (now.marked ?? 0) - marked), over: 0 }) })
  } catch (failure) {
    if (failure.status === 413 && (tooMany || 'marks' in body)) {
      if (!over) host.tooMuch()
      change(id, { over: marked })
      return send(id, tries)
    }
    if (failure.code === 'no_item') {
      if (!hand.isOpen(id)) await forget(id)
      return
    }
    if (failure.status !== 409 || !failure.record || tries >= MOST_TRIES) throw failure
    await settle(failure.record, base)
    return send(id, tries + 1)
  }
}

export async function flush() {
  const waiting = [...everyId()].filter(waits)
  const done = await Promise.allSettled(waiting.map((id) => inLine(id, () => send(id))))
  if (done.some(({ status }) => status === 'rejected')) plan(LATER_MS * 3)
  else if (waiting.some(waits)) plan(LATER_MS)
  else if (allSettled() && !isSettledNow()) setTimeout(() => { if (!hand.isBusy()) void settleWith(isAllThere) }, CHECK_MS)
  return allSettled()
}

async function isAllThere() {
  let all = allSettled()
  for (const book of await engine.listBooks()) {
    const { id } = book
    const { marked, tag } = entryOf(id) ?? NOTHING
    if (!books.has(id)) keep(book)
    if (marked || tagOfMarks(await engine.getMarks(id)) === tag) continue
    change(id, { marked: 1 })
    all = false
  }
  if (!all) plan(SOON_MS)
  return all && allSettled()
}

export async function leave() {
  await flush()
  if (await settleWith(isAllThere)) return true
  await flush()
  return settleWith(isAllThere)
}

export function lastWords() {
  for (const [id, book] of books) {
    if (!isNews(id) || apart.has(id)) continue
    const body = { base: entryOf(id)?.revision ?? 0, book: plain(book) }
    if (JSON.stringify(body).length < LAST_WORDS) void ask('PUT', `/${id}`, body, { keepalive: true }).catch(() => {})
  }
}

export async function pull() {
  const before = new Map(noted().map((id) => [id, entryOf(id)?.revision ?? 0]))
  const answer = await ask('GET', '')
  for (const book of await engine.listBooks()) if (!books.has(book.id)) keep(book)
  const there = new Set()
  let changed = false
  for (const record of answer.books) {
    there.add(record.id)
    if (await inLine(record.id, () => settle(record, before.get(record.id) ?? 0))) changed = true
  }
  for (const id of everyId()) {
    if (there.has(id)) continue
    if (!books.has(id)) write(id, null)
    else if (before.get(id)) fromNothing(id)
  }
  plan(allSettled() ? SOON_MS : 0)
  return changed
}

import * as engine from '../js/store.js?engine'
import { ask, packMarks, pageTags, tagOfMarks, unpackMarks } from './account.js'
import * as files from './files.js'
import { isPages, itemOf, otherOf, pagesOf } from './forms.js'
import { browser, change, entryOf, fileOf, isSettledNow, noted, NOTHING, settleWith, unsettle, write } from './ledger.js'
import { alike, baseFor, isWhole, mergeBook, mergeMarks, plain, readAt, same, sameShare, setLike } from './merge.js'
import { host } from './realm.js'

const TURN_MS = 3000
const SOON_MS = 4000
const LATER_MS = 20_000
const LAST_WORDS = 60_000
const MOST_TRIES = 4
const MOST_MARKS = 8 * 1024 * 1024
const FIRST_PAGES = 3
const CHECK_MS = 1500
const NOT_WHOLE = Symbol('without its notes')
const ANY = ''
const NOT_ADDED = new Set(['on_shelf', 'wrong_edition', 'invalid_request'])
const WITH_THE_BOOK = ['title', 'author', 'addedAt', 'paper', 'shelf', 'shelfName', 'section', 'order']

const books = new Map()
const places = new Map()
const lines = new Map()
const locks = new Map()
const turnOf = new Map()
const apart = new Map()
const off = new Map()
const offThere = new Map()
let hand = { isOpen: () => false, isBusy: () => false, save: () => {}, show: () => {}, notes: () => null, rewrite: () => {}, adopt: null }
let dropFile = files.remove
let tellShelf = () => {}
let chosen = null
let crossing = {}
let turn = 0
let timer = 0
let due = Infinity

export const bookOf = (id) => books.get(id)
export const listen = (job) => { tellShelf = job }
export const dropFileWith = (job) => { dropFile = job }

export function inHand(made) {
  hand = made
  for (const id of apart.keys()) void refresh(id).catch(() => {})
}

const placeIn = ({ spread, side }) => `${spread ?? 0} ${side ?? (spread ? 0 : 1)}`
const laidIn = ({ pages, from }) => `${pages} ${from ?? 1}`
const timeFor = (id) => Math.max(Date.now(), (books.get(otherOf(id))?.placeAt ?? 0) + 1)

function keep(book) {
  turnOf.set(book.id, turn += 1)
  books.set(book.id, book)
  places.set(book.id, { place: placeIn(book), laid: laidIn(book) })
  tellShelf()
  return book
}

function hasMoved(book) {
  const known = places.get(book.id)
  return !!known && known.place !== placeIn(book) && known.laid === laidIn(book)
}

const stillHere = (list) => list.filter(({ id }) => books.has(id) || !off.has(id))

export async function know() {
  const since = turn
  const isOurs = ({ id }) => books.has(id) && (hand.isOpen(id) || locks.has(id) || turnOf.get(id) > since)
  return stillHere(await engine.listBooks()).map((book) => (isOurs(book) ? books.get(book.id) : keep(book)))
}

async function knowTheRest() {
  const list = stillHere(await engine.listBooks())
  for (const book of list) if (!books.has(book.id)) keep(book)
  return list
}

function isInUse({ id, placeAt, bookmarks }) {
  const { tag, marked } = entryOf(id) ?? NOTHING
  return !!(placeAt || bookmarks?.length || tag || marked)
}

const nameOf = (id) => itemOf(entryOf(id)?.as ?? entryOf(otherOf(id))?.as ?? id)
const standing = (book) => [hand.isOpen(book.id), book.id === chosen, !entryOf(book.id)?.as, book.placeAt ?? 0, isInUse(book), book.openedAt ?? 0, !isPages(book.id)].map(Number)

function isBefore(one, other) {
  const [ours, theirs] = [standing(one), standing(other)]
  const first = ours.findIndex((value, k) => value !== theirs[k])
  return ours[first] > theirs[first]
}

export function inFront(list) {
  const front = new Map()
  for (const book of list) {
    const name = nameOf(book.id)
    if (!front.has(name) || isBefore(book, front.get(name))) front.set(name, book)
  }
  return list.filter((book) => front.get(nameOf(book.id)) === book)
}

export const onTheShelf = () => inFront([...books.values()])

export const allOf = (id) => [...new Set([id, otherOf(id), ...books.keys()])].filter((other) => nameOf(other) === nameOf(id))

export const formInUse = (id) => inFront([itemOf(id), pagesOf(id)].map(bookOf).filter((book) => book && isInUse(book)))[0]?.id

export async function withForm(id, job) {
  chosen = id
  try { return await job() } finally { chosen = null }
}

export function goOnIn(next, before, spot) {
  for (const key of WITH_THE_BOOK) {
    if (key in before) next[key] = before[key]
    else delete next[key]
  }
  if (next.look && before.look) next.look = { ...before.look, coverMode: next.look.coverMode }
  for (const key of ['side', 'near']) delete next[key]
  Object.assign(keep(Object.assign(next, spot)), { placeAt: timeFor(next.id), openedAt: timeFor(next.id) })
  crossing = { to: next.id, at: next.placeAt, left: before.placeAt }
}

export function wayBack(next, before) {
  if (crossing.to !== before.id || crossing.at !== before.placeAt || crossing.left !== next.placeAt) return null
  const { spread = 0, side } = next
  return { spread, ...(side != null && { side }) }
}

export async function goOnFromOther(id) {
  const [book, other] = [id, otherOf(id)].map(bookOf)
  if (!book || !other || readAt(other) <= readAt(book)) return
  goOnIn(book, other, wayBack(book, other) ?? { spread: sameShare(other, book) })
  note(book)
  await engine.putBook(book)
}

function inLine(id, job) {
  const done = (lines.get(id) ?? Promise.resolve()).then(job)
  lines.set(id, done.catch(() => {}))
  return done
}

export const isTaken = (id) => locks.has(id)
export const moment = () => turn
export const isOffSince = (id, since) => off.get(id) > since

export async function alone(id, job) {
  const before = locks.get(id)
  let free
  const lock = new Promise((done) => { free = done })
  locks.set(id, lock)
  try {
    if (before) await before
    return await job()
  } finally {
    if (locks.get(id) === lock) locks.delete(id)
    free()
  }
}

function plan(ms) {
  const at = Date.now() + ms
  if (at >= due) return
  clearTimeout(timer)
  due = at
  timer = setTimeout(() => { due = Infinity; void flush() }, ms)
}

const knownFrom = ({ revision, book, file, writes = {} }) => ({ revision, book, of: file, by: Object.keys(writes).find((who) => writes[who] === revision) })
const writerOf = (id) => `${browser}.${itemOf(id).slice(0, 8)}`
const recordOf = (id) => entryOf(id)?.of ?? fileOf(id)
const isApart = (id, file) => !!file && !!recordOf(id) && file !== recordOf(id) && !!host.holds?.(recordOf(id))
const addressOf = (id, asked = {}) => {
  const file = recordOf(id || asked.item) ?? (asked.item && recordOf(pagesOf(asked.item)))
  const query = new URLSearchParams({ ...asked, ...(file && { file }) }).toString()
  return `${id && `/${id}`}${query && `?${query}`}`
}
const isLost = ({ revision, by }, { writes = {} }) => !!by && !(writes[by] >= revision)
const isNews = (id) => !entryOf(id)?.revision || !same(plain(books.get(id)), entryOf(id).book)

function isKnownType(id) {
  const { revision, book: sent } = entryOf(id) ?? NOTHING
  return !revision || !!sent && alike(sent, books.get(id))
}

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
const fromNothing = (id, patch) => write(id, { ...NOTHING, as: entryOf(id)?.as, of: entryOf(id)?.of, marked: (entryOf(id)?.marked ?? 0) + 1, markedAt: entryOf(id)?.markedAt, ...patch })
const instead = (id, revision) => fromNothing(id, { revision, tag: ANY })

export function note(book, marked = false) {
  if (books.has(book.id) && hasMoved(book)) book.placeAt = timeFor(book.id)
  keep(book)
  unsettle()
  const { gone, revision, marked: count = 0 } = entryOf(book.id) ?? NOTHING
  if (gone) instead(book.id, revision)
  else if (marked) change(book.id, { marked: count + 1, markedAt: Date.now() })
  plan(marked ? SOON_MS : TURN_MS)
}

export const needsAddition = (id) => !entryOf(id)?.revision

export function begin(book, fromRead = false) {
  const isNew = !books.has(book.id) && !entryOf(book.id)?.revision
  note(book)
  change(book.id, { markedAt: Date.now(), ...(isNew && { book: plain(book), adding: fromRead }) })
}

export function noteMarks(id) {
  if (books.has(id)) note(books.get(id), true)
}

export function gone(id) {
  const { revision, as, of } = entryOf(id) ?? NOTHING
  books.delete(id)
  tellShelf()
  off.set(id, turn += 1)
  unsettle()
  write(id, revision ? { revision, as, of, gone: Date.now() } : null)
  if (revision) void inLine(id, () => send(id)).catch(() => plan(LATER_MS))
}

async function forget(id) {
  if (hand.isOpen(id)) return
  books.delete(id)
  tellShelf()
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
  const ours = hand.notes(id) ?? await engine.getMarks(id)
  const joined = mergeMarks(before, ours, theirs)
  const on = (marks, page) => marks.get(page) ?? []
  const pages = [...new Set([...ours.keys(), ...joined.keys()])].filter((page) => !same(on(joined, page), on(ours, page)))
  const more = tagOfMarks(joined) !== record.marksTag
  const had = pageTags(theirs)
  for (const page of pages) hand.rewrite(id, page, on(joined, page))
  for (const page of pages) await engine.putMarks(id, page, on(joined, page))
  change(id, { tag: record.marksTag, pages: had, wanted: false, ...(more && { marked: Math.max(1, entryOf(id)?.marked ?? 0) }) })
  return pages.length > 0
}

async function settleRemoval({ id, revision, at }, entry, here) {
  if (!here) {
    write(id, null)
    return false
  }
  const stays = (form, { marked, markedAt = 0 }) => books.has(form) && (hand.isOpen(form) || (marked || isNews(form)) && Math.max(markedAt, books.get(form).openedAt ?? 0) >= at)
  if (!stays(id, entry) && !stays(otherOf(id), entryOf(otherOf(id)) ?? NOTHING)) {
    await forget(id)
    return true
  }
  fromNothing(id, { revision })
  plan(LATER_MS)
  return false
}

const showNews = (id, news) => void Promise.resolve(hand.show(id, news)).catch((failure) => console.warn('book', failure.message))

export function readOnFrom(place, book) {
  if (readAt(place) <= readAt(book)) return false
  delete book.side
  delete book.near
  Object.assign(book, { spread: sameShare(place, book), placeAt: place.placeAt })
  return true
}

async function takeOther(record, entry, here, near) {
  const { id, book: theirs } = record
  const old = entry.book
  const newer = (theirs.openedAt ?? 0) > (here.openedAt ?? 0)
  const theySet = !old || !alike(old, theirs)
  const weSet = !old || !alike(old, here)
  if (record.marksTag === entry.tag && (!theySet || weSet && !newer)) {
    change(id, { marked: (entry.marked ?? 0) + 1 })
    return { base: old && setLike(old, here), theirs: setLike(theirs, here) }
  }
  const before = plain(here)
  if (entry.marked || hand.isOpen(id)) await hand.adopt?.(id, theirs).catch((failure) => console.warn('book', failure.message))
  const { marked = 0 } = entryOf(id) ?? NOTHING
  const hasUnsent = entry.marked > 0 || marked > 1
  if (alike(here, theirs)) {
    if (!hasUnsent) change(id, { marked: 0 })
    return { base: baseFor(old, before, plain(here), near), near: 0, pages: hasUnsent ? {} : pageTags(await engine.getMarks(id)) }
  }
  if (hand.isOpen(id) || (entry.marked || marked) && (await engine.getMarks(id)).size) {
    if (hasUnsent) change(id, { marked: Math.max(1, marked) })
    apart.set(id, hand.adopt && !hand.isOpen(id) ? turnOf.get(id) : null)
    return { done: true }
  }
  const isHad = record.marksTag === entry.tag
  if (!isHad && !('marks' in record)) return { done: true, changed: NOT_WHOLE }
  if (here.text || isPages(id)) await dropFile(id)
  const marks = isHad ? await engine.getMarks(id) : await unpackMarks(record.marks)
  if (!books.has(id)) return { done: true }
  const ours = setLike(plain(here), theirs)
  const next = mergeBook(baseFor(old, here, ours, near), ours, theirs)
  await engine.turnBook(keep(rewrite(here, next)), marks)
  change(id, { ...knownFrom(record), tag: record.marksTag, pages: pageTags(marks), marked: tagOfMarks(marks) === record.marksTag ? 0 : marked, wanted: false })
  return { done: true, changed: true }
}

async function settle(record, before) {
  const changed = await alone(record.id, () => join(record, before))
  return changed === NOT_WHOLE ? look(record.id) : changed
}

async function join(record, before) {
  const { id, revision } = record
  hand.save(id)
  const here = books.get(id)
  const known = entryOf(id)
  const entry = { ...NOTHING, ...((here || known?.gone) && known) }
  const late = revision === entry.revision && entry.wanted && 'marks' in record
  if (revision === entry.revision && !late || revision < entry.revision && revision >= before) return false
  apart.delete(id)
  const isBack = revision < entry.revision || isLost(entry, record)
  if (isBack) Object.assign(entry, NOTHING, { marked: (entry.marked ?? 0) + 1 })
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
    write(id, { ...NOTHING, ...knownFrom(record), wanted: !!record.marksTag })
    await engine.putBook(keep({ ...record.book, id }))
    if (record.marks) await joinMarks(record, {})
    return true
  }
  let { book: base, pages } = entry
  let theirs = record.book
  let near = entry.revision ? 0 : FIRST_PAGES
  let changed = false
  if (!alike(here, record.book)) {
    const other = await takeOther(record, entry, here, near)
    if (other.done || !books.has(id)) return other.changed ?? false
    ;({ base, near = near, pages = pages, theirs = theirs } = other)
    changed = true
  }
  if (base && !alike(base, here)) base = baseFor(base, here, here, near)
  const place = () => [here.spread ?? 0, here.side ?? null]
  const [then, next] = [place(), mergeBook(base, plain(here), theirs, near)]
  if (!same(next, plain(here))) {
    await engine.putBook(keep(rewrite(here, next)))
    changed = true
  }
  const news = late || record.marksTag !== entry.tag
  const marked = Math.max(isBack ? entry.marked : 0, entryOf(id)?.marked ?? 0)
  change(id, { ...knownFrom(record), pages, tag: entry.tag, marked, wanted: news })
  const inked = news && 'marks' in record && await joinMarks(record, pages)
  if (waits(id)) plan(LATER_MS)
  if (hand.isOpen(id)) {
    if (changed) showNews(id, { moved: !same(then, place()) })
    if (news && !('marks' in record)) void refresh(id).catch(() => {})
  }
  return changed || inked
}

async function look(id) {
  const { revision } = entryOf(id) ?? NOTHING
  if (!revision) return false
  try {
    return await settle(await ask('GET', addressOf(id)), revision)
  } catch (failure) {
    if (failure.code === 'no_item' && !hand.isOpen(id)) {
      await alone(id, () => forget(id))
      return true
    }
    if (failure.code !== 'not_found') throw failure
    fromNothing(id)
    plan(0)
    return false
  }
}

export const refresh = (id) => inLine(id, () => look(id))

export async function makeRoomFor(id, file) {
  if (!file || recordOf(id) === file) return true
  await pull(itemOf(id))
  if (!isApart(id, file)) return true
  await inLine(id, () => send(id))
  const isGone = await alone(id, async () => {
    if (hand.isOpen(id) || !isSettled(id)) return false
    await forget(id)
    return true
  })
  if (isGone) await pull(itemOf(id)).catch(() => {})
  return isGone
}

export async function bringMarks(id) {
  if ((entryOf(id)?.wanted || apart.has(id)) && books.has(id)) await refresh(id)
}

async function copyOf(id) {
  hand.save(id)
  const since = turn
  const { revision: base, tag, marked = 0, over = 0 } = { ...NOTHING, ...entryOf(id) }
  const isReady = books.has(id) && (marked > over || !over || isKnownType(id))
  const book = isReady && plain(books.get(id))
  return { since, base, tag, marked, over, book, marks: marked > over ? await engine.getMarks(id) : null }
}

const additionOf = (id) => (entryOf(id)?.adding ? { adding: true } : {})

async function send(id, tries = 0) {
  hand.save(id)
  const entry = { ...NOTHING, ...entryOf(id) }
  if (entry.gone) {
    await ask('DELETE', addressOf(id, { since: Date.now() - entry.gone }))
    offThere.set(id, turn += 1)
    if (entryOf(id)?.gone) write(id, null)
    return
  }
  if (apart.has(id)) {
    if (hand.isOpen(id) || !hand.adopt || apart.get(id) === turnOf.get(id)) return
    await look(id)
  }
  if (!waits(id)) return
  if (entry.wanted && entry.marked) await look(id)
  const { since, base, tag, marked, over, book, marks } = await alone(id, () => copyOf(id))
  if (!book) return
  const body = { base, book, by: writerOf(id), ...additionOf(id) }
  const packed = marks && await packMarks(marks)
  const tooMany = packed?.data?.length > MOST_MARKS
  if (packed && !tooMany && packed.tag !== tag) body.marks = packed.data ? packed : null
  try {
    if (tooMany) throw Object.assign(new Error('There are too many notes for the account.'), { status: 413 })
    const { id: name = id, revision, file: of } = await ask('PUT', addressOf(id), body)
    const as = name === id ? undefined : name
    if (isOffSince(id, since)) {
      if (books.has(id)) instead(id, revision)
      else write(id, { revision, as, of, gone: Date.now() })
      return send(id)
    }
    const now = { ...NOTHING, ...entryOf(id) }
    write(id, { ...now, as, of, revision, by: body.by, book: body.book, adding: undefined, ...(marks && { tag: packed.tag, pages: pageTags(marks), marked: Math.max(0, (now.marked ?? 0) - marked), over: 0 }) })
  } catch (failure) {
    if (body.adding && NOT_ADDED.has(failure.code)) {
      change(id, { adding: undefined })
      return send(id, tries)
    }
    if (body.adding && failure.record?.removed && tries < MOST_TRIES) {
      change(id, { revision: failure.record.revision })
      return send(id, tries + 1)
    }
    if (failure.status === 413 && (tooMany || 'marks' in body)) {
      if (!over) host.tooMuch()
      change(id, { over: marked })
      return send(id, tries)
    }
    if (failure.code === 'no_item') return alone(id, () => forget(id))
    if (failure.code === 'not_found' && tries < MOST_TRIES) {
      fromNothing(id)
      return send(id, tries + 1)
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
  for (const { id } of await knowTheRest()) {
    const { marked, tag } = entryOf(id) ?? NOTHING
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
    if (!isNews(id) || apart.has(id) || !isKnownType(id)) continue
    const body = { base: entryOf(id)?.revision ?? 0, book: plain(book), by: writerOf(id), ...additionOf(id) }
    if (JSON.stringify(body).length < LAST_WORDS) void ask('PUT', addressOf(id), body, { keepalive: true }).catch(() => {})
  }
}

const namesakes = (name) => [...everyId()].filter((id) => entryOf(id)?.as === name && (books.has(id) || entryOf(id).gone))

export async function pull(item = null) {
  const isMeant = (id) => !item || itemOf(id) === item
  const before = new Map(noted().filter(isMeant).map((id) => [id, entryOf(id)?.revision ?? 0]))
  const since = turn
  const answer = await ask('GET', item ? addressOf('', { item }) : '')
  await knowTheRest()
  const there = new Set()
  let changed = false
  for (const record of answer.books) {
    if (!item && entryOf(record.id)?.as && !isApart(record.id, record.file)) change(record.id, { as: undefined })
    for (const id of [record.id, ...namesakes(record.id)].filter((id) => !isApart(id, record.file))) {
      there.add(id)
      if (await inLine(id, () => !(offThere.get(id) > since) && settle({ ...record, id }, before.get(id) ?? 0))) changed = true
    }
  }
  for (const id of everyId()) {
    if (there.has(id) || !isMeant(id)) continue
    if (!books.has(id)) write(id, null)
    else if (before.get(id)) fromNothing(id)
  }
  plan(allSettled() ? SOON_MS : 0)
  return changed
}

import * as engine from '../js/store.js?engine'
import * as files from './files.js'
import { host } from './realm.js'

const LEDGER = `library.reading@${host.account}`
const SOON_MS = 4000
const LATER_MS = 20_000
const LAST_WORDS = 60_000
const MOST_TRIES = 4

const books = new Map()
const lines = new Map()
const ledger = readLedger()
let timer = 0
let due = Infinity

function readLedger() {
  try { return JSON.parse(localStorage.getItem(LEDGER)) ?? {} } catch { return {} }
}

function writeLedger() {
  try { localStorage.setItem(LEDGER, JSON.stringify(ledger)) } catch { }
}

const token = () => decodeURIComponent(document.cookie.match(/(?:^|; )babel_csrf=([^;]*)/)?.[1] ?? '')

async function ask(method, path, body, more) {
  const answer = await fetch(`/api/v2/reading${path}`, {
    method,
    cache: 'no-store',
    credentials: 'same-origin',
    headers: { 'X-CSRF-Token': token(), 'X-Library-Account': String(host.account), ...(body && { 'Content-Type': 'application/json' }) },
    body: body && JSON.stringify(body),
    ...more,
  })
  const data = await answer.json().catch(() => null)
  if (!answer.ok) throw Object.assign(new Error(data?.error?.message ?? `HTTP ${answer.status}`), { status: answer.status, code: data?.error?.code, record: data?.record })
  return data
}

export const bookOf = (id) => books.get(id)
export const allSent = () => !Object.values(ledger).some((entry) => entry.dirty || entry.over)
export const know = (list) => list.forEach((book) => books.set(book.id, book))

export function kept({ id, outline, ...book }) {
  return book
}

export const alike = (a, b) => (a.turned || a.pages) === (b.turned || b.pages) && !!a.text === !!b.text && a.text?.style === b.text?.style
  && JSON.stringify(Object.entries(a.text?.choice ?? {}).sort()) === JSON.stringify(Object.entries(b.text?.choice ?? {}).sort())

function plan(ms) {
  const at = Date.now() + ms
  if (at >= due) return
  clearTimeout(timer)
  due = at
  timer = setTimeout(() => { due = Infinity; void flush() }, ms)
}

export function note(book, marked = false) {
  books.set(book.id, book)
  const entry = (ledger[book.id] ??= { revision: 0, tag: null })
  entry.dirty = true
  if (marked) entry.marked = true
  writeLedger()
  plan(marked ? SOON_MS : LATER_MS)
}

export function noteMarks(id) {
  if (books.has(id)) note(books.get(id), true)
}

function tagOf(text) {
  let a = 0xdeadbeef
  let b = 0x41c6ce57
  for (let i = 0; i < text.length; i += 1) {
    const code = text.charCodeAt(i)
    a = Math.imul(a ^ code, 2654435761)
    b = Math.imul(b ^ code, 1597334677)
  }
  a = Math.imul(a ^ (a >>> 16), 2246822507) ^ Math.imul(b ^ (b >>> 13), 3266489909)
  b = Math.imul(b ^ (b >>> 16), 2246822507) ^ Math.imul(a ^ (a >>> 13), 3266489909)
  return `${text.length.toString(36)}-${(4294967296 * (2097151 & b) + (a >>> 0)).toString(36)}`
}

const through = (data, stream) => new Response(new Blob([data]).stream().pipeThrough(stream))

export async function packMarks(marks) {
  const rows = [...marks].filter(([, strokes]) => strokes.length).sort((a, b) => a[0] - b[0])
  if (!rows.length) return { tag: null, data: null }
  const text = JSON.stringify(rows)
  const bytes = new Uint8Array(await through(text, new CompressionStream('gzip')).arrayBuffer())
  let raw = ''
  for (let i = 0; i < bytes.length; i += 0x8000) raw += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
  return { tag: tagOf(text), data: btoa(raw) }
}

export async function unpackMarks(data) {
  if (!data) return new Map()
  return new Map(await through(Uint8Array.from(atob(data), (c) => c.charCodeAt(0)), new DecompressionStream('gzip')).json())
}

async function forget(id) {
  await engine.deleteBook(id)
  books.delete(id)
  delete ledger[id]
  writeLedger()
}

export function gone(id) {
  const known = ledger[id]?.revision
  books.delete(id)
  delete ledger[id]
  writeLedger()
  if (known) void ask('DELETE', `/${id}`).catch(() => {})
}

async function fetchMarks(id) {
  const entry = ledger[id]
  const record = await ask('GET', `/${id}`)
  const theirs = await unpackMarks(record.marks)
  const ours = entry.marked ? await engine.getMarks(id) : new Map()
  await engine.turnBook(books.get(id), new Map([...theirs, ...ours]))
  entry.tag = record.marksTag
  entry.wanted = false
  writeLedger()
}

export async function bringMarks(id) {
  if (ledger[id]?.wanted && books.has(id)) await fetchMarks(id)
}

function rewrite(book, next) {
  for (const key of Object.keys(book)) if (!(key in next)) delete book[key]
  return Object.assign(book, next)
}

export async function settle(record, isOpen = () => false) {
  const { id, revision } = record
  const here = books.get(id)
  const known = ledger[id]
  if (known && revision <= known.revision) return false
  if (record.removed) {
    if (here && !isOpen(id) && (!known?.dirty || record.at > (here.openedAt ?? 0))) await forget(id)
    else if (known) known.revision = revision
    writeLedger()
    return !!here && !books.has(id)
  }
  const theirs = { ...record.book, id, ...(here?.outline && { outline: here.outline }) }
  const same = !here || alike(here, theirs)
  const entry = (ledger[id] ??= { revision: 0, tag: null })
  const clash = !!here && !!entry.dirty
  if (!same && isOpen(id) || clash && !same && here.openedAt > theirs.openedAt) {
    entry.revision = revision
    writeLedger()
    return false
  }
  let next = theirs
  if (clash && same) {
    next = here.openedAt > theirs.openedAt ? { ...here } : theirs
    next.bookmarks = [...new Set([...(here.bookmarks ?? []), ...(theirs.bookmarks ?? [])])].sort((a, b) => a - b)
    if (here.flagNames || theirs.flagNames) next.flagNames = { ...theirs.flagNames, ...here.flagNames }
  }
  entry.revision = revision
  if (record.marksTag !== entry.tag) entry.wanted = true
  if (!same) {
    entry.dirty = entry.marked = false
    if (here.text) await dropFile(id)
  }
  books.set(id, here ? rewrite(here, next) : next)
  await engine.putBook(books.get(id))
  writeLedger()
  return true
}

async function send(id, isOpen, tries = 0) {
  const entry = ledger[id]
  const book = books.get(id)
  if (!entry?.dirty || !book) return
  if (entry.wanted) await fetchMarks(id)
  const marked = entry.marked
  const body = { base: entry.revision, book: kept(book) }
  entry.dirty = entry.marked = false
  try {
    const marks = marked ? await packMarks(await engine.getMarks(id)) : null
    if (marks && marks.tag !== entry.tag) body.marks = marks.data ? marks : null
    const { revision } = await ask('PUT', `/${id}`, body)
    entry.revision = revision
    if (marks) Object.assign(entry, { tag: marks.tag, over: false })
  } catch (failure) {
    if (failure.status === 413 && 'marks' in body) {
      if (!entry.over) host.tooMuch()
      entry.dirty = entry.over = true
      if (tries < MOST_TRIES) return send(id, isOpen, tries + 1)
    }
    entry.dirty = true
    entry.marked ||= marked
    if (failure.code === 'no_item') {
      if (!isOpen(id)) await forget(id)
      return
    }
    if (failure.status !== 409 || !failure.record || tries >= MOST_TRIES) throw failure
    await settle(failure.record, isOpen)
    return send(id, isOpen, tries + 1)
  } finally {
    writeLedger()
  }
}

let openNow = () => false
export const watchOpen = (test) => { openNow = test }

let dropFile = files.remove
export const dropFileWith = (job) => { dropFile = job }

function push(id) {
  const turn = (lines.get(id) ?? Promise.resolve()).then(() => send(id, openNow))
  lines.set(id, turn.catch(() => {}))
  return turn
}

export async function flush() {
  const waiting = Object.keys(ledger).filter((id) => ledger[id].dirty)
  const done = await Promise.allSettled(waiting.map(push))
  if (done.some((one) => one.status === 'rejected')) plan(LATER_MS * 3)
  else if (!allSent()) plan(LATER_MS)
  return allSent()
}

export function lastWords() {
  for (const [id, entry] of Object.entries(ledger)) {
    const book = books.get(id)
    if (!entry.dirty || !book) continue
    const body = { base: entry.revision, book: kept(book) }
    if (JSON.stringify(body).length < LAST_WORDS) void ask('PUT', `/${id}`, body, { keepalive: true }).catch(() => {})
  }
}

export async function pull() {
  const answer = await ask('GET', '')
  know(await engine.listBooks())
  const there = new Set()
  let changed = false
  for (const record of answer.books) {
    there.add(record.id)
    if (await settle(record, openNow)) changed = true
  }
  for (const id of books.keys()) {
    if (there.has(id)) continue
    const entry = (ledger[id] ??= { revision: 0, tag: null })
    entry.dirty = entry.marked = true
  }
  writeLedger()
  if (!allSent()) plan(0)
  return changed
}

export async function refresh(id) {
  if (!ledger[id]?.revision) return false
  const record = await ask('GET', `/${id}`)
  return settle(record, openNow)
}

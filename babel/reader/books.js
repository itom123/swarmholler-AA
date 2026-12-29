import { ICON } from '../js/icons.js'
import { judgeCover } from '../js/cover.js'
import { fromFor, fromOf } from '../js/leaves.js'
import { importFiles } from '../js/library.js'
import { canvasToBlob, openPdf, renderPageToCanvas } from '../js/pdfdoc.js'
import { chooseLook, luminance } from '../js/textures.js'
import { turnAround } from '../js/turned.js'
import { isPages, itemOf, otherOf, pagesOf } from './forms.js'
import { drawable, rehearse } from './graphics.js'
import { ticketOf } from './pdf.js'
import { inEdition } from './numbers.js'
import * as place from './place.js'
import { plain, sameFile, setLike } from './merge.js'
import { asPages, follow, isLooked, isOver, want } from './print.js'
import { editionOf, isLatest } from './printed.js'
import { hold, host, isShown, wait, whenShown } from './realm.js'
import { download, Source } from './source.js'
import * as store from './store.js'

const READ_IN_PIECES = 6e6
const PACE = 1.9
const KEEP_AFTER_MS = 2500
const NEWS_MS = 700
const FRESH_MS = 30_000
const PHASE_MS = 120
const LOOK_MS = 1000
const PRINT = 0.9
const STYLE = 'folio.type.v1'
const GOLD = '#d9ab5f'
const IVORY = '#efebe2'
const COVER_WIDTH = 1024
const SHAPES = [2, 3, 4]
const ACROSS = ['addedAt', 'openedAt', 'paper', 'shelf', 'shelfName', 'section', 'order']

const calm = matchMedia('(prefers-reduced-motion: reduce)')
let app = null
let openBook = null
let shutBook = null
let trip = null
let coming = null
let heardAt = 0
const heardOf = new Map()
const drawn = new Map()
const lines = new Map()
let shelfDrawn = false
let endRehearsal = () => {}
let raise = hold()
const anew = {}

function lower() {
  raise()
  raise = hold()
}

const itemExt = (id) => (isPages(id) ? 'pdf' : host.item(itemOf(id))?.ext)
const nameOf = (item) => (item.name.toLowerCase().endsWith(`.${item.ext}`) ? item.name : `${item.name}.${item.ext}`)

const sizeOf = (page) => { const { width, height } = page.getViewport({ scale: 1 }); return [width, height] }

function bringInPieces(item, since, signal, fromRead = false) {
  const source = new Source({ url: store.addressOf(item.id), size: item.size })
  signal?.addEventListener('abort', () => source.refuse(signal.reason))
  return Promise.race([takeInPieces(item, since, source, fromRead), source.refused])
}

async function takeInPieces(item, since, source, fromRead = false) {
  const doc = await openPdf(ticketOf(item.id, source))
  try {
    const first = await doc.getPage(1)
    const [width, height] = sizeOf(first)
    const shapes = await Promise.all(SHAPES.filter((n) => n <= doc.numPages).map(async (n) => sizeOf(await doc.getPage(n))))
    const [pageW, pageH] = shapes.sort((a, b) => a[0] / a[1] - b[0] / b[1])[shapes.length >> 1] ?? [width, height]
    const cover = await renderPageToCanvas(doc, 1, COVER_WIDTH, Math.round((COVER_WIDTH * height) / width))
    const seen = await judgeCover(cover, null)
    const picture = await canvasToBlob(cover, 'image/jpeg', 0.86)
    cover.width = cover.height = 1
    const book = {
      id: item.id, title: item.title, author: item.author, pages: doc.numPages, aspect: pageW / pageH, pageW, pageH, size: item.size, fileName: nameOf(item),
      addedAt: Date.now(), openedAt: 0, spread: 0, bookmarks: [], outline: [], fingerprint: `${doc.fingerprints?.[0] ?? ''}:${item.size}`,
      look: chooseLook(item.id, item.title, seen), shelf: null, shelfName: null, section: null, ...(seen.text && { cut: 1 }),
    }
    if (fromFor(book) > 1) book.from = fromFor(book)
    if (item.rtl) turnAround(book)
    await store.receive({ id: item.id, since, source, blob: null, file: item.file, fromRead, dress: (made) => dress(made, item) }, () => store.addBook(book, null, picture))
  } finally {
    doc.destroy()
  }
}

function dye(book, item) {
  if (book.look.coverMode === 'image') return
  const dark = luminance(item.cloth) < 0.18
  const accent = luminance(book.look.accent) > 0.3 ? book.look.accent : GOLD
  book.look = { ...book.look, cloth: item.cloth, ink: dark ? IVORY : '#182333', accent: dark ? accent : '#182333' }
}

function dress(book, item) {
  const before = place.bookOf(item.id)
  Object.assign(book, { id: item.id, title: item.title, author: item.author })
  if (before && sameFile(before, book)) {
    for (const key of Object.keys(book)) if (!(key in before) && key !== 'outline') delete book[key]
    return void Object.assign(book, plain(before), { title: item.title, author: item.author })
  }
  const known = before ?? place.bookOf(otherOf(item.id)) ?? {}
  for (const key of ACROSS) if (key in known) book[key] = known[key]
  dye(book, item)
  if (!before) return
  place.readOnFrom(before, book)
  const { bookmarks, flagNames } = setLike(plain(before), book)
  Object.assign(book, bookmarks && { bookmarks }, flagNames && { flagNames })
}

async function inStyle(choice, job) {
  if (!choice) return job()
  const usual = localStorage.getItem(STYLE)
  localStorage.setItem(STYLE, JSON.stringify(choice))
  try { return await job() } finally {
    if (usual === null) localStorage.removeItem(STYLE)
    else localStorage.setItem(STYLE, usual)
  }
}

async function bring(item, since, step, signal, fromRead = false) {
  if (item.ext === 'pdf' && item.size > READ_IN_PIECES) return bringInPieces(item, since, signal, fromRead)
  const load = item.ext === 'pdf' ? 0.9 : 0.6
  const blob = await download(store.addressOf(item.id), item.size, (share) => step(share * load), { signal, ahead: item.ahead })
  const about = { title: item.title, author: item.author, sure: true, rtl: item.rtl }
  const arrival = { id: item.id, since, source: null, blob, file: item.file, fromRead, dress: (book) => dress(book, item) }
  const importIt = () => {
    const { text } = place.bookOf(item.id) ?? {}
    const inTurn = (job) => (text && item.ext === 'epub' && !isLatest({ text }) ? inEdition(editionOf(text), blob, job) : job())
    return inTurn(() => inStyle(text && (text.choice ?? {}), () => importFiles([new File([blob], nameOf(item))], [], (share) => step(Math.min(1, load + (1 - load) * Math.max(0, share))), { about })))
  }
  do {
    const made = await store.receive(arrival, importIt)
    if (made.failed.length) throw Object.assign(new Error('This book cannot be opened here.'), { unreadable: true })
  } while (arrival.isLate)
}

async function renew(form, since, step, signal, fromRead = false) {
  const { id } = form
  try {
    const isRoom = await place.makeRoomFor(id, form.file)
    if (!isRoom && store.isHere(id)) return
    await bring(form, since, step, signal, fromRead)
    drawn.set(id, null)
  } catch (failure) {
    if (signal?.aborted || !store.isHere(id)) throw failure
    console.warn('book', failure.message)
  }
}

export function fetchForm(form, step, signal, fromRead = false) {
  const { id } = form
  const since = place.moment()
  const fetched = (lines.get(id) ?? Promise.resolve()).then(() => {
    signal?.throwIfAborted()
    if (store.isCurrent(id, form)) return undefined
    return place.bookOf(id) ? renew(form, since, step, signal, fromRead) : bring(form, since, step, signal, fromRead)
  })
  lines.set(id, fetched.catch(() => {}))
  return fetched
}

async function lookedAt(item, step, signal, fromRead) {
  const text = fetchForm(item, step, signal, fromRead)
  let late = false
  const looked = want(item.id).then((now) => follow(item.id, now, (state) => late || isLooked(state), { signal }))
  try { return await Promise.race([looked, text.then(() => wait(LOOK_MS), () => looked)]) } finally { late = true }
}

async function formOf(item, { step, printed, waits = () => {}, signal, fromRead }) {
  const inUse = place.formInUse(item.id)
  if (item.ext !== 'epub' || item.asText || (inUse ? !isPages(inUse) : item.designed === false)) return item
  const kept = store.isHere(pagesOf(item.id)) ? { ...item, id: pagesOf(item.id) } : item
  if (kept !== item && store.isCurrent(kept.id, item)) return kept
  const now = await (inUse || item.designed ? want(item.id) : lookedAt(item, step, signal, fromRead)).catch((failure) => { signal?.throwIfAborted(); console.warn('book', failure.message) })
  if (!now) return kept
  const print = await follow(item.id, now, isOver, { say: (share) => { printed(share * PRINT); waits(true) }, signal })
  waits(false)
  return print.state === 'ready' ? asPages(item, print) : kept
}

async function arrive(item, trip, fromRead = false) {
  let begun = 0
  const form = await formOf(item, { ...trip, fromRead, printed: (share) => { begun = PRINT; trip.step(share) } })
  await fetchForm(form, (share) => trip.step(begun + (1 - begun) * share), trip.signal, fromRead)
  return form.id
}

async function keep(id) {
  const source = store.sourceOf(id)
  if (!source || source.blob || source.keeping) return
  source.keeping = true
  try {
    const blob = await source.whole()
    if (store.isHere(id)) await store.keepWhole(id, blob)
  } catch (failure) {
    console.warn('book', failure.message)
  } finally {
    source.keeping = false
  }
}

async function bringUpToDate(id) {
  const book = place.bookOf(id)
  if (itemExt(id) !== 'epub' || !book?.text || isLatest(book) || !app.metas.includes(book)) return false
  await anew.resetText(id, book.text.choice ?? {}).catch((failure) => console.warn('book', failure.message))
  return true
}

async function stand(id) {
  const entry = await putUp(id)
  return await bringUpToDate(id) ? putUp(id) : entry
}

async function putUp(id) {
  void store.getCover(id)
  await place.goOnFromOther(id)
  if (app.metas.some((book) => book.id === id && book === place.bookOf(id))) app.arrange(id)
  else await place.withForm(id, () => app.loadLibrary(id))
  const entry = app.shelf.entries[app.shelf.selected]
  if (entry?.meta.id !== id) throw new Error('The book is not on the shelf.')
  return entry
}

function withoutShelf() {
  const { reader, stage, titles } = app
  Object.defineProperty(stage, 'strength', { configurable: true, set: () => {} })
  stage.mesh.visible = false
  titles.away = 1
  reader.showShelf(false)
}

async function unfold(entry, { alone = false, ...how } = {}) {
  const { reader } = app
  const release = hold()
  try {
    app.timeScale = PACE
    openBook(entry, how)
    const inked = store.marksRead()
    if (alone) withoutShelf()
    if (calm.matches) {
      reader.s = reader.sTarget
      reader.tl = 99
      reader.update(0, app.clock)
    }
    await Promise.all([drawable(app), inked])
    raise()
    endRehearsal()
  } finally {
    release()
  }
}

export const tell = (words) => whenShown(() => app.ui.toast(words || 'The book did not arrive. Try again.', 5000))

export const soon = (job) => Promise.race([job.catch(() => {}), wait(NEWS_MS)])

async function hear(item) {
  if (Date.now() - Math.max(heardAt, heardOf.get(item) ?? 0) < FRESH_MS) return
  await soon(place.pull(item).then(() => { heardOf.set(item, Date.now()) }))
}

export function heard() {
  heardAt = Date.now()
}

async function openWith(item, trip, open) {
  const fromRead = !store.isHere(item.id) && place.needsAddition(item.id)
  const id = await arrive(item, trip, fromRead)
  await soon(place.bringMarks(id))
  const isDone = await place.alone(id, async () => {
    if (!store.isHere(id)) return false
    await open(id)
    return true
  })
  return isDone || openWith(item, trip, open)
}

export async function read(item, trip) {
  const { reader } = app
  const { signal } = trip
  if (reader.isOpen && itemOf(reader.meta.id) === item.id && reader.phase !== 'closing') {
    if (item.at) reader.goToPage(item.at)
    return raise()
  }
  putAway()
  const here = (coming = {})
  try {
    if ([item.id, pagesOf(item.id)].some(store.isHere)) await hear(item.id)
    await openWith(item, trip, async (id) => {
      signal?.throwIfAborted()
      const entry = await stand(id)
      signal?.throwIfAborted()
      await unfold(entry, { alone: true, at: item.at })
    })
  } finally {
    if (coming === here) coming = null
  }
}

async function fetchThenOpen(entry, how) {
  const { title } = entry.meta
  const item = host.item(itemOf(entry.meta.id))
  if (!item || trip) return
  const { signal } = (trip = new AbortController())
  const say = (share) => app.ui.toast(title, 60_000, share)
  const waits = (on) => {
    if (!on) return
    trip.abort()
    app.ui.hideToast()
    host.choose(item.id)
  }
  say(0)
  try {
    await openWith(item, { step: say, waits, signal }, async (id) => {
      app.ui.hideToast()
      if (app.reader.isOpen || !isShown()) return
      const book = await stand(id)
      host.opened(item.id)
      await unfold(book, how)
    })
  } catch (failure) {
    app.ui.hideToast()
    if (!signal.aborted && place.bookOf(entry.meta.id)) tell(failure.unreadable && failure.message)
  } finally {
    trip = null
  }
}

export function putAway() {
  const { reader, stage } = app
  lower()
  if (!reader.isOpen) return
  app.pending = null
  delete stage.strength
  shutBook()
  reader.tl = 99
  reader.update(0, app.clock)
  app.timeScale = 1
}

export async function shelf() {
  if (app.reader.isOpen) {
    app.pending = null
    shutBook()
  }
  coming = null
  if (!shelfDrawn) await drawable(app)
  shelfDrawn = true
  endRehearsal()
  if (coming) return
  raise()
  requestAnimationFrame(() => requestAnimationFrame(() => host.drawn?.()))
}

const labelOf = ({ title, author }) => `${title}\n${author}`

export async function reload(arrange, how) {
  await relabel()
  await arrange(...how)
  for (const book of app.metas) {
    if (drawn.has(book.id) && drawn.get(book.id) !== labelOf(book)) app.shelf.refreshEntry(book)
    drawn.set(book.id, labelOf(book))
  }
}

export async function relabel() {
  let changed = false
  for (const book of await store.listBooks()) {
    const item = host.item(itemOf(book.id))
    if (!item || labelOf(item) === labelOf(book)) continue
    changed = true
    Object.assign(book, { title: item.title, author: item.author })
    await store.putBook(book)
  }
  return changed
}

export async function news() {
  if (!await relabel()) return
  const { reader, ui } = app
  if (!reader.isOpen && !coming && !trip) return app.loadLibrary(app.currentMeta()?.id)
  ui.syncName()
  app.libraryDirty = true
}

async function show(id, { moved }) {
  const { reader } = app
  const isHere = () => reader.isOpen && reader.meta.id === id
  while (isHere() && reader.phase === 'opening') await wait(PHASE_MS)
  if (!isHere() || reader.phase !== 'reading') return
  const { meta } = reader
  if (fromOf(meta) !== reader.d.from || meta.pages !== reader.d.pages) reader.relaid(fromOf(meta), meta.pages)
  reader.syncFlags()
  if (!moved) return
  reader.finger = reader.jumpLanded = null
  reader.syncFinger()
  reader.goToSpread(meta.spread ?? 0, meta.side ?? 0)
}

async function adopt(id, { text, turned }) {
  const { reader } = app
  const { turned: now } = reader.isOpen && reader.meta.id === id ? reader.meta : place.bookOf(id)
  if (text) await anew.resetText(id, { ...text.choice, style: text.style })
  else if (!turned !== !now) await anew.turnBook(id)
}

export async function catchUp() {
  const { reader } = app
  if (reader.isOpen) return void place.refresh(reader.meta.id).catch(() => {})
  if (Date.now() - heardAt < FRESH_MS) return
  heardAt = Date.now()
  if (await place.pull().catch(() => false) && !reader.isOpen) await app.loadLibrary()
}

function linkToLibrary(meta) {
  const pane = document.querySelector('#panel-body [data-pane="book"]')
  if (!pane || !host.item(itemOf(meta.id))) return
  const row = document.createElement('section')
  row.innerHTML = `<button type="button" class="more" data-ours>${ICON.shelf}<span>Show in library</span>${ICON.right}</button>`
  row.firstChild.addEventListener('click', () => host.details(itemOf(meta.id)))
  pane.prepend(row)
}

export function connect(folio) {
  app = folio
  const { reader, ui } = app
  for (const book of app.metas) drawn.set(book.id, labelOf(book))
  openBook = reader.open.bind(reader)
  shutBook = reader.close.bind(reader)
  const isOpen = (id) => reader.isOpen && reader.meta.id === id
  for (const name of ['resetText', 'turnBook']) {
    const run = app[name].bind(app)
    anew[name] = (...how) => run(...how).finally(store.marksRead)
    app[name] = (id, ...how) => place.alone(id, () => anew[name](id, ...how))
  }
  place.inHand({
    isOpen, show, adopt,
    isBusy: () => reader.isOpen,
    save: (id) => { if (isOpen(id)) reader.saveNow() },
    notes: (id) => (isOpen(id) ? reader.ink.marks : null),
    rewrite: (id, page, strokes) => {
      if (!isOpen(id)) return
      reader.ink.marks.set(page, strokes)
      reader.ink.invalidate(page)
    },
  })

  reader.open = (entry, how) => {
    const { id } = entry.meta
    const isReady = reader.held || store.isCurrent(id, host.item(itemOf(id))) && !place.isTaken(id) && entry.meta === place.bookOf(id)
    if (!isReady) return void fetchThenOpen(entry, how)
    host.opened(itemOf(id))
    if (reader.held) return openBook(entry, how)
    return void place.alone(id, () => unfold(entry, how))
  }
  reader.close = () => {
    if (app.pending) shutBook()
    else host.leave()
  }
  ui.onOpened = () => {
    app.timeScale = 1
    delete app.stage.strength
    const { id } = reader.meta
    setTimeout(() => void keep(id), KEEP_AFTER_MS)
  }

  const byId = app.openBookById.bind(app)
  app.openBookById = (id, page) => {
    if (reader.isOpen && reader.meta.id !== id) host.choose(itemOf(id))
    else byId(id, page)
  }

  const told = ui.onOutline?.bind(ui)
  ui.onOutline = (outline) => {
    told?.(outline)
    const { meta } = reader
    if (!outline.length || meta.outline?.length) return
    meta.outline = outline.slice(0, 400)
    void store.putBook(meta)
  }

  const closed = app.onReaderClosed.bind(app)
  app.onReaderClosed = async (entry) => {
    void place.flush()
    await closed(entry)
    if (!reader.isOpen && !app.pending && !coming) host.opened(null)
  }

  const exported = app.exportBook.bind(app)
  app.exportBook = async (meta) => {
    ui.toast('Exporting…', 60_000)
    await keep(meta.id)
    return store.withPlainFiles(() => exported(meta))
  }

  const details = ui.openDetails.bind(ui)
  ui.openDetails = async (meta) => {
    await details(meta)
    if (meta) linkToLibrary(meta)
  }

  void reader.warm()
  endRehearsal = rehearse(app)
}

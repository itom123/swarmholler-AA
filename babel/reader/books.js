import { ICON } from '../js/icons.js'
import { judgeCover } from '../js/cover.js'
import { fromFor, fromOf, leavesOf } from '../js/leaves.js'
import { importFiles } from '../js/library.js'
import { canvasToBlob, openPdf, renderPageToCanvas } from '../js/pdfdoc.js'
import { chooseLook, luminance } from '../js/textures.js'
import { turnAround } from '../js/turned.js'
import { drawable, rehearse } from './graphics.js'
import { ticketOf } from './pdf.js'
import * as place from './place.js'
import { hold, host, isShown, wait } from './realm.js'
import { download, Source } from './source.js'
import * as store from './store.js'

const READ_IN_PIECES = 6e6
const PACE = 1.9
const KEEP_AFTER_MS = 2500
const NEWS_MS = 700
const FRESH_MS = 30_000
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
let line = Promise.resolve()
let shelfDrawn = false
let endRehearsal = () => {}
let raise = hold()

function lower() {
  raise()
  raise = hold()
}

const nameOf = (item) => (item.name.toLowerCase().endsWith(`.${item.ext}`) ? item.name : `${item.name}.${item.ext}`)

const sizeOf = (page) => { const { width, height } = page.getViewport({ scale: 1 }); return [width, height] }

async function bringInPieces(item, before) {
  const source = new Source({ url: store.addressOf(item.id), size: item.size })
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
    await store.receive({ source, blob: null, dress: (made) => dress(made, item, before) }, () => store.addBook(book, null, picture))
  } finally {
    doc.destroy()
  }
}

function dye(book, item) {
  if (book.look.coverMode === 'image') return
  book.look = { ...book.look, cloth: item.cloth, ink: IVORY, accent: luminance(book.look.accent) > 0.3 ? book.look.accent : GOLD }
}

function dress(book, item, before) {
  Object.assign(book, { id: item.id, title: item.title, author: item.author })
  if (!before) return dye(book, item)
  if (place.alike(before, book)) return void Object.assign(book, place.kept(before), { title: item.title, author: item.author })
  for (const key of ACROSS) if (key in before) book[key] = before[key]
  dye(book, item)
  const share = (before.spread ?? 0) / leavesOf(before.pages, fromOf(before))
  if (before.spread) book.spread = Math.round(share * leavesOf(book.pages, fromOf(book)))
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

async function bring(item, step, signal) {
  const before = place.bookOf(item.id)
  if (item.ext === 'pdf' && item.size > READ_IN_PIECES) return bringInPieces(item, before)
  const load = item.ext === 'pdf' ? 0.9 : 0.6
  const blob = await download(store.addressOf(item.id), item.size, (share) => step(share * load), { signal, ahead: item.ahead })
  const about = { title: item.title, author: item.author, sure: true, rtl: item.rtl }
  const made = await inStyle(before?.text?.choice, () => store.receive(
    { source: null, blob, dress: (book) => dress(book, item, before) },
    () => importFiles([new File([blob], nameOf(item))], [], (share) => step(Math.min(1, load + (1 - load) * Math.max(0, share))), { about }),
  ))
  if (made.failed.length) throw Object.assign(new Error('This book cannot be opened here.'), { unreadable: true })
}

function queued(job) {
  const turn = line.then(job)
  line = turn.catch(() => {})
  return turn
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

async function stand(id) {
  if (app.metas.some((book) => book.id === id && book === place.bookOf(id))) app.arrange(id)
  else await app.loadLibrary(id)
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
    if (alone) withoutShelf()
    if (calm.matches) {
      reader.s = reader.sTarget
      reader.tl = 99
      reader.update(0, app.clock)
    }
    await drawable(app)
    raise()
    endRehearsal()
  } finally {
    release()
  }
}

async function news(id) {
  if (Date.now() - heardAt < FRESH_MS) return
  await Promise.race([place.refresh(id).then(() => { heardAt = Date.now() }, () => {}), wait(NEWS_MS)])
}

export function heard() {
  heardAt = Date.now()
}

export async function read(item, { step = () => {}, signal } = {}) {
  const { reader } = app
  if (reader.isOpen && reader.meta.id === item.id && reader.phase !== 'closing') return raise()
  putAway()
  const here = (coming = {})
  try {
    if (store.isHere(item.id)) await news(item.id)
    if (!store.isHere(item.id)) await queued(() => { signal?.throwIfAborted(); return bring(item, step, signal) })
    signal?.throwIfAborted()
    await place.bringMarks(item.id).catch(() => {})
    signal?.throwIfAborted()
    const entry = await stand(item.id)
    signal?.throwIfAborted()
    await unfold(entry, { alone: true })
  } finally {
    if (coming === here) coming = null
  }
}

async function fetchThenOpen(entry, how) {
  const { id, title } = entry.meta
  const item = host.item(id)
  if (!item || trip) return
  trip = new AbortController()
  const say = (share) => app.ui.toast(title, 60_000, share)
  say(0)
  try {
    await queued(() => bring(item, say, trip.signal))
    await place.bringMarks(id).catch(() => {})
    app.ui.hideToast()
    if (app.reader.isOpen || !isShown()) return
    const book = await stand(id)
    host.opened(id)
    await unfold(book, how)
  } catch (failure) {
    app.ui.toast(failure.unreadable ? failure.message : 'The book did not arrive. Try again.', 5000)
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
  requestAnimationFrame(() => requestAnimationFrame(host.drawn))
}

export async function relabel() {
  for (const book of await store.listBooks()) {
    const item = host.item(book.id)
    if (!item || item.title === book.title && item.author === book.author) continue
    Object.assign(book, { title: item.title, author: item.author })
    await store.putBook(book)
  }
}

export async function catchUp() {
  const { reader } = app
  if (!reader.isOpen || reader.phase !== 'reading') return
  const { meta } = reader
  const { spread } = meta
  const flags = String(meta.bookmarks)
  if (!await place.refresh(meta.id).catch(() => false) || !reader.isOpen || reader.meta !== meta) return
  await place.bringMarks(meta.id).then(() => reader.reloadMarks(), () => {})
  if (String(meta.bookmarks) !== flags) reader.syncFlags()
  if (meta.spread !== spread) reader.jumpTo(meta.spread)
}

function linkToLibrary(meta) {
  const pane = document.querySelector('#panel-body [data-pane="book"]')
  if (!pane || !host.item(meta.id)) return
  const row = document.createElement('section')
  row.innerHTML = `<button type="button" class="more" data-ours>${ICON.shelf}<span>Show in library</span>${ICON.right}</button>`
  row.firstChild.addEventListener('click', () => host.details(meta.id))
  pane.prepend(row)
}

export function connect(folio) {
  app = folio
  const { reader, ui } = app
  openBook = reader.open.bind(reader)
  shutBook = reader.close.bind(reader)
  place.watchOpen((id) => reader.isOpen && reader.meta.id === id)
  place.dropFileWith(store.forgetFile)

  reader.open = (entry, how) => {
    if (!store.isHere(entry.meta.id)) return void fetchThenOpen(entry, how)
    host.opened(entry.meta.id)
    if (reader.held) return openBook(entry, how)
    return void unfold(entry, how)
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
    if (reader.isOpen && reader.meta.id !== id) host.choose(id)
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

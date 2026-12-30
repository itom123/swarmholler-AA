import { loadShelves, saveShelves, status } from '../js/arrange.js'
import { fromOf, pagesAt, readTo } from '../js/leaves.js'
import { flagsOf } from '../js/markers.js'
import { Numbers } from '../js/text.js'
import { itemOf } from './forms.js'
import * as place from './place.js'
import { host } from './realm.js'
import { deleteBook } from './store.js'

const SOON_MS = 60
const KEPT = `library.shelf@${host.account}`

let app = null
let timer = 0
let isKnown = false
let told = ''

function pageOf(book) {
  const { left, right } = pagesAt(fromOf(book), book.pages, book.spread ?? 0)
  return (book.side === 1 ? right || left : left || right) || book.pages
}

const COUNTED = /^\d/

function lastOf(names, { pages, rtl }) {
  const inward = (k) => (rtl ? k + 1 : pages - k)
  for (let k = 0; k < pages; k++) if (COUNTED.test(names.name(inward(k)))) return names.name(inward(k))
  return names.name(inward(0))
}

const shareOf = (page, { pages, rtl }) => Math.min(1, Math.max(0, (rtl ? pages - page + 1 : page) / pages))

export function cardOf(book) {
  const names = new Numbers(book)
  const { look = {} } = book
  return {
    id: itemOf(book.id),
    page: names.name(pageOf(book)),
    last: lastOf(names, book),
    share: Math.min(1, readTo(book) / book.pages),
    status: status(book),
    openedAt: book.openedAt ?? 0,
    addedAt: book.addedAt ?? 0,
    aspect: book.aspect ?? null,
    chosenCloth: look.own && look.coverMode !== 'image' ? look.cloth ?? null : null,
    shelf: book.shelf ?? null,
    marks: flagsOf(book).map(({ page, label, name }) => ({ page, label, name, at: shareOf(page, book) })),
  }
}

function tell() {
  timer = 0
  const shelves = (app?.shelves ?? loadShelves()).map(({ id, name }) => ({ id, name }))
  const stock = { books: place.onTheShelf().filter(({ pages }) => pages > 0).map(cardOf), shelves }
  const text = JSON.stringify(stock)
  if (text === told) return
  told = text
  try { localStorage.setItem(KEPT, text) } catch { }
  host.shelf?.(stock)
}

export function tellSoon() {
  if (isKnown) timer ||= setTimeout(tell, SOON_MS)
}

export async function begin(pulled) {
  place.listen(tellSoon)
  await pulled
  await place.know()
  isKnown = true
  tell()
}

const metasOf = (names) => app.metas.filter(({ id }) => names.includes(itemOf(id)))

export async function remove(names) {
  await Promise.all(metasOf(names).map(({ id }) => deleteBook(id)))
  if (app.reader.isOpen) app.libraryDirty = true
  else await app.loadLibrary()
  tellSoon()
}

export async function shelve(names, shelf) {
  for (const meta of metasOf(names)) await app.setBookShelf(meta, shelf)
  tellSoon()
}

export async function arrange(wanted) {
  const known = new Map(app.shelves.map((shelf) => [shelf.id, shelf]))
  const kept = wanted.map(({ id, name }) => {
    if (!known.has(id)) return app.createShelf(name).id
    if (known.get(id).name !== name) app.renameShelf(id, name)
    return id
  })
  for (const id of known.keys()) if (!kept.includes(id)) await app.deleteShelf(id)
  app.shelves.sort((a, b) => kept.indexOf(a.id) - kept.indexOf(b.id))
  saveShelves(app.shelves)
  app.relayout()
  tellSoon()
  return kept
}

export function connect(folio) {
  app = folio
  app.putAside = (books) => Promise.all(books.map(({ id }) => deleteBook(id)))
  tellSoon()
}

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'

const FAKES = {
  '../js/arrange.js': 'export const loadShelves = () => [{ id: "s-0", name: "Kept", more: 1 }]; export const saveShelves = (list) => { w.saved = list.map(({ id }) => id) }; export const status = () => "reading"',
  '../js/leaves.js': `
    export const fromOf = (book) => book.from ?? 1
    export const pagesAt = (from, pages, leaf) => { const left = 2 * leaf + from - 1; const real = (n) => (n >= 1 && n <= pages ? n : null); return { left: real(left), right: real(left + 1) } }
    export const readTo = (book) => 2 * (book.spread ?? 0)`,
  '../js/markers.js': 'export const flagsOf = (book) => (book.bookmarks ?? []).map((leaf) => ({ page: 2 * leaf, label: String(2 * leaf), name: "", more: 1 }))',
  '../js/text.js': 'export class Numbers { constructor(book) { this.book = book } name(n) { return this.book.roman?.[n] ?? String(n) } }',
  './place.js': 'export const listen = (job) => { w.changed = job }; export const know = async () => {}; export const onTheShelf = () => w.books',
  './store.js': 'export const deleteBook = (id) => { w.gone.push(id); return new Promise((done) => { w.finish.push(done) }) }',
  './realm.js': 'export const host = { account: 7, shelf: (stock) => { w.told.push(stock) } }',
}
registerHooks({
  resolve: (specifier, context, next) => (FAKES[specifier] ? { url: `fake:${encodeURIComponent(specifier)}`, shortCircuit: true } : next(specifier, context)),
  load: (url, context, next) => (url.startsWith('fake:') ? { format: 'module', source: FAKES[decodeURIComponent(url.slice(5))], shortCircuit: true } : next(url, context)),
})
const kept = new Map()
globalThis.localStorage = { setItem: (name, value) => { kept.set(name, value) } }
const book = (more = {}) => ({ id: 'a', pages: 100, spread: 20, openedAt: 5, addedAt: 2, aspect: 0.7, look: { coverMode: 'cloth', cloth: '#123456' }, ...more })
globalThis.w = { books: [book()], told: [] }
const ours = await import('./babel/reader/shelf.js')
const settle = () => new Promise((done) => { setTimeout(done, 90) })

test('a card names the page that the reader shows', () => {
  assert.equal(ours.cardOf(book()).page, '40')
  assert.equal(ours.cardOf(book({ side: 1 })).page, '41')
  assert.equal(ours.cardOf(book({ spread: 0 })).page, '1')
  assert.equal(ours.cardOf(book({ spread: 2, roman: { 4: 'iv' } })).page, 'iv')
  assert.equal(ours.cardOf(book({ id: 'a.pages' })).id, 'a')
})

test('the last page of a card is the last one with a number', () => {
  const names = { 98: '96', 99: '(99)', 100: 'Back Cover' }
  assert.equal(ours.cardOf(book({ roman: names })).last, '96')
  assert.equal(ours.cardOf(book({ rtl: true, roman: { 1: 'Back Cover', 2: '240' } })).last, '240')
  assert.equal(ours.cardOf(book({ pages: 3, spread: 0, roman: { 1: 'i', 2: 'ii', 3: 'iii' } })).last, 'iii')
})

test('a card has the progress, the bookmarks and the cloth', () => {
  const { share, last, marks, chosenCloth, shelf } = ours.cardOf(book({ bookmarks: [10, 45] }))
  assert.deepEqual([share, last, chosenCloth, shelf], [0.4, '100', null, null])
  assert.equal(ours.cardOf(book({ look: { own: 1, coverMode: 'cloth', cloth: '#123456' } })).chosenCloth, '#123456')
  assert.deepEqual(marks, [{ page: 20, label: '20', name: '', at: 0.2 }, { page: 90, label: '90', name: '', at: 0.9 }])
  assert.equal(ours.cardOf(book({ look: { coverMode: 'image', cloth: '#123456' } })).chosenCloth, null)
})

test('the page hears of the shelf once the account was asked, and then of each change once', async () => {
  let asked
  const begun = ours.begin(new Promise((done) => { asked = done }))
  w.changed()
  await settle()
  assert.equal(w.told.length, 0)
  asked()
  await begun
  assert.deepEqual(w.told.at(-1).shelves, [{ id: 's-0', name: 'Kept' }])
  assert.equal(kept.get('library.shelf@7'), JSON.stringify(w.told.at(-1)))
  w.changed()
  await settle()
  assert.equal(w.told.length, 1)
  w.books = [book({ spread: 21 })]
  w.changed()
  w.changed()
  await settle()
  assert.deepEqual([w.told.length, w.told.at(-1).books[0].page], [2, '42'])
})

test('shelves are made, renamed, ordered and removed in one go', async () => {
  const did = []
  const app = {
    shelves: [{ id: 's-1', name: 'One' }, { id: 's-2', name: 'Two' }, { id: 's-3', name: 'Three' }],
    metas: [], relayout() {},
    createShelf(name) { const made = { id: 's-9', name }; app.shelves.push(made); did.push(`made ${name}`); return made },
    renameShelf(id, name) { app.shelves.find((shelf) => shelf.id === id).name = name; did.push(`${id} is ${name}`) },
    async deleteShelf(id) { app.shelves = app.shelves.filter((shelf) => shelf.id !== id); did.push(`${id} went`) },
  }
  ours.connect(app)
  assert.deepEqual(await ours.arrange([{ id: 's-3', name: 'Three' }, { name: 'New' }, { id: 's-1', name: 'First' }]), ['s-3', 's-9', 's-1'])
  assert.deepEqual(did, ['made New', 's-1 is First', 's-2 went'])
  assert.deepEqual(w.saved, ['s-3', 's-9', 's-1'])
})

test('a book that is removed in the reader leaves the account, and does not wait in a hidden bin', async () => {
  Object.assign(w, { gone: [], finish: [] })
  const app = { shelves: [], metas: [], putAside() { throw new Error('the bin of the engine') } }
  ours.connect(app)
  const books = [{ id: 'a' }, { id: 'b' }]
  const removed = app.putAside(books)
  assert.deepEqual([w.gone, books], [['a', 'b'], [{ id: 'a' }, { id: 'b' }]])
  w.finish.forEach((done) => done())
  await removed
})

test('several books are marked as removed at once, so a tab that closes then forgets none of them', async () => {
  Object.assign(w, { gone: [], finish: [] })
  let loaded = 0
  ours.connect({ shelves: [], reader: { isOpen: false }, metas: [{ id: 'a' }, { id: 'b.pages' }, { id: 'c' }], loadLibrary: async () => { loaded += 1 } })
  const removed = ours.remove(['a', 'b'])
  assert.deepEqual([w.gone, loaded], [['a', 'b.pages'], 0])
  w.finish.forEach((done) => done())
  await removed
  assert.equal(loaded, 1)
})

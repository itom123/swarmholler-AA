import { test } from 'node:test'
import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'

const FAKES = {
  '../js/arrange.js': 'export const status = () => "reading"',
  '../js/icons.js': 'export const ICON = {}; export const nameIt = (el, name) => { el.name = name }',
  '../js/markers.js': 'export const flagsOf = () => []',
  './place.js': 'export const bookOf = (id) => w.shelf.get(id); export const flush = async () => { w.sent += 1 }',
  './store.js': 'export const putBook = (book) => w.put(structuredClone(book))',
}
registerHooks({
  resolve: (specifier, context, next) => (FAKES[specifier] ? { url: `fake:${encodeURIComponent(specifier)}`, shortCircuit: true } : next(specifier, context)),
  load: (url, context, next) => (url.startsWith('fake:') ? { format: 'module', source: FAKES[decodeURIComponent(url.slice(5))], shortCircuit: true } : next(url, context)),
})
const button = {}
globalThis.document = { getElementById: () => button }
const { connect } = await import('./babel/reader/memorise.js')

function open({ spread = 1, pages = 10, ...more } = {}) {
  const meta = { id: 'a', pages, bookmarks: [], ...more }
  const said = []
  const world = (globalThis.w = { shelf: new Map([['a', meta]]), kept: null, sent: 0, put: async (book) => { world.kept = book } })
  const reader = {
    isOpen: true, meta, drawn: null,
    spreadPages: () => ({ left: 2 * spread <= pages && spread ? 2 * spread : null, right: 2 * spread + 1 <= pages ? 2 * spread + 1 : null }),
    pageHere: () => pages,
    pageName: String,
    syncFlags() { reader.drawn = [...meta.bookmarks] },
    updateBar() {},
    toggleBookmark() {
      const has = meta.bookmarks.includes(spread)
      if (has && meta.flagNames) delete meta.flagNames[spread]
      meta.bookmarks = has ? meta.bookmarks.filter((flag) => flag !== spread) : [...meta.bookmarks, spread]
      reader.syncFlags()
    },
  }
  const ui = { toast: (words) => said.push(words) }
  for (const name of ['fillNotes', 'openDetails', 'openSettings', 'openIndex']) ui[name] = () => {}
  connect({ reader, ui, metas: [meta] })
  return { reader, meta, said, world }
}

test('the flag says what it did, keeps it and sends it to the account', async () => {
  const { reader, said, world } = open()
  assert.equal(button.name, 'Memorise')
  await reader.toggleBookmark()
  assert.deepEqual([said, world.kept.bookmarks, world.sent], [['Pages 2–3 memorised'], [1], 1])
  await reader.toggleBookmark()
  assert.deepEqual([said.at(-1), world.kept.bookmarks, world.sent], ['Pages 2–3 no longer memorised', [], 2])
})

test('the first page, the last page and the empty leaf at the end have a name', async () => {
  for (const [spread, words] of [[0, 'Page 1 memorised'], [5, 'Page 10 memorised'], [6, 'Page 10 memorised']]) {
    const { reader, said } = open({ spread })
    await reader.toggleBookmark()
    assert.deepEqual(said, [words])
  }
})

test('a page that cannot be kept does not look memorised', async () => {
  const { reader, meta, said, world } = open()
  world.put = async () => { throw new Error('no space') }
  await reader.toggleBookmark()
  assert.deepEqual([meta.bookmarks, reader.drawn, world.sent], [[], [], 0])
  assert.deepEqual(said, ['Pages 2–3 could not be memorised. Try again.'])
})

test('a page that cannot be taken off stays, with its name', async () => {
  const { reader, meta, said, world } = open({ bookmarks: [1], flagNames: { 1: 'The proof' } })
  world.put = async () => { throw new Error('no space') }
  await reader.toggleBookmark()
  assert.deepEqual([meta.bookmarks, meta.flagNames], [[1], { 1: 'The proof' }])
  assert.deepEqual(said, ['Pages 2–3 could not be changed. Try again.'])
})

test('a book that left the shelf says that nothing was kept', async () => {
  const { reader, meta, said, world } = open()
  world.shelf.clear()
  await reader.toggleBookmark()
  assert.deepEqual([meta.bookmarks, said], [[], ['Pages 2–3 could not be memorised. Try again.']])
})

test('quick presses never keep a page twice, and only the last one speaks', async () => {
  const { reader, meta, said, world } = open()
  await Promise.all([reader.toggleBookmark(), reader.toggleBookmark(), reader.toggleBookmark()])
  assert.deepEqual([meta.bookmarks, world.kept.bookmarks, said], [[1], [1], ['Pages 2–3 memorised']])
})

test('quick presses that all fail lead back to what was kept before them', async () => {
  const { reader, meta, said, world } = open()
  world.put = async () => { throw new Error('no space') }
  await Promise.all([reader.toggleBookmark(), reader.toggleBookmark()])
  assert.deepEqual([meta.bookmarks, said.length], [[], 1])
})

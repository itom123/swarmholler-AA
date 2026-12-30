import { test } from 'node:test'
import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'

const FAKES = {
  './realm.js': 'export const host = globalThis.library; export const wait = async () => globalThis.library.waited?.()',
  './forms.js': "export const itemOf = (id) => id.split(':')[0]",
}
registerHooks({
  resolve: (specifier, context, next) => (specifier in FAKES ? { url: `fake:${specifier}`, shortCircuit: true } : next(specifier, context)),
  load: (url, context, next) => (url.startsWith('fake:') ? { format: 'module', source: FAKES[url.slice(5)], shortCircuit: true } : next(url, context)),
})
const items = new Map([['real', { cover: { url: '/covers/real', cloth: '#102030' } }], ['pale', { cover: { url: '/covers/pale', cloth: '#f0f0e0' } }], ['none', { cover: null }]])
globalThis.library = { item: (name) => items.get(name) ?? null }
let click = null
globalThis.document = { addEventListener: (_name, job) => { click = job } }
const asked = []
let answers = () => ({ ok: true, blob: async () => 'the picture' })
globalThis.fetch = async (url) => { asked.push(url); return answers(url) }

const { freshen, freshenAll, pictureOf, putOnJackets } = await import('./babel/reader/jacket.js')

function desk() {
  const seen = []
  const build = (name) => (entry) => { seen.push([name, entry.look.coverMode, entry.look.cloth]); return name }
  const shelf = {
    all: new Map(), buildModel: build('buildModel'), ensureCover: build('ensureCover'),
    refreshEntry(meta) {
      const entry = shelf.all.get(meta.id)
      Object.assign(entry, { meta, look: meta.look })
      if (!entry.model) return
      entry.model.spine = meta.look.cloth
      shelf.ensureCover(entry)
    },
  }
  const reader = { isOpen: false, meta: null, boards: [], applyPaper() { reader.boards.push(reader.meta.look.cloth) } }
  const app = { shelf, reader, invalidate() {}, setLook(meta, patch) { meta.look = { ...meta.look, ...patch } } }
  putOnJackets(app)
  const book = (id, look = { coverMode: 'cloth', cloth: '#806040', ink: '#fff', accent: '#ccc' }) => {
    const meta = { id, look }
    const entry = { meta, look: meta.look }
    shelf.all.set(id, entry)
    return entry
  }
  const built = (id, look) => {
    const entry = book(id, look)
    shelf.buildModel(entry)
    entry.model = { spine: entry.look.cloth }
    return entry
  }
  return { app, seen, book, built }
}
const designed = (name, version, cloth) => items.set(name, { cover: { url: `/jackets/${name}?v=${version}`, cloth } })

test('a book with a cover in the library wears it, and nothing that is stored changes', () => {
  const { app, seen, book } = desk()
  const entry = book('real')
  const before = structuredClone(entry.meta)
  assert.equal(app.shelf.buildModel(entry), 'buildModel')
  app.shelf.ensureCover(entry)
  assert.deepEqual(seen, [['buildModel', 'image', '#102030'], ['ensureCover', 'image', '#102030']])
  assert.deepEqual(entry.meta, before)
  assert.deepEqual([entry.look.ink, entry.look.accent], ['#efebe2', '#d9ab5f'])
  const pale = book('pale')
  app.shelf.ensureCover(pale)
  assert.deepEqual([pale.look.ink, pale.look.accent], ['#1f1d1a', '#1d1b19'])
})

test('both forms of a book have the cover, and a book without one keeps its binding', () => {
  const { app, seen, book } = desk()
  for (const id of ['real:pages', 'none', 'strange']) app.shelf.ensureCover(book(id))
  assert.deepEqual(seen.map(([, mode]) => mode), ['image', 'cloth', 'cloth'])
})

test('a binding that the member chose stays, and a choice of the engine is no choice of the member', async () => {
  const { app, seen, book } = desk()
  const chosen = book('real')
  click({ target: { closest: () => ({}) } })
  app.setLook(chosen.meta, { coverMode: 'cloth' })
  chosen.look = chosen.meta.look
  app.shelf.ensureCover(chosen)
  await null
  const judged = book('real')
  app.setLook(judged.meta, { coverMode: 'cloth' })
  judged.look = judged.meta.look
  app.shelf.ensureCover(judged)
  assert.deepEqual(seen.map(([, mode]) => mode), ['cloth', 'image'])
})

test('a missing cover is drawn for each shape, not fetched or written to the book', async () => {
  const { app, book } = desk()
  items.set('bound', { cover: { cloth: '#263967', print: async (shape) => `drawing ${shape}` } })
  const entry = book('bound:pages')
  const before = structuredClone(entry.meta)
  app.shelf.buildModel(entry)
  assert.equal(entry.look.coverMode, 'image')
  assert.equal(entry.look.cloth, '#263967')
  assert.deepEqual(entry.meta, before)
  assert.equal(await pictureOf('bound:pages', { aspect: 0.76 }), 'drawing 0.76')
  assert.equal(await pictureOf('bound', { look: { own: 1 } }), null)
  assert.deepEqual(asked, [])
})

test('a picture is asked for once, and again after a failure', async () => {
  assert.equal(pictureOf('none'), null)
  assert.deepEqual(await Promise.all([pictureOf('real'), pictureOf('real')]), ['the picture', 'the picture'])
  assert.deepEqual(asked, ['/covers/real'])
  answers = () => ({ ok: false })
  assert.equal(await pictureOf('pale'), null)
  await null
  answers = () => ({ ok: true, blob: async () => 'late' })
  assert.equal(await pictureOf('pale'), 'late')
})

test('a new design goes on the cover and the spine of a book that is built, once', async () => {
  const { app, seen, built } = desk()
  items.set('novel', { cover: { cloth: '#263967', print: async () => 'drawing' } })
  const entry = built('novel')
  const { meta } = entry
  const before = structuredClone(meta)
  assert.equal(entry.model.spine, '#263967')
  designed('novel', 1, '#0f3b36')
  await freshenAll(app)
  assert.deepEqual([entry.model.spine, entry.look.cloth, entry.look.coverMode], ['#0f3b36', '#0f3b36', 'image'])
  assert.equal(entry.meta, meta)
  assert.deepEqual(meta, before)
  const drawn = seen.length
  await freshenAll(app)
  assert.equal(seen.length, drawn)
  designed('novel', 2, '#7a1f2b')
  await freshen(app, entry)
  assert.equal(entry.model.spine, '#7a1f2b')
})

test('a book that the engine built before the jackets were there gets its spine too', async () => {
  const { app, book } = desk()
  designed('early', 1, '#0f3b36')
  const entry = book('early')
  entry.model = { spine: entry.look.cloth }
  await freshen(app, entry)
  assert.equal(entry.model.spine, '#0f3b36')
})

test('an open book changes its boards as well, and its record stays', async () => {
  const { app, built } = desk()
  const entry = built('open')
  const { look } = entry.meta
  Object.assign(app.reader, { isOpen: true, meta: entry.meta })
  designed('open', 1, '#0f3b36')
  await freshenAll(app)
  assert.deepEqual(app.reader.boards, ['#0f3b36'])
  assert.equal(entry.meta.look, look)
})

test('a design waits for its picture and for a cover that is still being drawn', async () => {
  const { app, built } = desk()
  const entry = built('slow')
  designed('slow', 1, '#0f3b36')
  answers = () => ({ ok: false })
  await freshen(app, entry)
  assert.equal(entry.model.spine, '#806040')
  answers = () => ({ ok: true, blob: async () => 'the picture' })
  entry.coverState = 'loading'
  library.waited = () => { assert.equal(entry.model.spine, '#806040'); entry.coverState = 'ready' }
  await freshen(app, entry)
  delete library.waited
  assert.deepEqual([entry.coverState, entry.model.spine], ['ready', '#0f3b36'])
})

test('a member who selected the cover gets its spine, and a cloth that a member chose stays', async () => {
  const { app, built } = desk()
  const choice = { own: 1, coverMode: 'image', cloth: '#806040' }
  const looks = { selected: choice, dyed: { ...choice, dyed: 1 }, before: { ...choice, first: '#101010' }, stamped: { ...choice, coverMode: 'cloth' } }
  const entries = Object.entries(looks).map(([name, look]) => built(name, look))
  for (const name of Object.keys(looks)) designed(name, 1, '#0f3b36')
  await freshenAll(app)
  assert.deepEqual(entries.map(({ model }) => model.spine), ['#0f3b36', '#806040', '#806040', '#806040'])
  const [, dyed] = entries
  click({ target: { closest: () => ({}) } })
  app.setLook(dyed.meta, { coverMode: 'image' })
  await freshen(app, dyed)
  assert.equal(dyed.model.spine, '#0f3b36')
  click({ target: { closest: () => ({}) } })
  app.setLook(dyed.meta, { cloth: '#445566' })
  app.shelf.refreshEntry(dyed.meta)
  assert.equal(dyed.model.spine, '#445566')
})

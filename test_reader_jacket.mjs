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
globalThis.window = globalThis
const panel = { scrollTop: 0, querySelector: () => 'tiles', querySelectorAll: () => [] }
globalThis.document = { getElementById: () => panel }
function click(job) {
  globalThis.event = { target: { closest: () => ({}) } }
  try { return job() } finally { delete globalThis.event }
}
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
  const details = []
  const ui = {
    panelMode: null, detailsOf: null, tiles: [],
    openDetails(meta) { Object.assign(ui, { panelMode: 'details', detailsOf: meta.id }); ui.bookLooks(meta, null, () => details.push(['top', meta.look.coverMode, meta.look.cloth])) },
    bookLooks(meta, _body, showCover) { ui.shown = { meta, showCover }; details.push(['looks', meta.look.coverMode, meta.look.cloth]); showCover() },
    cloths(_box, look) { ui.tiles.push(look.cloth) },
    undoable(_sign, _words, undo) { ui.undo = undo },
  }
  const papers = []
  const app = {
    shelf, reader, ui, theme: 'light', walls: [], invalidate() {}, currentMeta: () => reader.meta, setTheme(look) { app.walls.push(look.cloth) },
    setLook(meta, patch) { meta.look = { ...meta.look, ...patch } },
    async setOwnCover(meta) { structuredClone(meta); await null; app.setLook(meta, { coverMode: 'own', cloth: '#112233' }) },
    setBookPaper(meta) { papers.push(structuredClone(meta)) },
    async setMaterialAll(material) {
      for (const entry of shelf.all.values()) { entry.meta.look = { ...entry.meta.look, material }; entry.look = entry.meta.look; entry.model.spine = entry.look.cloth }
      ui.undoable('', '', () => { for (const entry of shelf.all.values()) { entry.look = entry.meta.look; entry.model.spine = entry.look.cloth } })
    },
  }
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
  return { app, seen, book, built, details, papers }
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

test('a binding that the member chose stays, and a choice of the engine is no choice of the member', () => {
  const { app, seen, book } = desk()
  const chosen = book('real')
  click(() => app.setLook(chosen.meta, { coverMode: 'cloth' }))
  chosen.look = chosen.meta.look
  app.shelf.ensureCover(chosen)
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

test('the panel shows the cover of the library and its cloth, and the record stays', () => {
  const { app, built, details, papers } = desk()
  designed('panel', 1, '#0f3b36')
  const { meta } = built('panel')
  const before = structuredClone(meta)
  app.ui.openDetails(meta)
  assert.deepEqual(details, [['looks', 'image', '#0f3b36'], ['top', 'image', '#0f3b36']])
  assert.deepEqual(meta, before)
  const { meta: shown, showCover } = app.ui.shown
  assert.deepEqual([shown.look.coverMode, shown.look.first], ['image', '#0f3b36'])
  showCover()
  assert.deepEqual(details.at(-1), ['top', 'image', '#0f3b36'])
  app.setBookPaper(shown, null)
  assert.deepEqual([papers, meta], [[before], before])
})

test('a design that arrives while the panel is open goes on the panel and the coloured wall', async () => {
  const { app, built, details } = desk()
  const entry = built('watched')
  Object.assign(app.reader, { isOpen: true, meta: entry.meta })
  app.theme = 'color'
  app.ui.openDetails(entry.meta)
  panel.scrollTop = 240
  designed('watched', 1, '#0f3b36')
  await freshenAll(app)
  assert.deepEqual(details.at(-1), ['top', 'image', '#0f3b36'])
  assert.deepEqual([panel.scrollTop, app.walls], [240, ['#0f3b36']])
})

test('what a member selects in the panel is kept, and starts from what the panel shows', async () => {
  const { app, built } = desk()
  designed('selected', 1, '#0f3b36')
  const entry = built('selected')
  const { meta } = entry
  app.ui.openDetails(meta)
  const { meta: shown } = app.ui.shown
  const select = (patch) => { click(() => app.setLook(shown, patch)); app.shelf.refreshEntry(meta); return [entry.look.coverMode, entry.model.spine] }
  assert.deepEqual(select({ coverMode: 'cloth' }), ['cloth', '#0f3b36'])
  assert.deepEqual([meta.look.own, meta.look.first], [1, '#0f3b36'])
  designed('selected', 2, '#7a1f2b')
  await freshenAll(app)
  assert.deepEqual([entry.look.coverMode, entry.model.spine], ['cloth', '#0f3b36'])
  assert.deepEqual(select({ coverMode: 'image' }), ['image', '#7a1f2b'])
  assert.deepEqual([meta.look.own, meta.look.coverMode, app.ui.tiles.at(-1)], [0, 'cloth', '#7a1f2b'])
  assert.deepEqual(select({ cloth: '#445566' }), ['image', '#445566'])
  designed('selected', 3, '#335577')
  await freshenAll(app)
  assert.deepEqual([entry.look.coverMode, entry.model.spine, meta.look.own], ['image', '#445566', 0])
  assert.deepEqual(select({ cloth: '#335577' }), ['image', '#335577'])
  designed('selected', 4, '#998877')
  await freshenAll(app)
  assert.equal(entry.model.spine, '#998877')
})

test('a book that starts with its cover starts there again after the stamped cover', () => {
  const { app, book } = desk()
  const { meta } = book('real', { coverMode: 'image', cloth: '#806040' })
  click(() => app.setLook(meta, { coverMode: 'cloth' }))
  click(() => app.setLook(meta, { coverMode: 'cloth' }))
  click(() => app.setLook(meta, { coverMode: 'image' }))
  assert.deepEqual([meta.look.coverMode, meta.look.own], ['image', 0])
})

test('a picture of the member stays, although it arrives after the click', async () => {
  const { app, built } = desk()
  designed('pictured', 1, '#0f3b36')
  const { meta } = built('pictured')
  app.ui.openDetails(meta)
  await click(() => app.setOwnCover(app.ui.shown.meta, 'file'))
  assert.deepEqual([meta.look.coverMode, meta.look.own, meta.look.cloth], ['own', 1, '#112233'])
})

test('a design replaces the first page that a member selected before there was a cover', async () => {
  const { app, built } = desk()
  items.set('paper', { cover: null })
  const entry = built('paper')
  click(() => app.setLook(entry.meta, { coverMode: 'image' }))
  app.shelf.refreshEntry(entry.meta)
  assert.deepEqual([entry.look.coverMode, entry.meta.look.own], ['image', 1])
  designed('paper', 1, '#0f3b36')
  await freshenAll(app)
  assert.equal(entry.model.spine, '#0f3b36')
})

test('one binding for all books, and its undo, keep the colours of the covers', async () => {
  const { app, built } = desk()
  designed('bindings', 1, '#0f3b36')
  const entry = built('bindings')
  await app.setMaterialAll('leather')
  assert.deepEqual([entry.model.spine, entry.look.material], ['#0f3b36', 'leather'])
  await app.ui.undo()
  assert.equal(entry.model.spine, '#0f3b36')
})

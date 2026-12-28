import { test } from 'node:test'
import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'

const FAKES = {
  './realm.js': 'export const host = globalThis.library',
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

const { pictureOf, putOnJackets } = await import('./babel/reader/jacket.js')

function desk() {
  const seen = []
  const build = (name) => (entry) => { seen.push([name, entry.look.coverMode, entry.look.cloth]); return name }
  const app = { shelf: { buildModel: build('buildModel'), ensureCover: build('ensureCover') }, setLook(meta, patch) { meta.look = { ...meta.look, ...patch } } }
  putOnJackets(app)
  const book = (id, look = { coverMode: 'cloth', cloth: '#806040', ink: '#fff', accent: '#ccc' }) => { const meta = { id, look }; return { meta, look: meta.look } }
  return { app, seen, book }
}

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

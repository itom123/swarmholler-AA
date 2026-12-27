import { test } from 'node:test'
import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'

const FAKES = {
  './store.js': 'export const putBook = async (book) => { w.kept.push(structuredClone(book)) }; export const relayWith = (job) => { w.relay = job }',
  '../js/leaves.js': 'export const fromOf = (book) => book.from ?? 1',
}
registerHooks({
  resolve: (specifier, context, next) => (FAKES[specifier] ? { url: `fake:${encodeURIComponent(specifier)}`, shortCircuit: true } : next(specifier, context)),
  load: (url, context, next) => (url.startsWith('fake:') ? { format: 'module', source: FAKES[decodeURIComponent(url.slice(5))], shortCircuit: true } : next(url, context)),
})
const heard = {}
const listen = (name, job) => { heard[name] = job }
globalThis.document = { hidden: false, addEventListener: listen }
globalThis.window = { addEventListener: listen }
const { connect } = await import('./babel/reader/stay.js')
const { carry, samePage } = await import('./babel/reader/relay.js')

function open({ meta: more = {}, ...now } = {}) {
  const world = (globalThis.w = { kept: [], said: [], relay: null })
  const meta = { id: 'a', spread: 10, ...more }
  const reader = {
    isOpen: true, phase: 'reading', held: null, fan: null, finger: null, jumpLanded: null, solo: false, zoomed: false, side: 0, s: meta.spread, meta,
    get ahead() { return reader.s },
    spreadPages: (leaf) => ({ left: 2 * leaf, right: 2 * leaf + 1 }),
    spot: () => ({ side: 1, u: 0.5, v: 0.25, cm: 40 }),
    syncFinger: () => world.said.push(reader.finger ? 'back to the page' : 'no way back'),
    onSpreadChanged() {
      if (reader.finger && reader.jumpLanded != null && Math.abs(reader.s - reader.jumpLanded) >= 3) world.said.push('Reading on from here')
    },
    ...now,
  }
  connect({ reader })
  const jump = (leaf) => {
    reader.finger ??= { s: reader.s, side: reader.side }
    reader.jumpLanded = reader.s = leaf
    reader.onSpreadChanged()
  }
  const placeKept = () => {
    reader.saveSpread()
    const { spread, side, near } = world.kept.at(-1) ?? {}
    return { spread, ...(side !== undefined && { side }), ...(near && { near }) }
  }
  return { reader, meta, world, jump, placeKept }
}

test('a jump moves the place at once, and the way back stays open', () => {
  const { reader, jump, placeKept } = open()
  jump(40)
  assert.deepEqual([placeKept(), reader.finger], [{ spread: 40 }, { s: 10, side: 0 }])
  reader.s = 10
  assert.deepEqual(placeKept(), { spread: 10 })
})

test('while the leaves are still in the air, the page to come is the place', () => {
  const { reader, placeKept } = open()
  reader.fan = { s1: 25 }
  assert.deepEqual(placeKept(), { spread: 25 })
})

test('reading on after a jump takes the way back away without a word', () => {
  const { reader, world, jump } = open()
  jump(40)
  reader.s = 42
  reader.onSpreadChanged()
  assert.deepEqual([reader.finger !== null, world.said], [true, []])
  reader.s = 43
  reader.onSpreadChanged()
  assert.deepEqual([reader.finger, reader.jumpLanded, world.said], [null, null, ['no way back']])
})

test('a book that is only looked at on a wide screen keeps the side that the phone had', () => {
  const { reader, placeKept } = open({ meta: { side: 1 } })
  assert.deepEqual(placeKept(), { spread: 10, side: 1 })
  reader.s = 11
  assert.deepEqual(placeKept(), { spread: 11 })
})

test('a phone keeps the page that it shows', () => {
  const { reader, placeKept } = open({ solo: true, side: 1 })
  assert.deepEqual(placeKept(), { spread: 10, side: 1 })
  reader.side = 0
  assert.deepEqual(placeKept(), { spread: 10, side: 0 })
})

test('a spot on the page is kept while the reader is close to it, and does not move by a hair', () => {
  const near = { page: 21, u: 0.505, v: 0.251, cm: 40.01 }
  const { reader, placeKept } = open({ zoomed: true, meta: { near } })
  assert.deepEqual(placeKept(), { spread: 10, near })
  reader.spot = () => ({ side: 0, u: 0.123456, v: 0.9, cm: 40 })
  assert.deepEqual(placeKept(), { spread: 10, near: { page: 20, u: 0.1235, v: 0.9, cm: 40 } })
  reader.zoomed = false
  assert.deepEqual(placeKept(), { spread: 10 })
})

test('a book that is closed while it still opens keeps its place', () => {
  for (const now of [{ phase: 'opening', s: 7 }, { held: {}, s: 7 }, { isOpen: false, s: 7 }]) {
    const { reader, meta, world } = open(now)
    reader.saveSpread()
    assert.deepEqual([meta.spread, world.kept], [10, []])
  }
})

test('a tab that is hidden or closed keeps a page that nothing kept yet, and only then', () => {
  for (const leave of [() => { document.hidden = true; heard.visibilitychange(); document.hidden = false }, () => heard.pagehide()]) {
    const { reader, world } = open()
    leave()
    assert.equal(world.kept.length, 0)
    reader.fan = { s1: 30 }
    leave()
    assert.deepEqual(world.kept.map(({ spread }) => spread), [30])
  }
})

const layout = (front, words, perPage) => ({ places: Float32Array.from([...Array.from({ length: front }, () => [-1, 0]), ...Array.from({ length: Math.ceil(words / perPage) }, (_, k) => [Math.floor((k * perPage) / 100), (k * perPage) % 100])].flat()) })
const [wide, tight] = [layout(6, 5000, 40), layout(6, 5000, 55)]

test('another type keeps the words that were read', () => {
  for (const leaf of [3, 4, 20, 60]) {
    const { spread } = carry({ spread: leaf }, wide, tight)
    const back = carry({ spread }, tight, wide).spread
    assert.ok(Math.abs(back - leaf) <= 1, `${leaf} came back as ${back}`)
    assert.ok(spread <= leaf)
  }
})

test('the first pages of a book, which have no words, keep their number', () => {
  for (const leaf of [0, 1, 2, 3]) assert.equal(carry({ spread: leaf }, wide, tight).spread, leaf)
  assert.equal(samePage(wide, layout(2, 5000, 40), 6), 2)
  assert.equal(samePage(wide, layout(0, 5000, 40), 4), 1)
})

test('a phone on the right page stays with the words of that page', () => {
  const { spread, side } = carry({ spread: 20, side: 1 }, wide, tight)
  const page = 2 * spread + side
  const [block, letter] = [wide.places[2 * 40], wide.places[2 * 40 + 1]]
  const at = (n) => tight.places[2 * n - 2] * 100 + tight.places[2 * n - 1]
  assert.ok(at(page) <= block * 100 + letter && at(page + 1) > block * 100 + letter)
})

test('a word that was kept from an earlier type wins, so that trying types does not wander off', () => {
  assert.deepEqual(carry({ spread: 20, at: { 20: [30, 0] } }, wide, tight), carry({ spread: 20, side: undefined, at: { 20: [30, 0] } }, wide, tight))
  assert.equal(carry({ spread: 20, at: { 20: [30, 0] } }, wide, tight).spread, samePage(wide, tight, 1, [30, 0]) >> 1)
})

test('bookmarks and their names go along, also from the first pages', () => {
  const { bookmarks, flagNames } = carry({ spread: 3, bookmarks: [3, 40], flagNames: { 3: 'Begins', 40: 'The proof' } }, wide, tight)
  assert.equal(bookmarks[0], 3)
  assert.equal(bookmarks.length, 2)
  assert.deepEqual(flagNames, { 3: 'Begins', [bookmarks[1]]: 'The proof' })
})

test('the reader puts the place right before the new pages are stored', () => {
  const { meta, world, placeKept } = open({ meta: { spread: 3 } })
  placeKept()
  meta.spread = 0
  world.relay(meta, wide, tight)
  assert.equal(meta.spread, 3)
  const other = { id: 'b', spread: 0 }
  world.relay(other, wide, tight)
  assert.equal(other.spread, 0)
})

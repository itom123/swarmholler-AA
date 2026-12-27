import { test } from 'node:test'
import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'

registerHooks({
  resolve: (specifier, context, next) => (specifier === './store.js' ? { url: 'fake:store', shortCircuit: true } : next(specifier, context)),
  load: (url, context, next) => (url === 'fake:store' ? { format: 'module', source: 'export const putBook = async (book) => { w.kept.push(structuredClone(book)) }', shortCircuit: true } : next(url, context)),
})
const heard = {}
const listen = (name, job) => { heard[name] = job }
globalThis.document = { hidden: false, addEventListener: listen }
globalThis.window = { addEventListener: listen }
const { connect } = await import('./babel/reader/stay.js')

function open({ meta: more = {}, ...now } = {}) {
  const world = (globalThis.w = { kept: [], said: [] })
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

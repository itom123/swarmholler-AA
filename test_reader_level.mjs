import { test } from 'node:test'
import assert from 'node:assert/strict'
import { connect, leavesOnTheLeft } from './babel/reader/level.js'

const book = (tp, leaves) => ({ tp, leaves })
const on = (t) => ({ dir: 1, t })
const back = (t) => ({ dir: -1, t })
const BOOKS = { usual: book(2.1, 94), thin: book(0.93, 22), stiff: book(0.7, 5) }

test('a page that lands or leaves changes nothing at that moment', () => {
  for (const d of Object.values(BOOKS)) {
    assert.equal(leavesOnTheLeft({ s: 3, flights: [], d }), 3)
    assert.equal(leavesOnTheLeft({ s: 3, flights: [on(0)], d }), 3)
    assert.equal(leavesOnTheLeft({ s: 3, flights: [on(1)], d }), leavesOnTheLeft({ s: 4, flights: [], d }))
    assert.equal(leavesOnTheLeft({ s: 3, flights: [back(1)], d }), 3)
    assert.equal(leavesOnTheLeft({ s: 3, flights: [back(0)], d }), leavesOnTheLeft({ s: 2, flights: [], d }))
  }
})

test('the stacks follow the page in steps that nobody sees', () => {
  for (const d of Object.values(BOOKS)) {
    let last = 2
    for (let k = 0; k <= 400; k += 1) {
      const now = leavesOnTheLeft({ s: 2, flights: [on(k / 400)], d })
      assert.ok(now >= last)
      assert.ok((now - last) * (d.tp / d.leaves) <= 0.0041, `${now - last}`)
      last = now
    }
    assert.equal(last, 3)
  }
})

test('several pages in the air count together', () => {
  const d = BOOKS.stiff
  assert.equal(leavesOnTheLeft({ s: 1, flights: [on(1), on(0.5), on(0)], d }), 2.5)
  assert.equal(leavesOnTheLeft({ s: 4, flights: [back(0), back(0.5)], d }), 2.5)
})

test('a page that swings past its place does not push the stacks', () => {
  const d = BOOKS.usual
  assert.equal(leavesOnTheLeft({ s: 0, flights: [on(-0.2)], d }), 0)
  assert.equal(leavesOnTheLeft({ s: 93, flights: [on(1.2)], d }), 94)
})

test('the open book asks for this count', () => {
  const reader = { s: 7, flights: [on(1)], d: BOOKS.usual }
  connect({ reader })
  assert.equal(reader.leftCount(), 8)
  reader.flights = []
  assert.equal(reader.leftCount(), 7)
})

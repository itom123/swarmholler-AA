import { test } from 'node:test'
import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'

const FAKES = {
  '../js/markers.js': 'export const FLAG = { H: 1.2 }',
  './strips.js': 'export const touch = () => { w.touched += 1 }',
}
registerHooks({
  resolve: (specifier, context, next) => (FAKES[specifier] ? { url: `fake:${encodeURIComponent(specifier)}`, shortCircuit: true } : next(specifier, context)),
  load: (url, context, next) => (url.startsWith('fake:') ? { format: 'module', source: FAKES[decodeURIComponent(url.slice(5))], shortCircuit: true } : next(url, context)),
})
globalThis.document = { documentElement: { style: { getPropertyValue: () => '' } } }
globalThis.localStorage = { getItem: () => '1', setItem() {} }
const { connect, intentOf, stopFor, stretched } = await import('./babel/reader/glance.js')

class Pan {
  constructor(x = 0, y = 0) { this.set(x, y) }
  set(x, y) { Object.assign(this, { x, y }) }
}

function open({ side = 1, startDrag = () => false, ...more } = {}) {
  const said = []
  globalThis.w = { touched: 0 }
  const rest = { z: 2, x: side ? 7 : -7, y: 0 }
  const reader = {
    solo: true, zoomed: false, tool: null, fan: null, flights: [], side, rest, halfWidth: 15.4, d: { Wp: 15 }, pan: new Pan(rest.x, 0), panTarget: new Pan(rest.x, 0), pointers: new Map(), gesture: null, holdT: 0,
    worldPerPx: () => 0.04, pageAt: () => ({ x: rest.x, y: 0, w: 380, h: 700, cm: 25 }), pickFlag: () => null, hitPage: () => ({ uvx: 0.8 }),
    pointerDown({ pointerId, clientX: x, clientY: y, timeStamp: t0 }) { reader.pointers.set(pointerId, { x, y, x0: x, y0: y, lx: x, ly: y, t0, lt: t0, vx: 0, vy: 0 }); reader.gesture = { mode: 'pending', far: 8 }; if (reader.startDrag()) said.push('the edge was taken at once') },
    pointerMove() { said.push('as before') },
    pointerUp() { said.push('up as before'); reader.pointers.clear() },
    tap: () => said.push('tap as before'), home() { said.push('home'); reader.panTarget.set(rest.x, rest.y) }, turning() {},
    setTool(tool) { reader.tool = tool }, next: () => said.push('next'), prev: () => said.push('previous'),
    ...more,
  }
  Object.setPrototypeOf(reader, { startDrag })
  connect({ reader, ui: { restChrome() {} }, width: 390, height: 780, invalidate() {}, clearPeek() {} })
  let time = 1000
  const at = (x, y, type) => ({ pointerId: 1, clientX: x, clientY: y, timeStamp: time, type })
  const swipe = ([x, y], [dx, dy], ms) => {
    reader.pointerDown(at(x, y))
    for (let k = 1; k <= 20; k += 1) {
      time += ms / 20
      reader.pointerMove(at(x + (dx * k) / 20, y + (dy * k) / 20))
      reader.pan.set(reader.panTarget.x, reader.panTarget.y)
    }
    time += 5
    reader.pointerUp(at(x + dx, y + dy, 'pointerup'))
  }
  return { reader, said, swipe }
}

test('slow is a look, quick is a turn, and up or down is always a look', () => {
  assert.equal(intentOf({ x: -12, y: 2, ms: 90 }), 'look')
  assert.equal(intentOf({ x: -20, y: 2, ms: 24 }), 'flip')
  assert.equal(intentOf({ x: -20, y: 2, ms: 24, still: 400 }), 'look')
  assert.equal(intentOf({ x: 4, y: 20, ms: 20 }), 'look')
})

test('a slow drag shows the edge and stays there', () => {
  for (const [side, dx] of [[1, -130], [0, 130]]) {
    const { reader, said, swipe } = open({ side })
    swipe([200, 400], [dx, 3], 900)
    assert.equal(reader.isLooking, true)
    assert.ok(side ? reader.panTarget.x > 8 : reader.panTarget.x < -8)
    assert.ok(!said.includes('next') && !said.includes('previous'))
    assert.equal(globalThis.w.touched, 1)
  }
})

test('the page lifts at once only at its rim, so a thumb can look', () => {
  for (const [uvx, isLifted] of [[0.8, false], [0.91, false], [0.96, true]]) {
    const { said, swipe } = open({ hitPage: () => ({ uvx }), startDrag: (...how) => how.length === 0 })
    swipe([330, 400], [-60, 0], 700)
    assert.equal(said.includes('the edge was taken at once'), isLifted)
  }
})

test('a quick swipe is left to the page', () => {
  const { reader, said, swipe } = open()
  swipe([300, 400], [-220, 0], 120)
  assert.equal(reader.isLooking, false)
  assert.ok(said.every((word) => /as before/.test(word)))
})

test('a small drag comes back', () => {
  const { reader, swipe } = open({ pageAt: () => ({ x: 7, y: 0, w: 480, h: 700, cm: 25 }) })
  swipe([200, 400], [-24, 0], 400)
  assert.deepEqual([reader.isLooking, reader.panTarget.x], [false, 7])
})

test('a pull down shows the head of the book, a push up its foot', () => {
  const { reader, swipe } = open({ pageAt: () => ({ x: 7, y: 0, w: 380, h: 800, cm: 25 }) })
  swipe([200, 200], [2, 160], 500)
  assert.ok(reader.isLooking && reader.panTarget.y > 0)
  reader.home()
  swipe([200, 600], [2, -160], 500)
  assert.ok(reader.isLooking && reader.panTarget.y < 0)
})

test('a long slow pull lifts the page', () => {
  const taken = []
  const { reader, swipe } = open({ startDrag: (...how) => { taken.push(how); return how.length > 0 } })
  swipe([350, 400], [-330, 0], 1500)
  assert.equal(taken.filter((how) => how.length).length, 1)
  assert.deepEqual([taken.find((how) => how.length)[0], reader.isLooking], [1, false])
})

test('a drag past a near edge still only looks', () => {
  const { reader, swipe } = open({ startDrag: (...how) => how.length > 0 })
  swipe([330, 400], [-150, 0], 900)
  assert.equal(reader.isLooking, true)
})

test('at the end of the book, a long pull asks for the next page once', () => {
  let asked = 0
  const { reader, swipe } = open({ startDrag: (...how) => { asked += how.length ? 1 : 0; return false } })
  swipe([350, 400], [-330, 0], 1500)
  assert.deepEqual([asked, reader.isLooking], [1, true])
})

test('a second finger at the edge ends the look', () => {
  const { reader, swipe } = open()
  swipe([200, 400], [-130, 0], 900)
  reader.pointers.set(7, {})
  reader.pointerDown({ pointerId: 8, clientX: 200, clientY: 300, timeStamp: 9000 })
  assert.equal(reader.isLooking, false)
})

test('at the edge, a tap beside the strips and a quick swipe back lead to the page', () => {
  const { reader, said, swipe } = open()
  swipe([200, 400], [-130, 0], 900)
  reader.tap(200, 400)
  assert.deepEqual([reader.isLooking, said.includes('home'), said.includes('tap as before')], [false, true, false])
  swipe([200, 400], [-130, 0], 900)
  swipe([150, 400], [180, 0], 120)
  assert.equal(reader.isLooking, false)
})

function holdBeforeTheMoves(reader) {
  const down = reader.pointerDown
  reader.dropped = 0
  reader.dropPicked = () => { reader.dropped += 1 }
  reader.pointerDown = (event) => {
    down(event)
    reader.gesture = { mode: 'pick' }
  }
}

test('on a busy phone, a hold that comes before the moves of the finger does not stop them', () => {
  const { reader, swipe } = open()
  holdBeforeTheMoves(reader)
  swipe([200, 400], [-130, 0], 900)
  assert.deepEqual([reader.isLooking, reader.dropped], [true, 1])
  swipe([120, 400], [140, 0], 140)
  assert.deepEqual([reader.isLooking, reader.dropped, reader.panTarget.x], [false, 2, 7])
})

test('a finger that was held on a word goes on picking words up', () => {
  const { reader, said } = open()
  holdBeforeTheMoves(reader)
  reader.pointerDown({ pointerId: 1, clientX: 200, clientY: 400, timeStamp: 1000 })
  reader.pointerMove({ pointerId: 1, clientX: 160, clientY: 400, timeStamp: 1500 })
  assert.deepEqual([reader.gesture.mode, reader.dropped, reader.isLooking, said.at(-1)], ['pick', 0, false, 'as before'])
})

test('at the edge, a tool leads to the page first', () => {
  const { reader, swipe } = open()
  swipe([200, 400], [-130, 0], 900)
  reader.setTool('pen')
  assert.deepEqual([reader.isLooking, reader.tool, reader.panTarget.x], [false, 'pen', 7])
})

test('at the edge, a tap on a strip is a tap on a strip', () => {
  const { reader, said, swipe } = open()
  swipe([200, 400], [-130, 0], 900)
  reader.pickFlag = () => ({ key: 'film 3 0' })
  reader.tap(300, 400)
  assert.deepEqual([reader.isLooking, said.at(-1)], [true, 'tap as before'])
})

test('with a tool in hand, close to the text, or with both pages, nothing changes', () => {
  for (const how of [{ tool: 'strip' }, { zoomed: true }, { solo: false }, { flights: [{}] }]) {
    const { reader, said, swipe } = open(how)
    swipe([200, 400], [-130, 0], 900)
    assert.ok(!reader.isLooking && said.every((word) => /as before/.test(word)))
  }
})

test('past its end the view gives way, and it stops at the nearest end', () => {
  assert.equal(stretched(5, 0, 10), 5)
  assert.ok(stretched(20, 0, 10) > 10 && stretched(20, 0, 10) < 13)
  assert.deepEqual([stopFor(6, 0, 0, 0, 10), stopFor(2, 0, 0, 0, 10), stopFor(2, 40, 0, 0, 10), stopFor(8, -60, 0, 0, 10)], [10, 0, 10, 0])
})

test('the first strip shows the edge, waits until the view is there, and goes back by itself', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  globalThis.localStorage = { getItem: () => null, setItem() {} }
  const { reader } = open()
  reader.showEdge()
  assert.equal(reader.isLooking, true)
  t.mock.timers.tick(5000)
  assert.equal(reader.isLooking, true)
  reader.pan.set(reader.panTarget.x, reader.panTarget.y)
  for (let k = 0; k < 20; k += 1) t.mock.timers.tick(80)
  assert.equal(reader.isLooking, false)
  globalThis.localStorage = { getItem: () => '1', setItem() {} }
  reader.showEdge()
  assert.equal(reader.isLooking, false)
})

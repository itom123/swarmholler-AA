import { test } from 'node:test'
import assert from 'node:assert/strict'
import { connect as followTheScreen } from './babel/reader/rotate.js'
import { connect as keepPace } from './babel/reader/pace.js'

const UPRIGHT = { innerWidth: 390, innerHeight: 844 }
const LEVEL = { innerWidth: 844, innerHeight: 390 }

class Point {
  constructor(x, y) { this.set(x, y) }
  set(x, y) { Object.assign(this, { x, y }) }
  copy({ x, y }) { this.set(x, y) }
  distanceTo({ x, y }) { return Math.hypot(this.x - x, this.y - y) }
}

function screen(first = UPRIGHT) {
  const edges = { '--safe-top': '59px', '--safe-bottom': '34px', '--safe-left': '0px', '--safe-right': '0px' }
  const kept = {}
  globalThis.window = { ...first, devicePixelRatio: 3, parent: { document: { documentElement: {} } } }
  globalThis.getComputedStyle = () => ({ getPropertyValue: (name) => edges[name] ?? '' })
  globalThis.document = { documentElement: { style: { setProperty: (name, value) => { kept[name] = value }, getPropertyValue: (name) => kept[name] ?? '' } } }
  return { edges, kept, turn: (to) => Object.assign(window, to) }
}

function readerApp() {
  const said = { resized: [], asked: [], ratios: [], posed: [], spots: [], drawn: 0, measured: [] }
  let ratio = 2
  const isWide = () => window.innerWidth > window.innerHeight
  const app = {
    isTouch: true, clock: 5, ui: { placePicked() {} }, invalidate() {},
    renderer: { getPixelRatio: () => ratio, setPixelRatio: (next) => { ratio = next; said.ratios.push(next) } },
    draw() { said.drawn += 1; said.ratio = ratio },
    resize() {
      said.resized.push(document.documentElement.style.getPropertyValue('--safe-top'))
      ratio = 2
      if (!app.reader.zoomed) {
        app.reader.zoomTarget = isWide() ? 1 : 2.4
        app.reader.panTarget.set(isWide() ? 0 : 3, 0)
      }
      app.reader.prefetchSpread(app.reader.s, 1)
    },
    reader: {
      active: true, phase: 'reading', s: 10, visit: {}, tool: null, flights: [], fan: null, nearing: false, zoomed: false,
      zoom: 2.4, zoomTarget: 2.4, pan: new Point(3, 0), panTarget: new Point(3, 0), zoomV: { v: 4 }, panVX: { v: 4 }, panVY: { v: 4 }, poses: { c: {} },
      prefetchSpread: (...how) => said.asked.push(how),
      readPose: (out) => Object.assign(out, { width: window.innerWidth }),
      applyPose: ({ width }) => said.posed.push(width),
      spot: () => ({ at: window.innerWidth }),
      toSpot(...how) { said.spots.push(how); this.zoomTarget = 3 },
      computeTexHeight: () => said.measured.push(ratio),
    },
  }
  return { app, said }
}

test('a book is at rest in its new place in the same moment as the screen turns', (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const { turn } = screen()
  const { app, said } = readerApp()
  followTheScreen(app)
  turn(LEVEL)
  app.resize()
  const { reader } = app
  assert.deepEqual([reader.zoom, reader.pan.x, reader.zoomV.v, reader.panVX.v, reader.panVY.v], [1, 0, 0, 0, 0])
  assert.deepEqual(said.posed, [844])
  turn(UPRIGHT)
  app.resize()
  assert.deepEqual([reader.zoom, reader.pan.x, said.posed.at(-1)], [2.4, 3, 390])
})

test('the pages are asked for once, when the screen has settled', (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const { turn } = screen()
  const { app, said } = readerApp()
  followTheScreen(app)
  for (const step of [{ innerWidth: 700 }, { innerWidth: 844 }, { innerHeight: 390 }]) {
    turn(step)
    app.resize()
    t.mock.timers.tick(60)
  }
  assert.equal(said.resized.length, 3)
  assert.deepEqual(said.asked, [])
  t.mock.timers.tick(250)
  assert.deepEqual(said.asked, [[10, 1]])
  app.resize()
  t.mock.timers.tick(1000)
  assert.deepEqual([said.resized.length, said.asked.length], [3, 1])
  app.reader.prefetchSpread(12, 0)
  assert.deepEqual(said.asked.at(-1), [12, 0])
})

test('the edges of the screen are known before the book is measured, also if they come late', (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const { edges, kept, turn } = screen()
  const { app, said } = readerApp()
  followTheScreen(app)
  turn(LEVEL)
  Object.assign(edges, { '--safe-top': '0px', '--safe-left': '59px', '--safe-right': '59px' })
  app.resize()
  assert.deepEqual([said.resized, kept['--safe-left'], kept['--safe-right']], [['0px'], '59px', '59px'])
  turn(UPRIGHT)
  app.resize()
  Object.assign(edges, { '--safe-top': '59px', '--safe-left': '0px', '--safe-right': '0px' })
  t.mock.timers.tick(250)
  assert.deepEqual(said.resized, ['0px', '0px', '59px'])
})

test('a member who is close to the text stays at the same words', (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const { turn } = screen()
  const { app, said } = readerApp()
  followTheScreen(app)
  app.reader.zoomed = true
  turn(LEVEL)
  app.resize()
  assert.deepEqual(said.spots, [[{ at: 844 }, true]])
  assert.equal(app.reader.zoom, 3)
})

test('a picture of another sharpness is made anew at the same size, and a closed book is left alone', (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  screen()
  const { app, said } = readerApp()
  app.reader.active = false
  followTheScreen(app)
  app.renderer.setPixelRatio(0.4)
  app.resize()
  t.mock.timers.tick(1000)
  assert.deepEqual([said.resized.length, said.posed, said.asked, app.renderer.getPixelRatio()], [1, [], [], 2])
})

function paced(t, change = {}) {
  let now = 0
  t.mock.method(performance, 'now', () => now)
  screen()
  const { app, said } = readerApp()
  Object.assign(app, change)
  keepPace(app)
  const frames = (count, ms) => { for (let k = 0; k < count; k += 1) { now += ms; app.draw() } }
  return { app, said, frames }
}

test('a slow tablet turns its pages with fewer pixels, and is sharp again at rest', (t) => {
  const { app, said, frames } = paced(t)
  app.reader.flights = [{}]
  frames(30, 40)
  assert.equal(said.ratio, 1.4)
  app.reader.flights = []
  frames(1, 40)
  assert.equal(said.ratio, 2)
  app.reader.flights = [{}]
  frames(1, 40)
  assert.equal(said.ratio, 1.4)
  app.reader.computeTexHeight()
  assert.deepEqual(said.measured, [2])
  app.reader.visit = {}
  frames(1, 40)
  assert.equal(said.ratio, 2)
})

test('a quick device, a computer, a pen in hand and a page at rest keep every pixel', (t) => {
  const quick = paced(t)
  quick.app.reader.flights = [{}]
  quick.frames(60, 16)
  const computer = paced(t, { isTouch: false })
  computer.app.reader.flights = [{}]
  computer.frames(60, 40)
  const pen = paced(t)
  Object.assign(pen.app.reader, { flights: [{}], tool: 'pen' })
  pen.frames(60, 40)
  const rest = paced(t)
  rest.frames(60, 40)
  for (const { said } of [quick, computer, pen, rest]) assert.deepEqual([said.ratios, said.drawn], [[], 60])
})

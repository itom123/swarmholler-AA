import { test } from 'node:test'
import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'

registerHooks({
  resolve(specifier, context, next) {
    return specifier === './realm.js' ? { url: 'fake:realm', shortCircuit: true } : next(specifier, context)
  },
  load(url, context, next) {
    return url === 'fake:realm' ? { format: 'module', source: 'export const host = { account: 7 }', shortCircuit: true } : next(url, context)
  },
})
const kept = new Map()
const safe = { '--safe-top': '0px', '--safe-bottom': '0px' }
globalThis.localStorage = { getItem: (key) => kept.get(key) ?? null, setItem: (key, value) => void kept.set(key, value) }
globalThis.document = { documentElement: { style: { getPropertyValue: (name) => safe[name] } }, createElement: () => ({ getContext: () => ({ drawImage() {}, getImageData: () => picture }) }) }
globalThis.requestAnimationFrame = () => 1
let picture = null

const { beyond, connect, frameOf, middle, printOf } = await import('./babel/reader/frame.js')

const near = (a, b, by = 0.002) => assert.ok(Math.abs(a - b) < by, `${a} is not near ${b}`)
const line = (x0, x1, y0, h = 0.016) => ({ x0, x1, y0, y1: y0 + h, h })
const words = (l, r, more = []) => ({ lines: [...Array.from({ length: 30 }, (_, k) => line(l, r, 0.08 + k * 0.028)), ...more] })
const onPage = (n, inner = 0.1, outer = 0.8) => (n % 2 ? words(inner, outer) : words(1 - outer, 1 - inner))
const printed = (numbers, make = onPage) => numbers.map((n) => ({ n, print: printOf(make(n)) }))
const upTo = (last) => Array.from({ length: last }, (_, k) => k + 1)

function sheet(paint, width = 128, height = 192) {
  const data = new Uint8ClampedArray(width * height * 4)
  for (let y = 0; y < height; y += 1) for (let x = 0; x < width; x += 1) data.fill(paint(x / width, y / height), 4 * (y * width + x), 4 * (y * width + x) + 4)
  return { data, width, height }
}

test('both sides get one frame, mirrored, and one odd page does not widen it', () => {
  const { sides: [even, odd], type } = frameOf(printed(upTo(20), (n) => (n === 7 ? onPage(n, 0.02, 0.98) : onPage(n))))
  near(odd.l, 0.1)
  near(odd.r, 0.8)
  near(even.l, 0.2)
  near(even.r, 0.9)
  assert.deepEqual([even.t, even.b], [odd.t, odd.b])
  near(type, 0.016)
})

test('margins that are the same on every page keep a frame for each side', () => {
  const { sides: [even, odd] } = frameOf(printed(upTo(20), () => words(0.05, 0.7)))
  near(even.l, 0.05)
  near(odd.l, 0.05)
  near(even.r, 0.7)
  near(odd.r, 0.7)
})

test('a scan has no frame, and neither has a book with a few words here and there', () => {
  assert.equal(frameOf(printed(upTo(20), () => ({ lines: [] }))), null)
  assert.equal(frameOf(printed(upTo(20), (n) => (n < 5 ? onPage(n) : null))), null)
})

test('a picture beyond the words is print, a shadow and a few specks are not', () => {
  const box = { l: 0.2, r: 0.8, t: 0.1, b: 0.9 }
  const stripes = (u, v) => (Math.floor(v * 60) % 2 ? 40 : 250)
  const wide = beyond(sheet((u, v) => (u > 0.05 && u < 0.6 && v > 0.4 && v < 0.6 ? stripes(u, v) : 250)), box)
  near(wide.l, 0.05, 0.012)
  assert.deepEqual([wide.r, wide.t, wide.b], [0.8, 0.1, 0.9])
  assert.deepEqual(beyond(sheet((u) => 250 - 300 * Math.max(0, 0.2 - u)), box), box)
  assert.deepEqual(beyond(sheet((u, v) => (u < 0.015 && v < 0.01 ? 20 : 250)), box), box)
})

test('the paper covers the screen as long as the print stays clear of the edges', () => {
  near(middle(0.1, 0.8, 520, 390, 14, 14), 0.45)
  near(middle(0.3, 0.5, 520, 390, 14, 14), 0.4)
  near(middle(0, 0.4, 520, 390, 14, 14), 0.348)
  near(middle(0.1, 0.8, 374, 390, 14, 14), 0.5)
})

const PAGE = { w: 12, h: 18 }

function readerOf(made, { width = 390, height = 844, pages = 40, press = {}, doc = {} } = {}) {
  const fit = () => Math.min(width / (2 * PAGE.w * 1.05), height / (PAGE.h * 1.05))
  const reader = {
    app: { width, height, invalidate() {} }, d: { from: 1, leaves: pages / 2, pages }, meta: { id: 'a', size: 5, pages }, press,
    visit: {}, doc, fan: null, flights: [], both: false, phase: 'reading', s: 10, side: 1, alone: 0, zoomTarget: 1, rest: { z: 1, x: 0, y: 0 },
    text: { words: (n) => made(n) }, panTarget: { clone: () => ({}) }, seenAt: [], closer: [],
    get ahead() { return this.s },
    get solo() { return this.alone > 0 && !this.both },
    get zoomed() { return this.zoomTarget > this.rest.z * 1.05 },
    spreadPages: (s) => ({ left: s ? 2 * s : null, right: 2 * s + 1 <= pages ? 2 * s + 1 : null }),
    worldPerPx: (z) => 1 / (fit() * z),
    pageAt: (side, z) => ({ x: (side ? 0.5 : -0.5) * PAGE.w, y: 0, w: PAGE.w * fit() * z, h: PAGE.h * fit() * z }),
    measureView() {
      const { w, h } = this.pageAt(1, 1)
      this.alone = height > width ? Math.min((width - 16) / w, (height - 18) / h) : 0
      this.setRest()
    },
    setRest() {
      const { x, y } = this.pageAt(this.side, 1)
      this.rest = this.solo ? { z: this.alone, x, y } : { z: 1, x: 0, y: 0 }
      return this.rest
    },
    home() { this.zoomTarget = this.setRest().z },
    resize() { this.measureView(); if (!this.zoomed) this.home() },
    settleView() { this.both = this.zoomTarget < 1 + 0.6 * (this.alone - 1); this.home() },
    seen() { this.seenAt.push(this.zoomTarget) },
    fitText() { this.closer.push('width') },
    zoomAround(x, y, from, to) { this.closer.push(to / from) },
    readText() {}, showPage() {}, updateBar() {},
  }
  const onScreen = (u, v) => {
    const { z, x, y } = reader.rest
    const at = reader.pageAt(reader.side, z)
    return [width / 2 + (at.x - x) * fit() * z + (u - 0.5) * at.w, height / 2 - (at.y - y) * fit() * z + (v - 0.5) * at.h]
  }
  connect({ reader })
  reader.measureView()
  reader.home()
  return { reader, onScreen, paper: Math.min((width - 16) / PAGE.w, (height - 18) / PAGE.h) / fit() }
}
const settled = () => new Promise((done) => setTimeout(done, 5))
const opened = async (made, how) => {
  kept.clear()
  const book = readerOf(made, how)
  await settled()
  return book
}

test('on an upright phone the print fills the screen on every page alike', async () => {
  const { reader, onScreen, paper } = await opened(onPage)
  const views = []
  for (const [s, side] of [[10, 1], [11, 0], [11, 1], [12, 0]]) {
    Object.assign(reader, { s, side })
    reader.home()
    const [l, r] = side ? [0.1, 0.8] : [0.2, 0.9]
    near(onScreen(l, 0)[0], 14, 0.5)
    near(onScreen(r, 0)[0], 376, 0.5)
    views.push([reader.rest.z, Math.abs(reader.rest.x), reader.rest.y])
  }
  assert.ok(views.every((view) => view.every((value, k) => Math.abs(value - views[0][k]) < 1e-9)))
  assert.ok(reader.rest.z > paper * 1.25)
  assert.equal(reader.zoomed, false)
})

test('a page with a wider table shows all of it, and the next page is as before', async () => {
  const table = [line(0.02, 0.97, 0.5)]
  const { reader, onScreen } = await opened((n) => (n === 23 ? words(0.1, 0.8, table) : onPage(n)))
  const usual = reader.rest.z
  Object.assign(reader, { s: 11, side: 1 })
  reader.home()
  assert.ok(reader.rest.z < usual)
  assert.ok(onScreen(0.02, 0.5)[0] >= 0 && onScreen(0.97, 0.5)[0] <= 390)
  Object.assign(reader, { s: 12, side: 0 })
  reader.home()
  near(reader.rest.z, usual, 1e-9)
})

test('on an upright tablet, a page with one more line than the others shows that line', async () => {
  const column = (count) => ({ lines: Array.from({ length: count }, (_, k) => line(0.3, 0.7, 0.2 + k * 0.0145, 0.008)) })
  for (const [width, height] of [[744, 1133], [820, 1180], [1032, 1376]]) {
    const { reader, onScreen, paper } = await opened((n) => column(n === 25 ? 41 : 40), { width, height })
    assert.ok(reader.rest.z > paper * 1.06)
    Object.assign(reader, { s: 12, side: 1 })
    reader.home()
    assert.ok(onScreen(0.5, 0.2 + 40 * 0.0145 + 0.008)[1] <= height - 4)
  }
})

test('a picture beyond the print counts, but not the edges of a scan that has its words', async () => {
  const stripes = sheet((u, v) => (u > 0.02 && v > 0.3 && v < 0.5 && Math.floor(v * 60) % 2 ? 40 : 250))
  for (const [typed, isSeen] of [[900, true], [0, false]]) {
    const { reader, onScreen } = await opened(onPage)
    const usual = reader.rest.z
    picture = stripes
    reader.showPage(21, { width: 100, height: 150, typed }, 150)
    assert.equal(reader.rest.z < usual, isSeen)
    if (isSeen) assert.ok(onScreen(0.03, 0.4)[0] >= 0)
  }
})

test('a page that a worker painted comes as plain pixels, and its picture counts too', async (t) => {
  const { createElement } = document
  t.after(() => { document.createElement = createElement; delete globalThis.ImageData })
  globalThis.ImageData = class { constructor(data, width, height) { Object.assign(this, { data, width, height }) } }
  document.createElement = () => {
    const canvas = { getContext: () => ({
      putImageData: (pixels) => { canvas.pixels = pixels },
      drawImage: (source) => { if (!source.getContext) throw new TypeError('not a picture'); canvas.pixels = source.pixels },
      getImageData: () => canvas.pixels,
    }) }
    return canvas
  }
  const painted = sheet((u, v) => (u > 0.02 && v > 0.3 && v < 0.5 && Math.floor(v * 60) % 2 ? 40 : 250))
  const { reader } = await opened(onPage)
  const usual = reader.rest.z
  reader.showPage(21, { width: 128, height: 192, data: null, typed: 900 }, 192)
  assert.equal(reader.rest.z, usual)
  reader.showPage(21, { ...painted, typed: 900 }, 192)
  assert.ok(reader.rest.z < usual)
})

test('a scan, a wide screen and a tablet show the paper', async () => {
  const scan = await opened(() => ({ lines: [] }))
  near(scan.reader.rest.z, scan.paper, 1e-9)
  assert.deepEqual(JSON.parse(kept.get('library.print@7')).a[1], null)
  const wide = await opened(onPage, { width: 844, height: 390 })
  assert.deepEqual(wide.reader.rest, { z: 1, x: 0, y: 0 })
  const tablet = await opened(onPage, { width: 820, height: 1180 })
  near(tablet.reader.rest.z, tablet.paper, 1e-9)
})

test('print stays clear of the camera and the home bar', async () => {
  Object.assign(safe, { '--safe-top': '59px', '--safe-bottom': '34px' })
  const { onScreen } = await opened((n) => ({ lines: [...onPage(n).lines, line(0.2, 0.8, 0.005), line(0.2, 0.8, 0.98)] }))
  Object.assign(safe, { '--safe-top': '0px', '--safe-bottom': '0px' })
  assert.ok(onScreen(0, 0.005)[1] >= 58.9 && onScreen(0, 0.996)[1] <= 810.1)
})

test('pinching out shows the paper and then both pages, two taps go back to the print', async () => {
  const { reader, paper } = await opened(onPage)
  const print = reader.rest.z
  reader.zoomTarget = paper * 1.02
  reader.settleView()
  near(reader.rest.z, paper, 1e-9)
  reader.fitText(100, 100)
  near(reader.rest.z, print, 1e-9)
  reader.zoomTarget = 1.1
  reader.settleView()
  assert.equal(reader.both, true)
  Object.assign(reader, { both: false })
  reader.home()
  near(reader.rest.z, print, 1e-9)
  reader.zoomTarget = print * 1.3
  reader.settleView()
  assert.deepEqual(reader.seenAt, [print * 1.3])
  reader.home()
  reader.fitText(100, 100)
  assert.ok(reader.closer[0] > 1.2)
})

test('words that come too late are asked for again at the next page, and nothing is kept until then', async (t) => {
  kept.clear()
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const pass = async (rounds) => { for (let k = 0; k < rounds; k += 1) { await new Promise(setImmediate); t.mock.timers.tick(4000) } }
  let areHere = false
  const { reader, paper } = readerOf((n) => (areHere ? onPage(n) : null))
  await pass(25)
  near(reader.rest.z, paper, 1e-9)
  assert.equal(kept.size, 0)
  areHere = true
  picture = sheet(() => 250)
  reader.showPage(21, { width: 100, height: 150, typed: 900 }, 150)
  await pass(3)
  assert.ok(reader.rest.z > paper * 1.25)
  assert.equal(kept.size, 1)
})

test('the next opening knows the frame before the file is there', async () => {
  const first = await opened(onPage)
  const again = readerOf(() => null, { doc: null })
  near(again.reader.rest.z, first.reader.rest.z, 0.01)
  kept.set('library.print@7', JSON.stringify({ a: ['another file', null] }))
  const other = readerOf(() => null, { doc: null })
  near(other.reader.rest.z, other.paper, 1e-9)
})

test('the view goes with the leaf to a page that needs more room', async () => {
  const { reader } = await opened((n) => (n === 22 ? words(0.02, 0.97) : onPage(n)))
  Object.assign(reader, { s: 11, side: 0 })
  reader.setRest()
  assert.equal(reader.zoomed, false)
  assert.equal(reader.zoomTarget, reader.rest.z)
})

test('from both pages, two fingers lead to the print at the same zoom as to the paper', async () => {
  const { reader, paper } = await opened(onPage)
  Object.assign(reader, { both: true, zoomTarget: 1 + 0.62 * (paper - 1) })
  let asked = 0
  Object.defineProperty(reader, 'both', { get: () => true, set() { asked = reader.alone } })
  reader.settleView()
  near(asked, paper)
})

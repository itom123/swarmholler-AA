import { test } from 'node:test'
import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'

const FAKES = {
  '../js/ink.js': 'export class InkLayer { redraw(page) { w.drawn.push([...(this.marks.get(page) ?? [])]) } texture(page) { return (this.marks.get(page) ?? []).length ? "picture" : null } }; export const drawStroke = (...said) => w.strokes?.push(said)',
  '../js/icons.js': 'export const nameIt = (el, name) => { el.name = name }',
  './account.js': 'export const call = (...asked) => w.answer(...asked)',
}
registerHooks({
  resolve: (specifier, context, next) => (FAKES[specifier] ? { url: `fake:${encodeURIComponent(specifier)}`, shortCircuit: true } : next(specifier, context)),
  load: (url, context, next) => (url.startsWith('fake:') ? { format: 'module', source: FAKES[decodeURIComponent(url.slice(5))], shortCircuit: true } : next(url, context)),
})
const { connect, layUnder, lendTheTablet, partsOf, placing } = await import('./babel/reader/tablet.js')
const { lightOf } = await import('./babel/reader/lights.js')
const strokesOf = (...given) => { const { marks, ink } = partsOf(...given); return [...marks, ...ink] }
const { InkLayer } = await import('../js/ink.js').catch(() => import('fake:' + encodeURIComponent('../js/ink.js')))
const near = (found, wanted) => found.forEach((value, k) => assert.ok(Math.abs(value - wanted[k]) < 1e-3, `${found} is not ${wanted}`))
const moves = (...points) => points.flatMap(([x, y, w], k) => [8 * (x - (points[k - 1]?.[0] ?? 0)), 8 * (y - (points[k - 1]?.[1] ?? 0)), 8 * w])

test('ink of the tablet lies at the same place of the page', () => {
  const page = { width: 432, height: 648, place: 432 / 648 }
  const units = 227 / 72
  near(placing({ ...page, isOld: false }).ink(0, 324 * units), [0.5, 0.5])
  near(placing({ ...page, isOld: false }).ink(-216 * units, 648 * units), [0, 1])
  const old = Math.min(1404 / 432, 1872 / 648)
  near(placing({ ...page, isOld: true }).ink(216 * old - 702, 324 * old), [0.5, 0.5])
})

test('a page of another shape keeps its margins', () => {
  const wide = placing({ width: 648, height: 432, place: 432 / 648, isOld: false })
  near(wide.ink(0, 0), [0.5, (1 - (432 / 648) ** 2) / 2])
  const narrow = placing({ width: 200, height: 648, place: 432 / 648, isOld: false })
  near(narrow.ink((-100 * 227) / 72, 0), [(1 - 200 / 432) / 2, 0])
})

const typed = (...lines) => {
  const words = { str: '', xs: [], xe: [], lines: [] }
  for (const [text, x0, step, y0, y1] of lines) {
    const a = words.str.length
    for (const [k, letter] of [...text].entries()) { words.str += letter; words.xs.push(x0 + k * step); words.xe.push(x0 + (k + 1) * step) }
    words.lines.push({ a, b: words.str.length, x0, x1: x0 + text.length * step, y0, y1 })
  }
  return words
}

test('marked words of a cropped page lie where their words are, whichever rule the tablet used', () => {
  const units = 227 / 72
  const page = { width: 400, height: 600, place: 400 / 600, toView: (x, y) => [x - 30, 640 - y] }
  const words = typed(['Freud said', 0.5, 0.02, 0.48, 0.52], ['his discovery', 0.42, 0.02, 0.41, 0.45])
  const at = (left, top) => ({ old: false, strokes: [], lit: [['yellow', 'Freud', [[(left - 200) * units, top * units, 40 * units, 24 * units]]]] })
  near(strokesOf(at(200, 288), { ...page, words })[0].pts, [0.5, 0.5, 0.6, 0.5])
  near(strokesOf(at(230, 248), { ...page, words })[0].pts, [0.5, 0.5, 0.6, 0.5])
  near(strokesOf(at(200, 288), { ...page, words: null })[0].pts, [0.5, 0.5, 0.6, 0.5])
  near(strokesOf(at(200, 288), { ...page, words: typed(['nothing alike', 0.1, 0.01, 0.1, 0.2]) })[0].pts, [0.5, 0.5, 0.6, 0.5])
})

test('a sheet that was cut into two pages gives each page its own part', () => {
  const units = 227 / 72
  const sheet = [10, 20, 810, 620]
  const layer = { page: 1, old: false, sheet, lit: [], strokes: [[17, '#000000', moves([-200 * units, 300 * units, 4], [-100 * units, 300 * units, 4])], [17, '#4e69c9', moves([100 * units, 150 * units, 4], [200 * units, 150 * units, 4])]] }
  const half = (from) => ({ width: 400, height: 600, place: 400 / 600, toView: (x, y) => [x - from, 620 - y] })
  const [left, right] = [strokesOf(layer, half(10)), strokesOf(layer, half(410))]
  assert.deepEqual([left.length, right.length, right[0].c], [1, 1, [78, 105, 201]])
  near(left[0].pts, [0.5, 0.5, 0.75, 0.5])
  near(right[0].pts, [0.25, 0.25, 0.5, 0.25])
})

test('each pen of the tablet has its own look', () => {
  const layer = {
    old: false, lit: [['yellow', 'two lines', [[-100, 100, 200, 30], [-100, 140, 50, 30]]], ['#ff0000', 'red', [[0, 0, 10, 10]]]],
    strokes: [[17, '#4e69c9', moves([0, 0, 4], [50, 50, 8])], [14, '#000000', moves([0, 0, 4], [5, 5, 4])], [18, '#a1d87d', moves([0, 0, 30], [90, 0, 30])], [17, '#000000', moves([7, 7, 4])], [17, '#000000', []]],
  }
  const found = strokesOf(layer, { width: 432, height: 648, place: 432 / 648 })
  assert.deepEqual(found.map(({ tool, tip, t }) => [tool, tip, t]), [
    ['yellow', 'chisel', 'two lines'], ['yellow', 'chisel', ''], ['yellow', 'chisel', 'red'], ['pen', 'round', undefined], ['pencil', 'round', undefined], ['yellow', 'round', undefined], ['pen', 'round', undefined]])
  assert.deepEqual([found[3].c, found[3].wf, found[2].c, found[6].pts.length, found[4].gf.length], [[78, 105, 201], [0.67, 1.33], [255, 0, 0], 4, 2])
})

const button = () => ({ hidden: true, attributes: {}, listeners: {}, setAttribute(name, value) { this.attributes[name] = value }, addEventListener(name, job) { this.listeners[name] = job } })
let shown = null
const turn = () => new Promise((done) => setTimeout(done, 5))

async function open({ answer, id = 'book', kept = {}, every = () => {}, before = () => {} } = {}) {
  const [made, own] = [button(), { tool: 'pen', pts: [0, 0, 1, 1] }]
  const box = { from: null, html: '', querySelector: () => ({ remove() { box.html = '' } }), insertAdjacentHTML(_, html) { box.html += html } }
  const parts = { 'rb-bookmark': { before() {} }, 'f-finds': box }
  const things = []
  const thing = () => {
    const one = { ...button(), style: {}, getContext: () => ({}), append(...more) { one.children = more; [one.firstChild] = more } }
    things.push(one)
    return one
  }
  globalThis.document = { hidden: false, body: { append(one) { shown ??= one } }, createElement: (name) => (name === 'button' ? made : thing()), getElementById: (name) => parts[name], addEventListener() {} }
  Object.assign(globalThis, { window: globalThis, innerWidth: 1200, innerHeight: 800, devicePixelRatio: 2, addEventListener() {} })
  globalThis.localStorage = { getItem: (name) => kept[name] ?? null, setItem(name, value) { kept[name] = value } }
  globalThis.setInterval = (job) => { every(job); return 0 }
  const asked = []
  globalThis.w = {
    drawn: [],
    strokes: [],
    shown: () => shown,
    answer: async (_method, _path, body) => { asked.push(body); return answer(body) },
  }
  const ink = Object.assign(new InkLayer(), { layers: new Map() })
  ink.marks = new Map([[1, [own]]])
  const dirty = []
  ink.invalidate = (page) => dirty.push(page)
  const reader = {
    isOpen: true, visit: 1, ink, meta: { id, pages: 9 }, d: { Wp: 2, Hp: 3 }, search: null, pageHere: () => 3, pageName: String, readText() {}, close() {}, tool: null, tapped: 0, tap() { this.tapped += 1 }, mouseHover() {}, pickFlag: () => null, sideWith: (page) => page % 2,
    doc: { getPage: async () => ({ getViewport: () => ({ width: 432, height: 648, rotation: 0, viewBox: [0, 0, 432, 648], convertToViewportPoint: (x, y) => [x, 648 - y] }) }) },
  }
  const ui = { panelMode: null, showFinds() {}, fillNotes() { ui.rows = [...ink.marks.keys()].filter((page) => ink.marks.get(page).length) } }
  before(reader)
  connect({ reader, ui, canvas: { style: {} }, clearPeek() {} })
  reader.readText(reader.doc)
  await turn()
  return { made, ink, reader, ui, asked, dirty, kept, box, own }
}
const layer = (page) => ({ page, old: false, lit: [], strokes: [[17, '#000000', moves([0, 0, 4], [9, 9, 4])]] })
const usual = ({ pages, q }) => (q ? { found: [{ page: 3, text: null }, { page: 3, text: 'a <b>' }] } : pages ? { layers: pages.map(layer) } : { enabled: true, pages: { 1: 'a', 3: 'b' } })
lendTheTablet()

test('the notes are drawn under the own marks and are never kept with them', async () => {
  const { ink, own, made, dirty } = await open({ answer: usual })
  assert.deepEqual([made.hidden, made.attributes['aria-pressed'], dirty.sort()], [false, 'true', [1, 3]])
  ink.redraw(1)
  assert.deepEqual([w.drawn[0].length, w.drawn[0].at(-1)], [2, own])
  assert.deepEqual([ink.texture(3), ink.texture(4)], ['picture', null])
  assert.deepEqual([...ink.marks], [[1, [own]]])
})

test('the button hides them, and the next book remembers it', async () => {
  const { ink, made, dirty, kept } = await open({ answer: usual })
  dirty.length = 0
  made.listeners.click()
  assert.deepEqual([made.attributes['aria-pressed'], made.name, ink.texture(3), dirty.sort()], ['false', 'Show the tablet notes', null, [1, 3]])
  const next = await open({ answer: usual, kept })
  assert.deepEqual([next.made.attributes['aria-pressed'], next.ink.texture(3)], ['false', null])
  next.made.listeners.click()
  assert.equal(next.ink.texture(3), 'picture')
})

test('a book without tablet notes, a refused request and a text have no button', async () => {
  for (const more of [{ answer: () => ({ enabled: true, pages: {} }) }, { answer: () => ({ enabled: false, pages: {} }) }, { answer: () => { throw Object.assign(new Error('Nothing here.'), { status: 404 }) } }]) {
    const { made, ink } = await open(more)
    assert.deepEqual([made.hidden, ink.texture(3)], [true, null])
  }
})

const quiet = 'The harbour was quiet when the lamps were lit.'
const lines = (page) => {
  const text = [`Head ${page}`, page === 2 ? quiet : 'Nothing is marked on this page of the book.']
  const words = { str: '', xs: [], xe: [], lines: [] }
  for (const [n, line] of text.entries()) {
    const [a, base] = [words.str.length, 0.1 + 0.1 * n]
    for (const [k, letter] of [...line].entries()) { words.str += letter; words.xs.push(0.12 + 0.015 * k); words.xe.push(0.135 + 0.015 * k) }
    words.lines.push({ a, b: words.str.length, x0: 0.12, x1: 0.85, y0: base - 0.02, y1: base + 0.005, base, h: 0.025 })
    words.str += '\n'
    words.xs.push(0)
    words.xe.push(0)
  }
  return words
}

test('an EPUB has the notes on its own pages, at their words, and small handwriting opens with one tap', async () => {
  const notes = [{ k: 'lit', c: 'yellow', t: 'harbour was quiet', b: 'The', a: 'when the lamps' }, { k: 'note', t: quiet, b: '', a: '', w: 300, h: 100, s: [[17, '#000000', moves([0, 0, 4], [300, 100, 4])]] }]
  const { made, ink, reader, dirty, ui, box } = await open({
    id: 'book.pages', answer: ({ pages, q }) => (q ? { found: [{ page: 41, text: 'harbour was quiet' }, { page: 41, text: null }] } : pages ? { layers: [{ page: 41, notes }] } : { enabled: true, pages: { 41: 'a' } }),
    before: (reader) => { reader.text = { pages: [1, 2, 3].map((page) => lines(page).str), ready: true, hurry() {}, words: lines, onRead: () => () => {} } },
  })
  await turn()
  assert.deepEqual([made.hidden, dirty], [false, [2]])
  const slips = []
  Object.assign(reader, { hitPage: () => ({ page: 2, u: 0.05, v: 0.19 }), pagePx: (page, u, v) => { slips.push([page, u, v]); return [10, 10] } })
  reader.tap(1, 1)
  assert.deepEqual([slips.length, slips[0][0], reader.tapped, w.shown().hidden], [1, 2, 0, false])
  reader.tap(1, 1)
  assert.deepEqual([w.shown().hidden, reader.tapped], [true, 0])
  reader.hitPage = () => ({ page: 2, u: 0.5, v: 0.5 })
  reader.tap(1, 1)
  assert.equal(reader.tapped, 1)
  assert.deepEqual([...ink.marks.keys()], [1])
  reader.search = { q: 'harbour' }
  ui.showFinds()
  await new Promise((done) => setTimeout(done, 260))
  assert.equal(box.html.match(/data-page="2"/g).length, 2)
})

test('grey and black highlighters are one light grey, and the print below them stays readable', () => {
  const grey = lightOf('grey')
  for (const colour of ['black', '#000000', '#c7c7c6', '#7d7d7d', '#909090']) assert.deepEqual([lightOf(colour), lightOf(colour, 0.6)], [grey, grey])
  const paper = (colour) => { const [r, g, b, a] = lightOf(colour); return Math.min(...[r, g, b].map((one) => 1 - a + (a * one) / 255)) }
  for (const colour of ['grey', 'black', '#000000', 'yellow', 'pink', 'orange', 'blue', 'green']) assert.ok(paper(colour) > 0.6, colour)
  assert.ok(paper('grey') < 0.9)
})

test('other highlighters keep their colour, and see-through paint covers as much as on the tablet', () => {
  assert.deepEqual([lightOf('yellow'), lightOf('#ffed75'), lightOf('#fefd60', 0.6)], [[255, 240, 130, 0.8], [255, 237, 117, 0.75], [254, 253, 96, 0.6]])
  assert.deepEqual(lightOf('#211e1c40'), [33, 30, 28, 64 / 255])
  const [marker] = strokesOf({ old: false, lit: [], strokes: [[18, '#000000', moves([0, 0, 30], [90, 0, 30])]] }, { width: 432, height: 648, place: 432 / 648 })
  assert.deepEqual([...marker.c, marker.a], lightOf('grey'))
})

test('a highlight has straight edges, no dark overlap, and lies under the ink', () => {
  const said = []
  const pen = new Proxy({}, { get: (_, name) => (...given) => said.push([name, ...given]), set: (_, name, value) => said.push([name, value]) })
  const box = (x0, y0, x1, y1) => ({ x0, y0, x1, y1 })
  const yellow = { c: [255, 237, 117], a: 0.75 }
  layUnder(pen, [{ ...yellow, boxes: [box(0.5, 0.1, 0.9, 0.2), box(0.1, 0.19, 0.4, 0.29)] }, { ...yellow, boxes: [box(0.2, 0.5, 0.3, 0.6)] }, { c: [1, 2, 3], a: 0.5, boxes: [box(0, 0, 1, 1)] }], 100, 200)
  assert.deepEqual(said.filter(([name]) => name === 'rect').map(([, ...at]) => at.map(Math.round)), [[50, 20, 40, 20], [10, 38, 30, 20], [20, 100, 10, 20], [0, 0, 100, 200]])
  assert.deepEqual([said.filter(([name]) => name === 'fill').length, said[1]], [2, ['globalCompositeOperation', 'destination-over']])
})

test('a reader without tablet notes asks one time only', async () => {
  const jobs = []
  const { asked } = await open({ answer: () => ({ enabled: false, pages: {} }), every: (job) => jobs.push(job) })
  jobs.forEach((job) => job())
  await turn()
  assert.deepEqual([asked.length, jobs.length], [1, 1])
})

test('the list of notes has them too', async () => {
  const { ui, ink } = await open({ answer: usual })
  ui.fillNotes({})
  assert.deepEqual([ui.rows, [...ink.marks.keys()]], [[1, 3], [1]])
})

test('a search in the book finds their words, and text is never markup', async () => {
  const { ui, reader, box, asked } = await open({ answer: usual })
  reader.search = { q: 'word' }
  ui.showFinds()
  await new Promise((done) => setTimeout(done, 260))
  assert.match(box.html, /data-page="3".*Possible handwriting.*a &lt;b&gt;/s)
  ui.showFinds()
  assert.equal(asked.filter(({ q }) => q).length, 1)
})

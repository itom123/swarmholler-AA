import { test } from 'node:test'
import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'

const FAKES = {
  '../js/ink.js': 'export class InkLayer { redraw(page) { w.drawn.push([...(this.marks.get(page) ?? [])]) } texture(page) { return (this.marks.get(page) ?? []).length ? "picture" : null } }',
  '../js/icons.js': 'export const nameIt = (el, name) => { el.name = name }',
  './account.js': 'export const call = (...asked) => w.answer(...asked)',
}
registerHooks({
  resolve: (specifier, context, next) => (FAKES[specifier] ? { url: `fake:${encodeURIComponent(specifier)}`, shortCircuit: true } : next(specifier, context)),
  load: (url, context, next) => (url.startsWith('fake:') ? { format: 'module', source: FAKES[decodeURIComponent(url.slice(5))], shortCircuit: true } : next(url, context)),
})
const { connect, lendTheTablet, placing, strokesOf } = await import('./babel/reader/tablet.js')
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

test('marked words follow the origin of the page and ink does not', () => {
  const crop = 40
  const page = placing({ width: 400, height: 600, place: 400 / 600, isOld: false, toView: (x, y) => [x, 600 - (y - crop)] })
  near(page.words(0, (300 * 227) / 72), [0.5, (300 + crop) / 600])
  near(page.ink(0, (300 * 227) / 72), [0.5, 0.5])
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
const turn = () => new Promise((done) => setTimeout(done, 5))

async function open({ answer, id = 'book', kept = {}, every = () => {} } = {}) {
  const [made, own] = [button(), { tool: 'pen', pts: [0, 0, 1, 1] }]
  const box = { from: null, html: '', querySelector: () => ({ remove() { box.html = '' } }), insertAdjacentHTML(_, html) { box.html += html } }
  const parts = { 'rb-bookmark': { before() {} }, 'f-finds': box }
  globalThis.document = { hidden: false, createElement: () => made, getElementById: (name) => parts[name], addEventListener() {} }
  globalThis.localStorage = { getItem: (name) => kept[name] ?? null, setItem(name, value) { kept[name] = value } }
  globalThis.setInterval = (job) => { every(job); return 0 }
  const asked = []
  globalThis.w = {
    drawn: [],
    answer: async (_method, _path, body) => { asked.push(body); return answer(body) },
  }
  const ink = new InkLayer()
  ink.marks = new Map([[1, [own]]])
  const dirty = []
  ink.invalidate = (page) => dirty.push(page)
  const reader = {
    isOpen: true, visit: 1, ink, meta: { id, pages: 9 }, d: { Wp: 2, Hp: 3 }, search: null, pageHere: () => 3, pageName: String, readText() {}, close() {},
    doc: { getPage: async () => ({ getViewport: () => ({ width: 432, height: 648, rotation: 0, convertToViewportPoint: (x, y) => [x, 648 - y] }) }) },
  }
  const ui = { panelMode: null, showFinds() {}, fillNotes() { ui.rows = [...ink.marks.keys()].filter((page) => ink.marks.get(page).length) } }
  connect({ reader, ui })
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
  for (const more of [{ answer: () => ({ enabled: true, pages: {} }) }, { answer: () => ({ enabled: false, pages: {} }) }, { answer: () => { throw Object.assign(new Error('Nothing here.'), { status: 404 }) } }, { answer: usual, id: 'book.pages' }]) {
    const { made, ink } = await open(more)
    assert.deepEqual([made.hidden, ink.texture(3)], [true, null])
  }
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

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { boxOf, isFilm, layOut, LONG, SHORT, shorten, TALL, under, widthFor } from './babel/reader/film.js'

const PLACE = 0.66
const NIB = 0.951
const HIGH = 0.02
const [YELLOW, PINK] = [[255, 240, 130], [255, 150, 200]]
const mark = (tool, x0, x1, y, c = YELLOW) => ({ tool, c, a: 0.8, tip: 'chisel', w: widthFor(HIGH, PLACE), pts: [x0, y, (x0 + x1) / 2, y, x1, y], wf: [1, 1, 1], t: 'words of the line' })
const right = { place: PLACE, isRight: true, column: { l: 0.1, r: 0.9 }, ends: () => ({ x0: 0.1, x1: 0.88 }) }
const left = { ...right, isRight: false, ends: () => ({ x0: 0.12, x1: 0.9 }) }
const near = (a, b) => Math.abs(a - b) < 1e-9

test('a strip has the height of its line', () => {
  const { x0, x1, y0, y1 } = boxOf(mark(LONG, 0.1, 0.5, 0.3), PLACE)
  assert.ok(near(x0, 0.1) && near(x1, 0.5) && near(y1 - y0, HIGH) && near((y0 + y1) / 2, 0.3))
})

test('a long strip over a full line runs out of the page, on both sides of the book', () => {
  const [run] = layOut([mark(LONG, 0.1, 0.88, 0.3)], right)
  assert.deepEqual([run.films.length, run.films[0].x0, run.films[0].x1], [1, 0.1, 1])
  const [other] = layOut([mark(LONG, 0.12, 0.9, 0.3)], left)
  assert.equal(other.films.length, 1)
  assert.ok(near(other.films[0].x0, 0) && near(other.films[0].x1, 0.9))
})

test('a strip over some words covers only them, and its tab stands in the margin', () => {
  const [run] = layOut([mark(LONG, 0.3, 0.5, 0.3)], right)
  assert.equal(run.films.length, 2)
  const [words, tab] = run.films
  assert.ok(near(words.x0, 0.3) && near(words.x1, 0.5))
  assert.ok(tab.x0 > right.column.r && tab.x1 === 1)
})

test('a short strip leaves the words free', () => {
  for (const [side, isFree] of [[right, ({ x0 }) => x0 > 0.9], [left, ({ x1 }) => x1 < 0.1]]) {
    const [run] = layOut([mark(SHORT, 0.1, 0.2, 0.3)], side)
    assert.equal(run.films.length, 1)
    assert.ok(isFree(run.films[0]))
  }
})

test('the lines of a paragraph are one strip with one tab', () => {
  const lines = [0.3, 0.325, 0.35].map((y) => mark(LONG, 0.1, 0.88, y))
  const runs = layOut([lines[2], lines[0], lines[1]], right)
  assert.deepEqual([runs.length, runs[0].strokes.length, runs[0].films.length], [1, 3, 3])
  assert.deepEqual(runs[0].films.map(({ x1 }) => x1), [1, 0.88, 0.88])
})

test('another colour or another place is another strip', () => {
  assert.equal(layOut([mark(LONG, 0.1, 0.88, 0.3), mark(LONG, 0.1, 0.88, 0.325, PINK)], right).length, 2)
  assert.equal(layOut([mark(LONG, 0.1, 0.88, 0.3), mark(LONG, 0.1, 0.88, 0.4)], right).length, 2)
  assert.equal(layOut([mark(SHORT, 0.1, 0.2, 0.3), mark(SHORT, 0.1, 0.2, 0.325)], right).length, 2)
})

test('other marks are not strips', () => {
  assert.equal(isFilm(mark('yellow', 0, 1, 0)), false)
  assert.deepEqual(layOut([mark('yellow', 0.1, 0.5, 0.3)], right), [])
})

test('a tap finds the strip under it, and nothing between two', () => {
  const runs = layOut([mark(LONG, 0.1, 0.88, 0.3), mark(SHORT, 0.1, 0.2, 0.6, PINK)], right)
  assert.equal(under(runs, 0.5, 0.3), runs[0])
  assert.equal(under(runs, 0.97, 0.605), runs[1])
  assert.equal(under(runs, 0.5, 0.6), null)
  assert.equal(under(runs, 0.5, 0.45), null)
})

test('a page without words still takes strips', () => {
  const [run] = layOut([{ ...mark(LONG, 0.2, 0.7, 0.3), t: undefined }], { place: PLACE, isRight: true })
  assert.deepEqual([run.films.length, run.words], [2, ''])
})

test('a long line gets a short name', () => {
  const name = shorten('word '.repeat(60).trim())
  assert.ok(name.length <= 91 && name.endsWith('word…'))
  assert.equal(shorten('two words'), 'two words')
})

const tallOf = ({ y0, y1 }) => y1 - y0
const big = (stroke, times) => ({ ...stroke, w: times * stroke.w })

test('a strip on a large title is as high as a strip on a small line', () => {
  const size = { wide: 13, high: 20 }
  for (const tool of [LONG, SHORT]) {
    const heights = [1, 2, 4, 8].map((times) => tallOf(layOut([big(mark(tool, 0.1, 0.88, 0.3), times)], { ...right, size })[0].tab))
    assert.ok(heights.every((high) => high <= TALL / size.high + 1e-9 && high >= 0.6 * (TALL / size.high)), heights.join(' '))
    assert.ok(near(heights[2], heights[3]))
  }
})

test('the strip has the same size in centimetres on each page', () => {
  for (const size of [{ wide: 9, high: 14 }, { wide: 21, high: 30 }]) assert.ok(near(tallOf(layOut([mark(SHORT, 0.1, 0.2, 0.3)], { ...right, size })[0].tab) * size.high, TALL))
})

test('the lines of a tight paragraph do not lie on each other', () => {
  const [{ films }] = layOut([0.3, 0.318, 0.336].map((y) => mark(LONG, 0.1, 0.88, y)), right)
  for (const k of [1, 2]) assert.ok(films[k].y0 >= films[k - 1].y1)
})

test('a strip laid twice on a line stays one strip, and both go together', () => {
  for (const again of [0, 0.002]) {
    const [one] = layOut([mark(LONG, 0.1, 0.88, 0.3)], right)
    const runs = layOut([mark(LONG, 0.1, 0.88, 0.3), mark(LONG, 0.1, 0.6, 0.3 + again), mark(LONG, 0.1, 0.88, 0.325)], right)
    assert.deepEqual([runs.length, runs[0].films.length, runs[0].strokes.length], [1, 2, 3])
    assert.ok(near(tallOf(runs[0].tab), tallOf(one.tab)))
  }
})

test('two parts of one line are two films of full height', () => {
  const [{ films }] = layOut([mark(LONG, 0.1, 0.3, 0.3), mark(LONG, 0.5, 0.7, 0.3)], right)
  assert.equal(films.length, 3)
  assert.ok(films.every((film) => tallOf(film) > 0.5 * (TALL / 20)))
})

test('the tab of a vertical line stands at its head', () => {
  const column = { ...mark(LONG, 0.6, 0.6, 0.2), tip: 'across', pts: [0.6, 0.2, 0.6, 0.5, 0.6, 0.8] }
  const [{ films, tab }] = layOut([column], right)
  assert.equal(films.length, 2)
  assert.ok(near(tab.y0, 0.2) && near(tallOf(tab), TALL / 20) && tab.x1 === 1)
})

test('columns beside each other are one strip, and its tab stands where the passage begins', () => {
  const column = (x, from, to) => ({ ...mark(LONG, x, x, from), tip: 'across', pts: [x, from, x, (from + to) / 2, x, to] })
  const step = 1.9 * NIB * column(0, 0, 1).w
  const [run, ...others] = layOut([column(0.6 - step, 0.1, 0.8), column(0.6, 0.4, 0.8), column(0.6 - 2 * step, 0.1, 0.3)], right)
  assert.deepEqual([others.length, run.strokes.length], [0, 3])
  assert.ok(near(run.tab.y0, 0.4))
  assert.equal(layOut([column(0.6, 0.1, 0.8), column(0.6 - 3 * step, 0.1, 0.8)], right).length, 2)
})

test('the tabs of two columns stand one below the other', () => {
  const column = (x) => ({ ...mark(LONG, x, x, 0.2), tip: 'across', pts: [x, 0.2, x, 0.5, x, 0.8] })
  const runs = layOut([column(0.6), { ...column(0.5), c: PINK }, { ...column(0.4), tool: SHORT }], right)
  const tabs = runs.map(({ tab }) => tab).sort((a, b) => a.y0 - b.y0)
  assert.equal(tabs.length, 3)
  for (const k of [1, 2]) assert.ok(tabs[k].y0 >= tabs[k - 1].y1 - 1e-9 && tabs[k].y0 - tabs[k - 1].y1 < 0.2 * (TALL / 20))
  assert.ok(runs.every(({ tab, films, y0 }) => films.includes(tab) && y0 === tab.y0))
})

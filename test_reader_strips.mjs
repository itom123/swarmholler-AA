import { test } from 'node:test'
import assert from 'node:assert/strict'
import { boxOf, isFilm, layOut, LONG, SHORT, shorten, under, widthFor } from './babel/reader/film.js'

const PLACE = 0.66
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

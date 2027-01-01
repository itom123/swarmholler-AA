import { test } from 'node:test'
import assert from 'node:assert/strict'
import { headOf, isLine, openingsOf, partsOf, plainLine, tailOf } from './babel/reader/excerpt.js'

const LINE = 'The lantern of the harbour is what we already carry, the lantern we trim together every evening'

test('a line has four words or six signs', () => {
  assert.deepEqual(['the lantern', 'the lantern burns', 'the lantern burns low', '港口的灯笼', '港口的灯笼啊', 'x '.repeat(900)].map(isLine), [false, false, true, false, true, false])
})

test('a line from the page loses its breaks', () => {
  assert.equal(plainLine('  the lantern\n of   the harbour '), 'the lantern of the harbour')
})

test('words around a quotation are cut between words', () => {
  assert.equal(tailOf('a long way before the line begins', 20), '…the line begins')
  assert.equal(headOf('and then, a long way after the line', 20), 'and then, a long…')
  assert.equal(headOf('and then, a long way', 10), 'and then…')
  assert.deepEqual([tailOf('short', 20), headOf('short', 20)], ['short', 'short'])
  assert.equal(headOf('港口的灯笼是我们每天晚上一起修剪的', 6), '港口的灯笼是…')
})

test('a long quotation keeps its beginning and its end', () => {
  const [before, hit, after] = partsOf({ before: 'She says: ', hit: LINE, after: '. Nobody answers.' }, false)
  assert.equal(hit, 'The lantern of the harbour is what… trim together every evening')
  assert.deepEqual([before, after], ['She says: ', '. Nobody answers.'])
  assert.deepEqual(partsOf({ before: 'a', hit: LINE, after: 'b' }, true), ['', LINE, ''])
})

test('a book is opened at the words that its text has', () => {
  assert.deepEqual(openingsOf(LINE), ['The lantern of the harbour is what', 'The lantern of the', 'trim together every evening'])
  assert.deepEqual(openingsOf('港口的灯笼是我们每天晚上一起修剪的'), ['港口的灯笼是我们每天晚上一起', '港口的灯笼是我', '上一起修剪的'.padStart(7, '晚')])
})

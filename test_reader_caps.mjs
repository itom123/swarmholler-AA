import { test } from 'node:test'
import assert from 'node:assert/strict'
import { evenSizes, isUneven, spotsOf } from './babel/reader/caps.js'
import { blocksOf } from './babel/reader/flow.js'

const PLACE = 0.66
const H = 0.018
const STEP = 0.036
const WIDE = 0.0125

const wordsOf = (items) => {
  const words = { str: '', xs: [], xe: [], lines: [], place: PLACE }
  const add = (text, x0, x1) => { for (let i = 0; i < text.length; i += 1) { words.xs.push(x0 + ((x1 - x0) * i) / text.length); words.xe.push(x0 + ((x1 - x0) * (i + 1)) / text.length) } words.str += text }
  let line = null
  const close = () => { if (!line) return; line.b = words.str.length; words.lines.push(line); add('\n', line.x1, line.x1); line = null }
  for (const { str, x, x1, base, h } of items) {
    if (line && (Math.abs(base - line.base) >= 0.5 * Math.max(h, line.h) || x < line.x1 - 0.6 * line.h)) close()
    if (line && x - line.x1 > 0.0025) add(' ', line.x1, x)
    line ??= { a: words.str.length, b: 0, x0: x, x1: x, y0: 1, y1: 0, base, h: 0, left: false, turned: false }
    if (h > line.h) Object.assign(line, { base, h })
    Object.assign(line, { x1: Math.max(line.x1, x1), y0: Math.min(line.y0, base - 0.74 * h), y1: Math.max(line.y1, base + 0.22 * h) })
    add(str, x, x1)
  }
  close()
  return words
}
const item = (str, base, { x = 0.1, h = H, wide = WIDE } = {}) => ({ str, x, x1: x + str.length * wide * (h / H), base, h })
const settle = (items) => { const words = wordsOf(items); return isUneven(words) ? evenSizes(words, items) : words }
const read = (items) => blocksOf(settle(items))

const REST = ['side by side along the wall while the water moved a little', 'under them and the lamps were lit one by one in the town']
const rest = (from) => REST.map((text, k) => item(text, from + k * STEP))
const BESIDE = ['he harbour was quiet that evening and', 'all of the boats lay without a light', 'under the grey wall of the old church']
const cap = (letter, lines, wide = 0.0125) => item(letter, 0.1 + (lines - 1) * STEP, { h: ((lines - 1) * STEP + 0.66 * H) / 0.66, wide })
const beside = (k, big, text = BESIDE[k]) => item(text, 0.1 + k * STEP, { x: big.x1 + 0.001 })
const WHOLE = `T${BESIDE.join(' ')} ${REST.join(' ')}`

test('a large first letter stands before the first line, wherever the file has it', () => {
  const big = cap('T', 3)
  const [one, two, three] = BESIDE.map((_, k) => beside(k, big))
  for (const order of [[big, one, two, three], [one, big, two, three], [one, two, big, three]]) {
    const blocks = read([...order, ...rest(0.1 + 3 * STEP)])
    assert.deepEqual(blocks.map(({ text }) => text), [WHOLE])
    assert.equal(blocks[0].kind, 'body')
    assert.ok(Math.abs(blocks[0].h / H - 1) < 0.01)
    assert.ok(blocks[0].lines.some(({ initial }) => initial?.y1 - initial?.y0 > 3 * H))
  }
})

test('a large first letter of two lines does not make its line large', () => {
  const big = cap('T', 2)
  const [block, ...others] = read([big, beside(0, big), beside(1, big), ...rest(0.1 + 2 * STEP)])
  assert.equal(others.length, 0)
  assert.equal(block.text, `T${BESIDE[0]} ${BESIDE[1]} ${REST.join(' ')}`)
  assert.ok(Math.abs(block.h / H - 1) < 0.01)
})

test('a line beside a large letter is not the start of a new paragraph', () => {
  const big = cap('T', 3)
  const lines = [beside(0, big, 'he harbour was quiet all day and nobody came.'), beside(1, big, 'Then all of the boats lay there without any'), beside(2, big)]
  const blocks = read([lines[0], big, lines[1], lines[2], ...rest(0.1 + 3 * STEP)])
  assert.equal(blocks.length, 1)
  assert.equal(blocks[0].indent, 0)
})

test('a large letter that is a word stays a word', () => {
  const start = (letter, text) => { const big = cap(letter, 2); return read([big, { ...beside(0, big, text), x: big.x1 + 0.004, x1: big.x1 + 0.004 + text.length * WIDE }, beside(1, big), ...rest(0.1 + 2 * STEP)])[0].text }
  assert.match(start('A', 'few of the boats lay without a light'), /^A few of/)
  assert.match(start('I', 't was quiet that evening in the town'), /^It was/)
  assert.match(start('I', 'am the keeper of the light, he said to'), /^I am the/)
})

test('one large sign in a line does not make its words large', () => {
  const lines = [item('The harbour was quiet that evening and all of the boats lay', 0.1), item('without a light', 0.136), { ...item('∫', 0.15, { h: 0.06 }), x: 0.3, x1: 0.32 }, item('under the wall of the church, and nobody', 0.136, { x: 0.33 }), ...rest(0.172)]
  const words = settle(lines)
  assert.ok(words.lines.every(({ h }) => Math.abs(h / H - 1) < 0.01))
})

test('a page without a large letter is left as it is', () => {
  const lines = [...BESIDE, ...REST].map((text, k) => item(text, 0.1 + k * STEP))
  const plain = wordsOf(lines)
  assert.equal(isUneven(plain), false)
  assert.equal(evenSizes(plain, lines), plain)
  const titled = [item('The Harbour', 0.05, { h: 0.034 }), ...lines]
  assert.equal(evenSizes(wordsOf(titled), titled).lines.length, 6)
})

test('the letters of a file are placed as the page is', () => {
  const viewport = { width: 400, height: 500, scale: 1, convertToViewportPoint: (x, y) => [x, 500 - y] }
  const [spot, ...others] = spotsOf([{ str: 'T', transform: [50, 0, 0, 50, 100, 400] }, { str: ' ', transform: [10, 0, 0, 10, 0, 0] }], viewport, 0.8)
  assert.deepEqual([others.length, spot.x, spot.base, spot.h], [0, 0.25, 0.2, 0.1])
  const [narrow] = spotsOf([{ str: 'T', transform: [50, 0, 0, 50, 100, 400] }], viewport, 1)
  assert.ok(Math.abs(narrow.x - 0.3) < 1e-9 && Math.abs(narrow.base - 0.2) < 1e-9)
})

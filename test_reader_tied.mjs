import { test } from 'node:test'
import assert from 'node:assert/strict'
import { bare, besideLines, boxesOf, drawnAt, layInMargin, locate, locateAll, loosened, marginOf, onWords, readBook } from './babel/reader/tied.js'

const HARBOUR = 'The harbour was quiet when the lamps were lit, and nobody in the long room looked up until the last page had been turned.'
const TIDE = 'Every tide leaves a line of weed on the stones, and every line is read by somebody who has come down early for it.'
const pages = [`Running head 1\n${HARBOUR}\nThe quay\n1 A small note.`, `Running head 2\n${TIDE}\nThe quay`, `Running head 3\n${HARBOUR.slice(0, 40)}\n${TIDE.toUpperCase()}`]
const book = readBook(pages)
const said = (found) => found.pieces.map(({ page, a, b }) => [page, pages[page - 1].slice(a, b)])

test('words are found without their signs, accents and hyphens', () => {
  assert.equal(bare('Ré-\nsumé, “ﬁne”').str, 'resumefine')
  assert.deepEqual(said(locate(book, { t: 'nobody in the LONG room looked' })), [[1, 'nobody in the long room looked']])
})

test('the words around a repeated phrase choose its place', () => {
  assert.deepEqual(said(locate(book, { t: 'The quay', b: 'who has come down early for it.' }))[0][0], 2)
  assert.deepEqual(said(locate(book, { t: 'The quay', a: '1 A small note' }))[0][0], 1)
  assert.equal(locate(book, { t: 'The quay' }), null)
})

test('a passage that runs over a page, its foot and the next head is marked on both pages', () => {
  const [first, second] = ['Nobody had told her that the ferry would not wait for the letters, so she', 'walked the whole length of the pier with her gloves in her hand and sat down.']
  const split = readBook([`Head one\nBefore it. ${first}\n2 A note under the page.`, `Head two\n${second} After it.`])
  const found = locate(split, { t: `${first} ${second}` })
  assert.deepEqual(found.pieces.map(({ page }) => page), [1, 2])
  const words = found.pieces.map(({ page, a, b }) => split.pages[page - 1].slice(a, b)).join(' ')
  assert.ok(words.startsWith('Nobody had told') && words.endsWith('sat down') && !words.includes('Head two') && !words.includes('A note under'), words)
})

test('a passage with a wrong letter is still found, and a strange one is not', () => {
  assert.deepEqual(said(locate(book, { t: TIDE.replace('weed', 'wced') })).map(([page]) => page), [2])
  assert.equal(locate(book, { t: 'Something that this book does not say at all, in no line of it.' }), null)
})

test('words that are gone lead to their neighbours', () => {
  const found = locate(book, { t: 'a sentence that only the tablet has', b: HARBOUR.slice(0, 46) })
  assert.deepEqual([found.isNear, found.pieces[0].page], [true, 1])
})

test('notes keep the order of the tablet when the words alone do not decide', () => {
  const twice = readBook(['One lamp. Alpha beta.', 'Middle words here.', 'One lamp. Gamma delta.'])
  const found = locateAll(twice, [{ t: 'Middle words' }, { t: 'One lamp' }, { t: 'Gamma delta' }])
  assert.deepEqual(found.map(({ pieces }) => pieces[0].page), [2, 3, 3])
})

const typed = (...lines) => {
  const words = { str: '', xs: [], xe: [], lines: [] }
  for (const [text, x0, step, base] of lines) {
    const a = words.str.length
    for (const [k, letter] of [...text].entries()) { words.str += letter; words.xs.push(x0 + k * step); words.xe.push(x0 + (k + 1) * step) }
    words.lines.push({ a, b: words.str.length, x0, x1: x0 + text.length * step, y0: base - 0.02, y1: base + 0.005, base, h: 0.025 })
    words.str += '\n'
    words.xs.push(0)
    words.xe.push(0)
  }
  return words
}
const close = (found, wanted) => found.forEach((value, k) => assert.ok(Math.abs(value - wanted[k]) < 2e-3, `${found} is not ${wanted}`))

test('a line under words goes with them, also when they break over two lines', () => {
  const words = typed(['the quiet', 0.15, 0.02, 0.3], ['harbour then', 0.15, 0.02, 0.34])
  const at = words.str.indexOf('quiet')
  const under = { t: 'quiet harbour', s: [[17, '#000000', [0, 10, 5, 500, 0, 5, 100, 0, 5, 700, 0, 5]]] }
  const [first, second] = onWords(words, { a: at, b: words.str.indexOf(' then') }, under, 0.65)
  close([first.points[0][0], first.points[0][1], first.points.at(-1)[0]], [0.23, 0.3 + 0.1 * 0.025, 0.33])
  close([second.points[0][0], second.points[0][1], second.points.at(-1)[0]], [0.15, 0.34 + 0.1 * 0.025, 0.29])
})

test('a line beside a paragraph has the height of its sentences', () => {
  const words = typed(['first line', 0.15, 0.05, 0.3], ['second line', 0.15, 0.05, 0.34], ['third line', 0.15, 0.05, 0.38])
  const [bar] = besideLines(words, { a: 0, b: words.str.indexOf('\nthird') }, { e: 0, s: [[17, '#000000', [-100, 0, 5, 0, 100, 0]]] }, 0.65)
  close(bar.points.map(([, y]) => y), [0.28, 0.345])
  assert.ok(bar.points[0][0] < 0.15)
})

test('small notes stand in the outer margin beside their sentence and never on each other', () => {
  const words = typed(...Array.from({ length: 30 }, (_, k) => ['x'.repeat(37), 0.11, 0.02, 0.08 + k * 0.028]))
  const [right, left] = [marginOf(words, true), marginOf(words, false)]
  assert.ok(right.left >= 0.85 && right.right <= 1 && left.right <= 0.11)
  const notes = [{ v: 0.3, w: 200, h: 100, s: [] }, { v: 0.31, w: 900, h: 400, s: [] }, { v: 0.99, w: 100, h: 300, s: [] }]
  const laid = layInMargin(notes, right, 0.65)
  for (const [k, one] of laid.entries()) {
    assert.ok(one.x >= right.left - 1e-9 && one.x + one.wide <= right.right + 1e-9 && one.y >= 0 && one.y + one.high <= 1, JSON.stringify(one))
    if (k) assert.ok(one.y >= laid[k - 1].y + laid[k - 1].high)
  }
  close([laid[0].y], [0.28])
  const many = layInMargin(Array.from({ length: 40 }, () => ({ v: 0.5, w: 300, h: 300, s: [] })), right, 0.65)
  assert.ok(many.at(-1).y + many.at(-1).high <= 1 && many[0].y >= 0)
})

test('a large title or a short last line does not move the margin into the print', () => {
  const words = typed(['Harbour', 0.3, 0.05, 0.1], ...Array.from({ length: 12 }, (_, k) => ['x'.repeat(37), 0.11, 0.02, 0.3 + k * 0.028]))
  words.lines[0].h = 0.08
  assert.ok(marginOf(words, true).left >= 0.85)
  const verse = typed(['a short verse', 0.11, 0.02, 0.3], ['42', 0.81, 0.02, 0.33])
  assert.ok(marginOf(verse, true).left >= 0.85)
})

test('ink keeps its shape in the margin, and ink without its words becomes a note', () => {
  const [one] = drawnAt({ s: [[17, '#b33e39', [0, 0, 16, 800, 400, 16]]], x: 0.9, y: 0.2, scale: 0.001 }, 0.65)
  close(one.points[1], [1, 0.2 + 50 * 0.001 * 0.65, 0.002])
  const note = loosened({ t: 'gone', s: [[17, '#000000', [0, 0, 5, 400, 100, 5]]] })
  assert.deepEqual([note.k, note.w, note.h], ['note', 88, 44])
  assert.deepEqual(boxesOf(typed(['a b', 0.1, 0.1, 0.5]), { a: 0, b: 3 }).length, 1)
})

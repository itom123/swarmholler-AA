import assert from 'node:assert/strict'
import test from 'node:test'
import { seek } from './babel/reader/seek.js'

const LINE = 'the lantern of the harbour is not a thing that waits'
const PAGES = ['a lantern stood there', 'nothing here', `quiet words, then ${LINE}`, 'and the lantern of the harbour again', `once more ${LINE}`]

function reading(pages = PAGES, done = pages.length) {
  const told = new Set()
  const text = {
    pages, done,
    get ready() { return this.done >= pages.length },
    hurry() {},
    onRead(listener) { told.add(listener); return () => told.delete(listener) },
    grow(now) { this.done = now; for (const listener of [...told]) listener() },
    find(words, most = 2000) {
      const hits = []
      for (let n = 1; n <= this.done; n += 1) for (let a = pages[n - 1].indexOf(words); a >= 0 && hits.length < most; a = pages[n - 1].indexOf(words, a + 1)) hits.push({ n, a })
      return hits
    },
  }
  const reader = {
    isOpen: true, visit: 1, phase: 'reading', text, search: null, went: null,
    lookFor(q) { this.search = { q, hits: text.find(q) } },
    goToFind(k) { this.went = this.search.hits[k] ?? null },
  }
  const app = { reader, ui: { panelMode: 'book', closePanel() { this.panelMode = null }, syncFinder() {} } }
  return { app, reader, text, told }
}

test('a line opens where it stands first, and the panel makes room', () => {
  const { app, reader, told } = reading()
  seek(app, { line: LINE })
  assert.deepEqual([reader.search.q, reader.went], ['the lantern of the harbour is not', { n: 3, a: 18 }])
  assert.deepEqual([app.ui.panelMode, told.size], [null, 0])
})

test('a known page decides between two places', () => {
  const { app, reader } = reading()
  seek(app, { line: LINE, at: 5 })
  assert.equal(reader.went.n, 5)
})

test('a word goes on being looked for, and the book opens at the one that was found', () => {
  const { app, reader } = reading()
  seek(app, { line: LINE.slice(4), words: 'lantern', at: 3 })
  assert.deepEqual([reader.search.q, reader.search.hits.length, reader.went], ['lantern', 4, { n: 3, a: 22 }])
  const byLine = reading()
  seek(byLine.app, { line: LINE.slice(4), words: 'lantern' })
  assert.deepEqual(byLine.reader.went, { n: 3, a: 22 })
})

test('a page that is still to be read is waited for', () => {
  const { app, reader, text, told } = reading(PAGES, 2)
  seek(app, { line: LINE, at: 3 })
  assert.equal(reader.search, null)
  text.grow(3)
  assert.equal(reader.search, null)
  text.grow(4)
  assert.deepEqual([reader.went.n, told.size], [3, 0])
})

test('a line that is not in the book leaves it at its page', () => {
  const { app, reader, told } = reading()
  seek(app, { line: 'words that nobody has ever written down', at: 2 })
  assert.deepEqual([reader.search, reader.went, told.size], [null, null, 0])
  seek(app, { line: 'words that nobody has ever written down', words: 'lantern', at: 4 })
  assert.equal(reader.went.n, 4)
})

test('the last words of a line find it when its first words are on the page before', () => {
  const { app, reader } = reading(['nothing', 'is not a thing that waits any longer'])
  seek(app, { line: LINE, at: 2 })
  assert.deepEqual([reader.search.q, reader.went.n], ['a thing that waits', 2])
})

test('a book that was put away is left alone', () => {
  const { app, reader, text, told } = reading(PAGES, 1)
  seek(app, { line: LINE })
  reader.visit = 2
  text.grow(5)
  assert.deepEqual([reader.search, told.size], [null, 0])
})

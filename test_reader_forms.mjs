import { test } from 'node:test'
import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'

const FAKES = {
  leaves: `
    export const fromOf = () => 1
    export const firstInside = () => 1
    export const spreadOf = (_, page) => Math.floor(page / 2)
    export const onRight = (_, page) => page % 2 === 1
    export const startOf = (book) => (book.rtl ? Math.ceil(book.pages / 2) : 0)
    export const pagesAt = (_, pages, spread) => ({ left: spread ? 2 * spread : null, right: 2 * spread < pages ? 2 * spread + 1 : null })`,
  pdfdoc: 'export const openBookPdf = async (id, { turned }) => { const doc = { pages: turned ? made.files[id].toReversed() : made.files[id], read: 0, open: true, destroy() { doc.open = false } }; made.opened.push(doc); return doc }',
  text: `export const readPage = async (doc, page) => { doc.read += 1; return { str: doc.pages[page - 1] ?? '' } }`,
  account: 'export const call = (...asked) => made.answer(...asked)',
  realm: 'export const wait = async () => { made.waits += 1 }',
}
const FAKED = { '../js/leaves.js': 'leaves', '../js/pdfdoc.js': 'pdfdoc', '../js/text.js': 'text', './account.js': 'account', './realm.js': 'realm' }
const made = (globalThis.made = { opened: [], files: {}, waits: 0, answer: null })

registerHooks({
  resolve: (specifier, context, next) => (FAKED[specifier] ? { url: `fake:${FAKED[specifier]}`, shortCircuit: true } : next(specifier, context)),
  load: (url, context, next) => (url.startsWith('fake:') ? { format: 'module', source: FAKES[url.slice(5)], shortCircuit: true } : next(url, context)),
})

const { itemOf, isPages, otherOf, pagesOf } = await import('./babel/reader/forms.js')
const { pageWith, probesOf, samePlace } = await import('./babel/reader/passage.js')
const { asPages, follow, isLooked, isOver } = await import('./babel/reader/print.js')

const SYLLABLES = ['ba', 'ro', 'ti', 'lu', 'ne', 'sha', 'mor', 'el', 'ka', 'vin', 'do', 'per']
function story(count, seed = 7) {
  let state = seed
  const next = (below) => { state = (state * 48271) % 2147483647; return state % below }
  return Array.from({ length: count }, () => Array.from({ length: 1 + next(3) }, () => SYLLABLES[next(SYLLABLES.length)]).join(''))
}

function setIn(words, perPage, { head = null, perLine = 10 } = {}) {
  const pages = []
  for (let k = 0; k < words.length; k += perPage) {
    const lines = []
    for (let j = k; j < Math.min(k + perPage, words.length); j += perLine) lines.push(words.slice(j, Math.min(j + perLine, k + perPage)).join(' '))
    pages.push([...(head ? [head] : []), ...lines, ...(head ? [String(pages.length + 1)] : [])].join('\n'))
  }
  return pages
}
const fileOf = async (id) => ({ arrayBuffer: async () => id })
const bookOf = (id, more) => ({ id, pages: made.files[id].length, spread: 0, ...more })
const firstWords = (page) => page.split('\n').slice(1, 3).join(' ').split(' ').slice(0, 8).join(' ')
const flat = (page) => page.split('\n').slice(1, -1).join(' ')

test('the two forms of an item have names of their own', () => {
  assert.deepEqual(['a', 'a.pages'].map((id) => [isPages(id), itemOf(id), pagesOf(id), otherOf(id)]), [[false, 'a', 'a.pages', 'a.pages'], [true, 'a', 'a.pages', 'a']])
})

test('the other form opens at the same words, whatever the size of its pages', async () => {
  const words = story(40_000)
  made.files = { 'a': setIn(words, 320, { head: 'THE QUIET QUARRY' }), 'a.pages': setIn(words, 210, { head: 'Chapter one' }) }
  for (const [from, to] of [['a', 'a.pages'], ['a.pages', 'a']]) {
    for (const spread of [1, 7, 20, 41, 60]) {
      const before = bookOf(from, { spread })
      const start = firstWords(made.files[from][2 * spread - 1])
      const { spread: there, side } = await samePlace(before, bookOf(to), fileOf)
      const open = [2 * there, 2 * there + 1].map((page) => flat(made.files[to][page - 1] ?? '')).join(' ')
      assert.ok(open.includes(start.split(' ').slice(0, 4).join(' ')), `${from} ${spread} opens at ${there}`)
      assert.equal(side, undefined)
    }
  }
  assert.ok(made.opened.every(({ open }) => !open))
  assert.ok(Math.max(...made.opened.map(({ read }) => read)) < 20)
})

test('on a phone the page itself is found, not only its spread', async () => {
  const words = story(12_000)
  made.files = { 'a': setIn(words, 300, { head: 'A' }), 'a.pages': setIn(words, 300, { head: 'B' }) }
  assert.deepEqual(await samePlace(bookOf('a', { spread: 9, side: 1 }), bookOf('a.pages'), fileOf), { spread: 9, side: 1 })
  assert.deepEqual(await samePlace(bookOf('a', { spread: 9, side: 0 }), bookOf('a.pages'), fileOf), { spread: 9, side: 0 })
})

test('a page without words is found by its neighbours', async () => {
  const words = story(12_000)
  const plates = ['', '', '', '', '', '', '', '', '', '']
  made.files = { 'a': setIn(words, 300, { head: 'A' }), 'a.pages': [...plates, ...setIn(words, 300, { head: 'B' })] }
  made.files.a[19] = ''
  assert.deepEqual(await samePlace(bookOf('a', { spread: 10 }), bookOf('a.pages'), fileOf), { spread: 15 })
})

test('a book that was not begun stays at its beginning', async () => {
  made.files = { 'a': setIn(story(3000), 300), 'a.pages': setIn(story(3000), 200) }
  assert.deepEqual(await samePlace(bookOf('a', { spread: 0 }), bookOf('a.pages'), fileOf), { spread: 0 })
})

test('without common words the share of the book counts', async () => {
  made.files = { 'a': setIn(story(12_000), 300), 'a.pages': Array.from({ length: 81 }, () => '') }
  const { spread } = await samePlace(bookOf('a', { spread: 10 }), bookOf('a.pages'), fileOf)
  assert.ok(Math.abs(spread / 40.5 - 10 / 20) < 0.02, String(spread))
})

test('a book that is read from the right keeps its place too', async () => {
  const words = story(12_000)
  const told = setIn(words, 300, { head: 'A' })
  const printed = setIn(words, 200, { head: 'B' })
  made.files = { 'a': told.toReversed(), 'a.pages': printed }
  const { spread } = await samePlace(bookOf('a', { rtl: true, spread: 16 }), bookOf('a.pages', { rtl: true, turned: printed.length }), fileOf)
  const open = [2 * spread + 1, 2 * spread].map((page) => flat(printed[printed.length - page])).join(' ')
  assert.ok(open.includes(firstWords(told[40 - 33])), String(spread))
})

test('a slow book does not keep the reader waiting', async () => {
  const seen = []
  const began = performance.now()
  assert.equal(await pageWith(['zz'], async (page) => { seen.push(page); await new Promise((done) => setTimeout(done, 10)); return 'aa' }, 50, 1000, 60), null)
  assert.ok(performance.now() - began < 1000)
  assert.deepEqual(seen.slice(0, 3), [50, 51, 49])
})

test('running heads and numbers are not taken for the words of a page', () => {
  const page = ['THE SAME HEAD', ...setIn(story(300), 300)[0].split('\n'), '17'].join('\n')
  const probes = probesOf(page)
  assert.ok(probes.length > 3 && probes.every((probe) => probe.length === 24 && !probe.includes('samehead') && !probe.includes('17')))
  assert.deepEqual(probesOf('17'), [])
})

test('the print is followed until it is ready, and its share is told', async () => {
  const states = [{ state: 'coming', share: 0.2 }, Object.assign(new Error('The library sleeps.'), { status: 502 }), { state: 'coming', share: 0.7 }, { state: 'ready', size: 5, pages: 3 }]
  made.answer = async () => { const next = states.shift(); if (next instanceof Error) throw next; return next }
  const told = []
  assert.equal((await follow('a', { state: 'unknown' }, isOver, { say: (share) => told.push(share) })).state, 'ready')
  assert.deepEqual([told, states.length], [[0.2, 0.2, 0.7], 0])
})

test('a refusal and a reader who left end the wait', async () => {
  made.answer = async () => { throw Object.assign(new Error('Gone.'), { status: 404 }) }
  await assert.rejects(follow('a', { state: 'coming', share: 0 }, isOver), /Gone/)
  await assert.rejects(follow('a', { state: 'coming', share: 0 }, isOver, { signal: AbortSignal.abort(new Error('left')) }), /left/)
  assert.deepEqual([['unknown', false, false], ['coming', true, false], ['text', true, true], ['off', true, true]].map(([state, looked, over]) => [isLooked({ state }) === looked, isOver({ state }) === over]), Array(4).fill([true, true]))
})

test('the print is a PDF of its own beside the text', () => {
  const item = { id: 'a', title: 'T', ext: 'epub', name: 'made-up.EPUB', size: 9, rtl: false, ahead: {} }
  assert.deepEqual(asPages(item, { size: 5, rightToLeft: true }), { ...item, id: 'a.pages', ext: 'pdf', name: 'made-up', size: 5, rtl: true, ahead: undefined })
})

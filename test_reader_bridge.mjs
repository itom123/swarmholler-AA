import { afterEach, beforeEach, test } from 'node:test'
import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'

const FAKES = {
  'engine-store': `
    export const books = new Map(), marks = new Map(), log = []
    export const listBooks = async () => [...books.values()]
    export const putBook = async (book) => { books.set(book.id, book) }
    export const getMarks = async (id) => new Map(marks.get(id) ?? [])
    export const turnBook = async (book, next) => { books.set(book.id, book); marks.set(book.id, new Map(next)) }
    export const deleteBook = async (id) => { books.delete(id); marks.delete(id); log.push('deleted ' + id) }`,
  realm: 'export const host = { account: 7, tooMuch: () => { host.told = (host.told ?? 0) + 1 } }',
  files: 'export const removed = []; export const remove = async (id) => { removed.push(id) }',
}
registerHooks({
  resolve(specifier, context, next) {
    if (specifier === '../js/store.js?engine') return { url: 'fake:engine-store', shortCircuit: true }
    if (context.parentURL?.includes('/babel/reader/') && ['./realm.js', './files.js'].includes(specifier)) return { url: `fake:${specifier.slice(2, -3)}`, shortCircuit: true }
    return next(specifier, context)
  },
  load(url, context, next) {
    return url.startsWith('fake:') ? { format: 'module', source: FAKES[url.slice(5)], shortCircuit: true } : next(url, context)
  },
})

const kept = new Map()
globalThis.localStorage = { getItem: (key) => kept.get(key) ?? null, setItem: (key, value) => { kept.set(key, value) } }
globalThis.document = { cookie: 'babel_csrf=made-up' }

const engine = await import('fake:engine-store')
const { host } = await import('fake:realm')
const files = await import('fake:files')
const { download, PIECE, Source } = await import('./babel/reader/source.js')
let round = 0
let place
let asked
let answer

beforeEach(async () => {
  for (const store of [kept, engine.books, engine.marks]) store.clear()
  engine.log.length = files.removed.length = 0
  delete host.told
  asked = []
  answer = () => ({ body: { ok: true, revision: 1 } })
  globalThis.fetch = async (url, how = {}) => {
    const request = { url, method: how.method, headers: how.headers, body: how.body && JSON.parse(how.body) }
    asked.push(request)
    const { status = 200, body } = await answer(request)
    return { ok: status < 300, status, json: async () => body }
  }
  round += 1
  place = await import(`./babel/reader/place.js?round=${round}`)
})

const timers = []
const { setTimeout: later } = globalThis
globalThis.setTimeout = (job, ms) => { const timer = later(job, ms); timers.push(timer); return timer }
afterEach(() => { for (const timer of timers.splice(0)) clearTimeout(timer) })

const book = (more = {}) => ({ id: 'a', pages: 100, spread: 3, openedAt: 1000, outline: ['long'], ...more })
const record = (more = {}, own = {}) => ({ id: 'a', revision: 2, removed: false, at: 5000, marksTag: null, book: { pages: 100, spread: 30, openedAt: 2000, ...own }, ...more })
const stroke = (n) => [{ tool: 'yellow', pts: [n, n] }]

function remote(size) {
  const whole = Uint8Array.from({ length: size }, (_, i) => i % 251)
  const ranges = []
  globalThis.fetch = async (url, { headers }) => {
    const [begin, end] = headers.Range.match(/\d+/g).map(Number)
    ranges.push([begin, end + 1])
    return { status: 206, blob: async () => new Blob([whole.slice(begin, end + 1)]) }
  }
  return { whole, ranges, source: new Source({ size, url: '/book' }) }
}

test('a book is fetched in whole pieces, each one once', async () => {
  const { whole, ranges, source } = remote(PIECE * 3 + 100)
  assert.deepEqual(await source.read(PIECE - 10, PIECE + 10), whole.slice(PIECE - 10, PIECE + 10))
  assert.deepEqual(ranges, [[0, PIECE * 2]])
  assert.deepEqual(await source.read(5, PIECE * 3 + 100), whole.slice(5))
  assert.deepEqual(ranges.slice(1), [[PIECE * 2, PIECE * 3 + 100]])
  await source.read(0, 50)
  assert.equal(ranges.length, 2)
})

test('the rest of a book follows without a piece coming twice', async () => {
  const { whole, ranges, source } = remote(PIECE * 40 + 9)
  await source.read(PIECE * 20, PIECE * 21)
  const [blob] = await Promise.all([source.whole(), source.read(PIECE * 39, PIECE * 40 + 9)])
  assert.deepEqual(new Uint8Array(await blob.arrayBuffer()), whole)
  assert.equal(ranges.reduce((sum, [begin, end]) => sum + end - begin, 0), whole.length)
  assert.equal(source.pieces.size, 0)
})

test('once the whole book is here, nothing more is fetched', async () => {
  const { whole, ranges, source } = remote(PIECE + 7)
  source.arrive(new Blob([whole]))
  assert.deepEqual(await source.read(PIECE - 3, PIECE + 7), whole.slice(PIECE - 3))
  assert.equal(ranges.length, 0)
})

test('a refused piece fails at once and can be asked for again', async () => {
  const { whole, source } = remote(PIECE)
  const good = globalThis.fetch
  globalThis.fetch = async () => ({ status: 404 })
  await assert.rejects(source.read(0, 10), /404/)
  globalThis.fetch = good
  assert.deepEqual(await source.read(0, 10), whole.slice(0, 10))
})

test('a download that began early is used, and a failed one is not', async () => {
  const answer = (text) => new Response(text, { headers: { 'Content-Length': String(text.length) } })
  const asked = []
  globalThis.fetch = async (url) => { asked.push(url); return answer('fresh') }
  const shares = []
  const text = async (ahead) => (await download('/book', 5, (share) => shares.push(share), { ahead })).text()
  assert.equal(await text(Promise.resolve(answer('early'))), 'early')
  assert.deepEqual([asked, shares.at(-1)], [[], 1])
  assert.equal(await text(Promise.reject(new Error('offline'))), 'fresh')
  assert.equal(await text(undefined), 'fresh')
  assert.equal(asked.length, 2)
})

test('marks survive the way to the account and back, and equal marks have one tag', async () => {
  const marks = new Map([[12, stroke(0.5)], [3, stroke(0.25)], [4, []]])
  const packed = await place.packMarks(marks)
  assert.deepEqual(await place.unpackMarks(packed.data), new Map([[3, stroke(0.25)], [12, stroke(0.5)]]))
  assert.equal((await place.packMarks(new Map([[3, stroke(0.25)], [12, stroke(0.5)]]))).tag, packed.tag)
  assert.notEqual((await place.packMarks(new Map([[3, stroke(0.26)]]))).tag, packed.tag)
  assert.deepEqual(await place.packMarks(new Map()), { tag: null, data: null })
})

test('a page turn sends the place only, a note sends the marks once', async () => {
  engine.marks.set('a', new Map([[1, stroke(1)]]))
  place.note(book())
  assert.equal(await place.flush(), true)
  assert.equal(asked[0].headers['X-Library-Account'], '7')
  assert.deepEqual(asked[0].body, { base: 0, book: { pages: 100, spread: 3, openedAt: 1000 } })
  answer = () => ({ body: { ok: true, revision: 2 } })
  place.noteMarks('a')
  await place.flush()
  assert.equal(asked[1].body.base, 1)
  assert.equal(typeof asked[1].body.marks.data, 'string')
  place.noteMarks('a')
  await place.flush()
  assert.equal('marks' in asked[2].body, false)
})

test('what could not be sent stays marked, also after a reload', async () => {
  answer = () => ({ status: 500, body: null })
  place.note(book())
  assert.equal(await place.flush(), false)
  const again = await import(`./babel/reader/place.js?reload=${round}`)
  assert.equal(again.allSent(), false)
})

test('a newer place from another device is taken over, the contents stay', async () => {
  place.know([book()])
  assert.equal(await place.settle(record()), true)
  assert.deepEqual(place.bookOf('a'), { id: 'a', pages: 100, spread: 30, openedAt: 2000, outline: ['long'] })
  assert.equal(await place.settle(record()), false)
})

test('two devices read at once: the later place wins and no bookmark is lost', async () => {
  place.note(book({ openedAt: 3000, bookmarks: [3] }))
  const answers = [{ status: 409, body: { error: { code: 'changed' }, record: record({}, { bookmarks: [9] }) } }, { body: { ok: true, revision: 3 } }]
  answer = () => answers.shift()
  assert.equal(await place.flush(), true)
  assert.equal(asked[1].body.base, 2)
  assert.deepEqual([asked[1].body.book.spread, asked[1].body.book.bookmarks], [3, [3, 9]])
})

test('marks from both devices are kept, page by page', async () => {
  const theirs = await place.packMarks(new Map([[1, stroke(1)], [2, stroke(2)]]))
  engine.marks.set('a', new Map([[2, stroke(20)], [3, stroke(30)]]))
  place.note(book({ openedAt: 3000 }), true)
  const newer = { ...record({ marksTag: theirs.tag }), marks: theirs.data }
  const answers = [{ status: 409, body: { error: { code: 'changed' }, record: newer } }, { body: newer }, { body: { ok: true, revision: 3 } }]
  answer = () => answers.shift()
  await place.flush()
  assert.deepEqual(await place.unpackMarks(asked[2].body.marks.data), new Map([[1, stroke(1)], [2, stroke(20)], [3, stroke(30)]]))
})

test('a removed book goes, unless it was read here afterwards', async () => {
  place.note(book({ openedAt: 1000 }))
  await place.settle(record({ removed: true, book: {} }))
  assert.deepEqual(engine.log, ['deleted a'])
  place.note(book({ openedAt: 9000 }))
  await place.settle(record({ removed: true, book: {} }))
  assert.equal(engine.log.length, 1)
  assert.equal(place.allSent(), false)
})

test('a book is dropped only when the library says that the item is gone', async () => {
  place.note(book())
  answer = () => ({ status: 404, body: { error: { code: 'not_found' } } })
  await place.flush()
  assert.deepEqual(engine.log, [])
  answer = () => ({ status: 404, body: { error: { code: 'no_item' } } })
  await place.flush()
  assert.deepEqual(engine.log, ['deleted a'])
})

test('an empty answer from the account brings the shelf back to it', async () => {
  engine.books.set('a', book())
  answer = ({ method }) => (method === 'GET' ? { body: { books: [] } } : { body: { ok: true, revision: 1 } })
  assert.equal(await place.pull(), false)
  assert.equal(await place.flush(), true)
  assert.deepEqual(asked.map(({ method }) => method), ['GET', 'PUT'])
  assert.deepEqual(engine.log, [])
})

test('a text that was set in another way is fetched again', async () => {
  place.know([book({ text: { style: 'novel' } })])
  await place.settle(record({}, { text: { style: 'pocket' } }))
  assert.deepEqual(files.removed, ['a'])
  assert.equal(place.alike(book(), book({ turned: 100, pages: 99 })), true)
  assert.equal(place.alike(book(), book({ pages: 99 })), false)
})

test('notes that are too large stay here and hold back the clean-up', async () => {
  engine.marks.set('a', new Map([[1, stroke(1)]]))
  place.note(book(), true)
  answer = ({ body }) => ('marks' in body ? { status: 413, body: { error: { code: 'too_large' } } } : { body: { ok: true, revision: 1 } })
  assert.equal(await place.flush(), false)
  assert.deepEqual(asked.map(({ body }) => 'marks' in body), [true, false])
  assert.equal(host.told, 1)
})

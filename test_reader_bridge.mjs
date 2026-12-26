import { test } from 'node:test'
import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'

registerHooks({
  resolve(specifier, context, next) {
    return specifier === './realm.js' ? { url: 'fake:realm', shortCircuit: true } : next(specifier, context)
  },
  load(url, context, next) {
    return url === 'fake:realm' ? { format: 'module', source: 'export const host = { account: 7 }', shortCircuit: true } : next(url, context)
  },
})
globalThis.document = { cookie: 'babel_csrf=made-up' }

const { download, PIECE, Source } = await import('./babel/reader/source.js')
const account = await import('./babel/reader/account.js')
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

test('a download that began early is used once, and a failed one is not', async () => {
  const answer = (text) => new Response(text, { headers: { 'Content-Length': String(text.length) } })
  const asked = []
  globalThis.fetch = async (url) => { asked.push(url); return answer('fresh') }
  const shares = []
  const text = async (ahead) => (await download('/book', 5, (share) => shares.push(share), { ahead })).text()
  const early = Promise.resolve(answer('early'))
  assert.equal(await text(early), 'early')
  assert.deepEqual([asked, shares.at(-1)], [[], 1])
  assert.equal(await text(early), 'fresh')
  assert.equal(await text(Promise.reject(new Error('offline'))), 'fresh')
  assert.equal(await text(undefined), 'fresh')
  assert.equal(asked.length, 3)
})

test('marks survive the way to the account and back, and equal marks have one tag', async () => {
  const marks = new Map([[12, stroke(0.5)], [3, stroke(0.25)], [4, []]])
  const packed = await account.packMarks(marks)
  assert.deepEqual(await account.unpackMarks(packed.data), new Map([[3, stroke(0.25)], [12, stroke(0.5)]]))
  assert.equal((await account.packMarks(new Map([[3, stroke(0.25)], [12, stroke(0.5)]]))).tag, packed.tag)
  assert.notEqual((await account.packMarks(new Map([[3, stroke(0.26)]]))).tag, packed.tag)
  assert.deepEqual(await account.packMarks(new Map()), { tag: null, data: null })
})

test('a request names its account and gives back the refusal with its record', async () => {
  const asked = []
  globalThis.fetch = async (url, how) => {
    asked.push([url, how.method, how.headers['X-Library-Account'], how.headers['X-CSRF-Token']])
    return { ok: false, status: 409, json: async () => ({ error: { code: 'changed', message: 'Read elsewhere.' }, record: { id: 'a' } }) }
  }
  await assert.rejects(account.ask('PUT', '/a', { base: 1 }), { message: 'Read elsewhere.', status: 409, code: 'changed', record: { id: 'a' } })
  assert.deepEqual(asked, [['/api/v2/reading/a', 'PUT', '7', 'made-up']])
})

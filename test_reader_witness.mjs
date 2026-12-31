import { test } from 'node:test'
import assert from 'node:assert/strict'

globalThis.window = { parent: { libraryReader: { account: 7 } }, innerWidth: 1200, addEventListener() {} }
globalThis.Document = class { get hidden() { return false } }
globalThis.document = { cookie: 'babel_csrf=test-token', hidden: false, addEventListener() {} }
globalThis.IDBFactory = class {
  open() {
    const store = { put() { const trial = {}; queueMicrotask(() => trial.onsuccess?.()); return trial } }
    const database = { createObjectStore() {}, transaction() { return { objectStore() { return store } } } }
    const request = { result: database }
    queueMicrotask(() => { request.onupgradeneeded?.(); request.onsuccess?.() })
    return request
  }
}
globalThis.indexedDB = new globalThis.IDBFactory()
globalThis.Storage = class { getItem() {} setItem() {} removeItem() {} }
Object.defineProperty(globalThis, 'navigator', { value: { connection: { saveData: false } }, configurable: true })
globalThis.fetch = async () => ({ ok: true, json: async () => ({ accepted: 1 }) })

const witness = await import('./babel/reader/witness.js')

const wait = () => new Promise((done) => setTimeout(done, 10))
const numbers = { lines: 4, touching: 0, giant: 0, tiny: 0, outside: 0, left: 0, lost: 0 }
const measure = (sheet, blocks) => ({ ...numbers, lines: sheet.lines ?? blocks.length })

test('saw returns without doing measure work in the reader call', { concurrency: false }, async () => {
  witness.reset()
  let measured = 0
  witness.connect(() => ({ item: 'book-0001', sha256: 'ab'.repeat(32), visit: 3, to: 'fr', layout: 'place', shape: 'desk', reader: 'reader' }), {
    enabled: true,
    measure: (...args) => { measured += 1; return measure(...args) },
    isSuspicious: () => false,
  })
  const started = performance.now()
  witness.saw({ n: 1, sheet: { lines: 4 }, blocks: [{ id: 1 }], picture: null })
  const elapsed = performance.now() - started
  assert.ok(elapsed < 500, `${elapsed} ms`)
  assert.equal(measured, 0)
  await wait()
  assert.equal(measured, 1)
  witness.saw({ n: 1, sheet: { lines: 4 }, blocks: [{ id: 1 }], picture: null })
  witness.saw({ n: 2, sheet: { lines: 4 }, blocks: [{ id: 1 }], picture: null, piece: { x0: 0 } })
  await wait()
  await witness.flush()
})

test('saw keeps separate visits and sends one page batch', { concurrency: false }, async () => {
  witness.reset()
  const requests = []
  globalThis.fetch = async (address, init) => {
    requests.push({ address, body: JSON.parse(init.body), init })
    return { ok: true, json: async () => ({ accepted: 1 }) }
  }
  let visit = 1
  witness.connect(() => ({ item: 'book-0002', sha256: 'cd'.repeat(32), visit, to: 'de', layout: 'both', shape: 'phone', reader: 'reader' }), {
    enabled: true,
    measure,
    isSuspicious: () => false,
  })
  witness.saw({ n: 7, sheet: {}, blocks: [], picture: null })
  await wait()
  visit = 2
  witness.saw({ n: 7, sheet: {}, blocks: [], picture: null })
  await wait()
  await witness.flush()
  assert.equal(requests.length, 1)
  assert.deepEqual(Object.keys(requests[0].body.pages[0]), ['item', 'page', 'to', 'layout', 'shape', 'numbers'])
  assert.deepEqual(requests[0].body.pages.map(({ page }) => page), [7, 7])
  assert.equal(requests[0].init.keepalive, false)
  assert.equal(requests[0].init.headers['X-CSRF-Token'], 'test-token')
  assert.equal(requests[0].address.includes('csrf'), false)
  witness.saw({ n: 8, sheet: {}, blocks: [], picture: null })
  await wait()
  await witness.flush(true)
  assert.equal(requests[1].init.keepalive, true)
  witness.reset()
})

test('dress work has the same immediate result when witness work throws, hangs or is off', { concurrency: false }, async () => {
  const input = { n: 8, sheet: { lines: 4 }, blocks: [{ id: 1 }], picture: null }
  let measured = 0
  for (const measure of [() => { throw new Error('bad') }, () => new Promise(() => {})]) {
    witness.reset()
    witness.connect(() => ({ item: 'book-0003', sha256: 'ef'.repeat(32), visit: 1, to: 'fr', layout: 'place', shape: 'desk', reader: 'reader' }), {
      enabled: true,
      measure: (...args) => { measured += 1; return measure(...args) },
      isSuspicious: () => false,
    })
    const started = performance.now()
    witness.saw(input)
    assert.ok(performance.now() - started < 500)
    await wait()
  }
  witness.reset()
  witness.connect(() => ({ item: 'book-0004', sha256: '01'.repeat(32), visit: 1, to: 'fr', layout: 'place', shape: 'desk', reader: 'reader' }), {
    enabled: false,
    measure: () => { measured += 1; return numbers },
    isSuspicious: () => false,
  })
  witness.saw(input)
  await wait()
  assert.equal(measured, 2)
  witness.reset()
})

test('a report that the server refuses is not sent again', { concurrency: false }, async () => {
  witness.reset()
  let asked = 0
  globalThis.fetch = async () => { asked += 1; return { ok: false, status: 429, json: async () => ({}) } }
  witness.connect(() => ({ item: 'book-0005', visit: 1, to: 'fr', layout: 'place', shape: 'desk' }), { enabled: true, measure, isSuspicious: () => false })
  witness.saw({ n: 1, sheet: {}, blocks: [], picture: null })
  await wait()
  await witness.flush()
  await witness.flush()
  assert.equal(asked, 1)
  witness.reset()
})

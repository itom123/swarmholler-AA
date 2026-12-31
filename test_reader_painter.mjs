import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'
import { test } from 'node:test'

const FAKES = {
  engine: `
    export class PDFDataRangeTransport { constructor(length) { this.length = length; this.came = [] } onDataRange(begin, bytes) { this.came.push([begin, bytes]) } }
    export const getDocument = (options) => options`,
  painter: `
    export class Painter {
      constructor(worker) { this.worker = worker }
      ask(what, how) { this.worker.postMessage({ id: 1, what, ...how }); return 'asked' }
      leave() { this.worker = null }
    }`,
}
const FAKED = { '../vendor/pdfjs/pdf.min.mjs?engine': 'engine', '../js/painter.js': 'painter' }
registerHooks({
  resolve: (specifier, context, next) => (FAKED[specifier] ? { url: `fake:${FAKED[specifier]}`, shortCircuit: true } : next(specifier, context)),
  load: (url, context, next) => (url.startsWith('fake:') ? { format: 'module', source: FAKES[url.slice(5)], shortCircuit: true } : next(url, context)),
})

const thread = new EventTarget()
globalThis.self = thread
const inWorker = await import('./babel/reader/pdf.js?worker')
globalThis.document = {}
globalThis.self = { addEventListener: () => assert.fail('the page listens for books that are lent') }
const { inPieces } = await import('./babel/reader/pdf.js')
const { Painter } = await import('../js/painter.js')
await import('./babel/reader/painter.js')

const whole = Uint8Array.from({ length: 5000 }, (_, k) => k % 251)
const reads = []
const book = (read = async (begin, end) => { reads.push([begin, end]); return whole.slice(begin, end) }) => ({ size: 30e6, read, refuse(failure) { this.refused = failure.message } })

function hired() {
  const seen = []
  const painter = new Painter({ postMessage: (message, over) => thread.dispatchEvent(new MessageEvent('message', { data: structuredClone(message, { transfer: over }) })) })
  const listen = ({ data }) => seen.push(data)
  thread.addEventListener('message', listen)
  return { painter, seen, end: () => { painter.leave(); thread.removeEventListener('message', listen) } }
}

const opened = async (file) => inWorker.getDocument({ data: new Uint8Array(await file.arrayBuffer()), worker: 'own' })

test('a painter gets a large book as pieces, and never the book itself', async () => {
  const { painter, seen, end } = hired()
  const file = inPieces('a-book', book())
  assert.equal(file.size, 30e6)
  assert.equal(painter.ask('open', { file, turned: true }), 'asked')
  assert.deepEqual(seen.map(({ what, turned }) => [what, turned]), [['open', true]])
  assert.ok(seen[0].file.size < 120)
  const { range, rangeChunkSize, worker, data } = await opened(seen[0].file)
  assert.deepEqual([range.length, rangeChunkSize, worker, data], [30e6, 32 * 1024, 'own', undefined])
  await Promise.all([range.requestDataRange(100, 300), range.requestDataRange(4000, 4100)])
  assert.deepEqual(range.came, [[100, whole.slice(100, 300)], [4000, whole.slice(4000, 4100)]])
  assert.deepEqual(reads, [[100, 300], [4000, 4100]])
  end()
})

test('a small book goes to the painter as it is', async () => {
  const { painter, seen, end } = hired()
  painter.ask('open', { file: new Blob([whole]) })
  painter.ask('page', { n: 3 })
  assert.deepEqual(seen.map(({ what }) => what), ['open', 'page'])
  assert.deepEqual((await opened(seen[0].file)).data, whole)
  end()
})

test('a piece that is refused is told to the book, unless the painter has left', async () => {
  const said = []
  const { warn } = console
  console.warn = (...words) => said.push(words.join(' '))
  let refuse
  for (const isGone of [false, true]) {
    const { painter, seen, end } = hired()
    const source = book(() => new Promise((_done, failed) => { refuse = () => failed(new Error('HTTP 404')) }))
    painter.ask('open', { file: inPieces('a-book', source) })
    const { range } = await opened(seen[0].file)
    const asked = range.requestDataRange(0, 10)
    await new Promise((done) => { setTimeout(done, 20) })
    if (isGone) end()
    refuse()
    if (!isGone) await asked
    await new Promise((done) => { setTimeout(done, 20) })
    assert.deepEqual([source.refused, range.came], [isGone ? undefined : 'HTTP 404', []])
    end()
  }
  console.warn = warn
  assert.deepEqual(said, ['book HTTP 404'])
})

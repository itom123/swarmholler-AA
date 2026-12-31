export const PIECE = 256 * 1024
const LENT_PIECE = 32 * 1024
const RUN = 16
const PAUSES = [300, 1000, 3000, 8000]

const sleep = (ms) => new Promise((done) => setTimeout(done, ms))
const upTo = (first, last) => Array.from({ length: last - first }, (_, i) => first + i)
const bytesOf = async (blob) => new Uint8Array(await blob.arrayBuffer())

async function part(url, begin, end, priority) {
  for (let tries = 0; ; tries += 1) {
    try {
      const answer = await fetch(url, { headers: { Range: `bytes=${begin}-${end - 1}` }, credentials: 'same-origin', priority })
      if (answer.status !== 206) throw Object.assign(new Error(`HTTP ${answer.status}`), { final: answer.status < 500 })
      const blob = await answer.blob()
      if (blob.size !== end - begin) throw new Error('A part of the book is missing.')
      return blob
    } catch (failure) {
      if (failure.final) throw failure
      await sleep(PAUSES[Math.min(tries, PAUSES.length - 1)])
    }
  }
}

export class Source {
  constructor({ size, url = null, blob = null }) {
    this.size = size
    this.piece = PIECE
    this.url = url
    this.blob = blob
    this.pieces = new Map()
    this.count = Math.ceil(size / PIECE)
    this.refused = new Promise((_done, refuse) => { this.refuse = refuse })
    this.refused.catch(() => {})
  }

  fetched(first, last, priority) {
    const missing = []
    for (const n of upTo(first, last)) {
      if (this.pieces.has(n)) continue
      const run = missing.at(-1)
      if (run?.[1] === n) run[1] = n + 1
      else missing.push([n, n + 1])
    }
    for (const [from, to] of missing) {
      const run = part(this.url, from * PIECE, Math.min(this.size, to * PIECE), priority)
      for (const n of upTo(from, to)) this.pieces.set(n, run.then((blob) => blob.slice((n - from) * PIECE, (n - from + 1) * PIECE)))
      run.catch(() => upTo(from, to).forEach((n) => this.pieces.delete(n)))
    }
    return Promise.all(upTo(first, last).map((n) => this.pieces.get(n)))
  }

  async read(begin, end) {
    if (this.blob) return bytesOf(this.blob.slice(begin, end))
    const first = Math.floor(begin / PIECE)
    const parts = await this.fetched(first, Math.ceil(end / PIECE), 'high')
    return bytesOf(new Blob(parts).slice(begin - first * PIECE, end - first * PIECE))
  }

  async whole() {
    for (let n = 0; n < this.count && !this.blob; n += RUN) await this.fetched(n, Math.min(this.count, n + RUN), 'low')
    if (!this.blob) this.arrive(new Blob(await this.fetched(0, this.count, 'low')))
    return this.blob
  }

  arrive(blob) {
    this.blob = blob
    this.pieces.clear()
  }
}

export function lend(source) {
  const { port1, port2 } = new MessageChannel()
  let over = false
  port1.onmessage = async ({ data: { n, begin, end } }) => {
    const bytes = await source.read(begin, end).catch((failure) => {
      if (over) return
      console.warn('book', failure.message)
      source.refuse(failure)
    })
    if (!over) port1.postMessage({ n, bytes }, bytes ? [bytes.buffer] : [])
  }
  return { port: port2, stop: () => { over = true; port1.close() } }
}

export class Borrowed {
  constructor({ size, port }) {
    this.size = size
    this.piece = LENT_PIECE
    this.port = port
    this.asked = new Map()
    this.count = 0
    port.onmessage = ({ data: { n, bytes } }) => {
      this.asked.get(n)(bytes)
      this.asked.delete(n)
    }
  }

  read(begin, end) {
    return new Promise((done) => {
      this.count += 1
      this.asked.set(this.count, done)
      this.port.postMessage({ n: this.count, begin, end })
    })
  }
}

export async function download(url, size, step, { signal, ahead } = {}) {
  const early = await ahead?.catch(() => null)
  const answer = early && !early.bodyUsed ? early : await fetch(url, { credentials: 'same-origin', signal })
  if (!answer.ok) throw Object.assign(new Error(`HTTP ${answer.status}`), { status: answer.status })
  const total = Number(answer.headers.get('Content-Length')) || size
  const reader = answer.body.getReader()
  const parts = []
  let loaded = 0
  for (;;) {
    signal?.throwIfAborted()
    const { done, value } = await reader.read()
    if (done) break
    parts.push(value)
    loaded += value.length
    step(Math.min(1, loaded / total))
  }
  return new Blob(parts)
}

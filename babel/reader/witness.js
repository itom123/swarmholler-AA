import { call } from './account.js'

const SEND_MS = 10_000
const SAMPLE_EVERY = 8
const MOST_PICTURES = 16
const PICTURE_WIDTH = 700
const KEEPALIVE_BYTES = 64 * 1024

let context = null
let active = false
let measure = null
let suspicious = null
let pending = []
let pictures = new Map()
let pageCounts = new Map()
let seen = new Set()
let sending = null
let timer = null
let connected = false

const token = () => decodeURIComponent(document.cookie.match(/(?:^|; )babel_csrf=([^;]*)/)?.[1] ?? '')

const idle = (job) => {
  if (typeof requestIdleCallback === 'function') return requestIdleCallback(job, { timeout: 1000 })
  return setTimeout(job, 0)
}

const shape = () => (window.innerWidth <= 600 ? 'phone' : 'desk')

const keyOf = (one) => [one.item, one.page, one.to, one.layout, one.visit].join('|')

const current = () => {
  try { return context?.() ?? null } catch { return null }
}

async function numbersOf(sheet, blocks) {
  if (measure) return measure(sheet, blocks)
  const module = await import('./measure.js')
  measure = module.numbersOf
  suspicious = module.isSuspicious
  return measure(sheet, blocks)
}

const pageOf = ({ n, numbers }, { item, to, layout, shape }) => ({ item, page: n, to, layout, shape, numbers })

function imageSource(picture) {
  if (picture?.getContext) return picture
  if (!picture?.data || !picture.width || !picture.height || typeof document === 'undefined') return null
  const canvas = document.createElement('canvas')
  canvas.width = picture.width
  canvas.height = picture.height
  canvas.getContext('2d').putImageData(new ImageData(new Uint8ClampedArray(picture.data), picture.width, picture.height), 0, 0)
  return canvas
}

function pictureBlob(picture) {
  return new Promise((done) => {
    try {
      const source = imageSource(picture)
      if (!source) return done(null)
      const canvas = document.createElement('canvas')
      const ratio = PICTURE_WIDTH / source.width
      canvas.width = PICTURE_WIDTH
      canvas.height = Math.max(1, Math.round(source.height * ratio))
      canvas.getContext('2d').drawImage(source, 0, 0, canvas.width, canvas.height)
      canvas.toBlob((blob) => done(blob && blob.size <= 200 * 1024 ? blob : null), 'image/jpeg', 0.7)
    } catch { done(null) }
  })
}

function queuePicture(input, sighting, mine, hidden) {
  if (!input.picture || navigator.connection?.saveData) return
  const name = `${mine.item}|${mine.visit}`
  const made = pictures.get(name) ?? 0
  if (made >= MOST_PICTURES) return
  pictures.set(name, made + 1)
  void pictureBlob(input.picture).then((blob) => {
    if (!blob) return
    sendPicture(blob, sighting, hidden)
  }).catch(() => {})
}

function sendPicture(blob, sighting, hidden) {
  try {
    if (hidden && blob.size > KEEPALIVE_BYTES) return
    const body = new Blob([blob], { type: 'image/jpeg' })
    void fetch('/api/v2/police/picture', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'X-CSRF-Token': token(), 'X-Library-Account': String(window.parent.libraryReader.account), 'X-Page-Report': encodeURIComponent(JSON.stringify(sighting)) },
      body,
      keepalive: hidden,
    }).catch(() => {})
  } catch {}
}

const sendPages = (rows, hidden) => call('POST', '/police/pages', { pages: rows }, { keepalive: hidden }).catch(() => {})

export function flush(hidden = false) {
  const rows = pending.splice(0, 60)
  if (!rows.length) return Promise.resolve()
  sending = (sending ?? Promise.resolve()).then(() => sendPages(rows, hidden)).finally(() => { sending = null })
  return sending
}

function observe(input, mine) {
  void numbersOf(input.sheet, input.blocks).then((numbers) => {
    if (!numbers || !mine.item || mine.visit === undefined || mine.visit === null) return
    const sighting = pageOf({ ...input, numbers }, mine)
    pending.push(sighting)
    if (pending.length >= 60) void flush()
    const isBad = suspicious ? suspicious(numbers) : false
    const visit = `${mine.item}|${mine.visit}`
    const count = (pageCounts.get(visit) ?? 0) + 1
    pageCounts.set(visit, count)
    const sample = count % SAMPLE_EVERY === 0
    if (isBad || sample) queuePicture(input, sighting, mine, document.hidden)
  }).catch(() => {})
}

export function saw(input) {
  try {
    if (!active || !input || input.piece || !input.sheet || !input.blocks) return
    const mine = current()
    if (!mine?.item || mine.visit === undefined || mine.visit === null || !mine.to || !mine.layout) return
    const key = keyOf({ ...input, ...mine, page: input.n })
    if (seen.has(key)) return
    seen.add(key)
    idle(() => observe(input, mine))
  } catch {}
}

export function connect(getContext, options = {}) {
  context = getContext
  measure = options.measure ?? null
  suspicious = options.isSuspicious ?? null
  active = options.enabled === true
  if (!connected) {
    connected = true
    if (active) timer = setInterval(() => { void flush() }, SEND_MS)
    document.addEventListener('visibilitychange', () => { if (document.hidden) void flush(true) })
    window.addEventListener('pagehide', () => { void flush(true) })
  }
  if (options.settings) {
    Promise.resolve().then(options.settings).then((answer) => {
      active = answer?.enabled === true
      if (active && !timer) timer = setInterval(() => { void flush() }, SEND_MS)
    }).catch(() => { active = false })
  }
}

export function reset() {
  pending = []
  pictures = new Map()
  pageCounts = new Map()
  seen = new Set()
  active = false
  clearInterval(timer)
  timer = null
  connected = false
  context = null
}

export function setMeasure(next, nextSuspicious) {
  measure = next
  suspicious = nextSuspicious ?? null
}

export const pageShape = shape

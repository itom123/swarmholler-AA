import { test } from 'node:test'
import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'
import { randomBytes } from 'node:crypto'
import { gunzipSync, gzipSync } from 'node:zlib'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

const HOME = new URL('./babel/reader/', import.meta.url).href
const PLACES = 400
const FIRST_PAGES = 3
const PAGES = '.pages'
const itemOf = (id) => id.replace(PAGES, '')
const otherOf = (id) => (id.endsWith(PAGES) ? itemOf(id) : id + PAGES)
const worlds = (globalThis.worlds = new Map())

const FAKES = {
  engine: `
    const copy = (value) => JSON.parse(JSON.stringify(value))
    const told = async (value) => { for (let k = 0; k < 5; k += 1) await null; return value }
    const inTurn = (job) => { if (w.isGone) return new Promise(() => {}); const turn = w.db.then(job); w.db = turn.catch(() => {}); return turn.then(told) }
    const marksOf = (id) => w.marks.get(id) ?? w.marks.set(id, new Map()).get(id)
    const pagesOf = (id) => inTurn(() => [...marksOf(id).keys()])
    const setMarks = (id, page, strokes) => { if (strokes.length) marksOf(id).set(page, strokes); else marksOf(id).delete(page) }
    export const listBooks = () => inTurn(() => [...w.books.values()].map(copy))
    export const putBook = (book) => { const kept = copy(book); return inTurn(() => { w.books.set(kept.id, kept) }) }
    export const putBooks = (books) => Promise.all(books.map(putBook))
    export const addBook = (book, file) => { const kept = copy(book); return inTurn(() => { w.books.set(kept.id, kept); w.files.set(kept.id, file) }) }
    export const getMarks = (id) => inTurn(() => new Map([...marksOf(id)].map(([page, strokes]) => [page, copy(strokes)])))
    export const putMarks = (id, page, strokes) => { const kept = copy(strokes); return inTurn(() => setMarks(id, page, kept)) }
    export async function resetBook(book, file, made, marks) {
      const pages = await pagesOf(book.id)
      const [kept, rows] = [copy(book), copy([...marks])]
      return inTurn(() => { w.books.set(kept.id, kept); if (file) w.files.set(kept.id, file); for (const page of pages) setMarks(kept.id, page, []); for (const row of rows) setMarks(kept.id, ...row) })
    }
    export const turnBook = (book, marks) => resetBook(book, null, {}, marks)
    export async function deleteBook(id) {
      const pages = await pagesOf(id)
      return inTurn(() => { w.books.delete(id); w.files.delete(id); for (const page of pages) setMarks(id, page, []) })
    }`,
  leaves: `
    export const fromOf = (book) => book.from ?? 1
    export const leavesOf = (pages, from) => Math.max(1, Math.ceil((pages - from + 1) / 2))
    export const fromFor = (book) => (book.look?.coverMode === 'image' ? book.cut ?? 3 : 1)
    export const pagesFor = (book) => book.pages
    export const relay = (book, to) => {
      const by = (fromOf(book) - to) / 2
      if (book.spread) book.spread += by
      if (book.bookmarks) book.bookmarks = book.bookmarks.map((flag) => flag + by)
      if (book.flagNames) book.flagNames = Object.fromEntries(Object.entries(book.flagNames).map(([flag, name]) => [+flag + by, name]))
      if (to === 1) delete book.from
      else book.from = to
    }`,
  turned: `
    export const turnAround = (book) => {
      const other = (leaf) => Math.ceil(book.pages / 2) - leaf
      if (book.turned) delete book.turned
      else book.turned = book.pages
      book.spread = other(book.spread ?? 0)
      book.bookmarks = book.bookmarks?.map(other).sort((a, b) => a - b)
      book.flagNames = Object.fromEntries(Object.entries(book.flagNames ?? {}).map(([leaf, name]) => [other(leaf), name]))
    }`,
  realm: 'export const host = { account: 7, holds: (file) => !!w.browser.account.holds?.(file), tooMuch: () => { w.told += 1 } }',
  files: `
    export const ids = async () => [...w.files.keys()]
    export const asFilesOrBytes = async (parts, job) => { for (let k = 0; k < 30; k += 1) await null; return job(...parts) }
    export const remove = async (id) => { for (let k = 0; k < 5; k += 1) await null; if (w.isGone) return new Promise(() => {}); w.files.delete(id); w.dropped.push(id) }`,
  pdf: 'export const ticketOf = () => null',
  source: 'export class Source {}',
  drawn: 'export const drop = async () => {}',
}
const FAKED = { '../js/pagestore.js': 'drawn', '../js/textstore.js': 'drawn', '../js/store.js?engine': 'engine', '../js/leaves.js': 'leaves', '../js/turned.js': 'turned', './realm.js': 'realm', './files.js': 'files', './pdf.js': 'pdf', './source.js': 'source' }
const OWN = `const w = globalThis.worlds.get(import.meta.url.split('?tab=')[1]); const { localStorage, fetch, setTimeout, clearTimeout, Date, console, Blob, Response, CompressionStream, DecompressionStream } = w.globals;\n`
const sources = new Map()

function sourceOf(url) {
  const [address] = url.split('?')
  if (!sources.has(address)) sources.set(address, OWN + (url.startsWith('fake:') ? FAKES[address.slice(5)] : readFileSync(fileURLToPath(address), 'utf8')))
  return sources.get(address)
}

const later = async (value) => { for (let k = 0; k < 9; k += 1) await null; return value }
const REAL = { Blob, Response, CompressionStream, DecompressionStream }
const REPEATABLE = {
  Blob: class { constructor([data]) { this.data = Buffer.from(data) } stream() { return { pipeThrough: ({ turn }) => turn(this.data) } } },
  Response: class { constructor(data) { this.data = data } arrayBuffer() { return later(new Uint8Array(this.data).buffer) } json() { return later(JSON.parse(this.data.toString())) } },
  CompressionStream: class { turn = gzipSync },
  DecompressionStream: class { turn = gunzipSync },
}

registerHooks({
  resolve(specifier, context, next) {
    const tab = context.parentURL && new URL(context.parentURL).searchParams.get('tab')
    if (!tab) return next(specifier, context)
    const url = FAKED[specifier] ? `fake:${FAKED[specifier]}?tab=${tab}` : `${new URL(specifier, HOME).href}?tab=${tab}`
    return { url, shortCircuit: true }
  },
  load(url, context, next) {
    const tab = URL.canParse(url) && new URL(url).searchParams.get('tab')
    if (!tab) return next(url, context)
    return { format: 'module', source: sourceOf(url), shortCircuit: true }
  },
})
globalThis.document = { cookie: 'babel_csrf=made-up' }

class Storage {
  kept = new Map()
  get length() { return this.kept.size }
  key(k) { return [...this.kept.keys()][k] ?? null }
  getItem(name) { return this.kept.get(name) ?? null }
  setItem(name, value) { this.kept.set(name, String(value)) }
  removeItem(name) { this.kept.delete(name) }
}

class Account {
  rows = new Map()
  hidden = new Set()
  log = []
  now = 1_000_000

  record({ marks, ...row }) { return structuredClone(row) }

  answer(method, id, body, { item, since }) {
    this.now += 1
    this.log.push({ method, id, body })
    if (id && this.hidden.has(itemOf(id)) && method !== 'DELETE') return [404, { error: { code: 'no_item' } }]
    const row = this.rows.get(id)
    const rowsOf = (item) => [...this.rows.values()].filter((one) => !item || itemOf(one.id) === item)
    if (method === 'GET' && !id) return [200, { books: rowsOf(item).filter((one) => !this.hidden.has(itemOf(one.id))).map(this.record) }]
    if (method === 'GET') return row ? [200, { ...this.record(row), marks: row.marks }] : [404, { error: { code: 'not_found' } }]
    if (method === 'DELETE') {
      const forms = rowsOf(itemOf(id)).filter(({ removed }) => !removed)
      const decided = this.now - since
      if (forms.every(({ at }) => at <= decided)) for (const form of forms) Object.assign(form, { revision: Math.max(form.revision + 1, this.now), removed: true, book: {}, marks: null, marksTag: null, at: decided })
      return [200, { ok: true }]
    }
    if (body.adding && rowsOf(itemOf(id)).some(({ removed }) => !removed)) return [409, { error: { code: 'on_shelf' } }]
    if (!row && body.base) return [404, { error: { code: 'not_found' } }]
    if (row && row.revision !== body.base) return [409, { error: { code: 'changed' }, record: { ...this.record(row), marks: row.marks } }]
    const next = row ?? { id, marks: null, marksTag: null }
    Object.assign(next, { revision: Math.max(body.base + 1, this.now), removed: false, at: this.now, book: body.book })
    next.writes = { ...next.writes, [body.by]: next.revision }
    if ('marks' in body) Object.assign(next, { marks: body.marks?.data ?? null, marksTag: body.marks?.tag ?? null })
    this.rows.set(id, next)
    return [200, { ok: true, revision: next.revision }]
  }
}

class AccountOfFiles extends Account {
  names = new Map()

  nameOf(id) {
    const item = id && itemOf(id)
    return this.names.has(item) ? id.replace(item, this.names.get(item)) : id
  }

  answer(method, id, body, asked) {
    const [status, data] = super.answer(method, this.nameOf(id), body, { ...asked, item: this.nameOf(asked.item) })
    const askedAs = (record) => ({ ...record, id: (id ? itemOf(id) : asked.item ?? itemOf(record.id)) + (record.id.endsWith(PAGES) ? PAGES : '') })
    if (data.books) return [status, { books: data.books.map(askedAs) }]
    if (data.record) return [status, { ...data, record: askedAs(data.record) }]
    if (method === 'PUT' && status === 200) return [status, { ...data, id: this.nameOf(id) }]
    return [status, data.revision && method === 'GET' ? askedAs(data) : data]
  }
}

class AccountOfEditions extends Account {
  now = 1_000_000
  current = new Map([['a', 'old']])
  names = new Map()

  holds(file) { return [...this.current.values()].includes(file) }
  fileOf(item) { return [...this.names].find(([, name]) => name === item)?.[0] ?? this.current.get(item) }

  answer(method, id, body, { file, item, ...asked }) {
    const form = id?.endsWith(PAGES) ? PAGES : ''
    const known = this.names.has(file) ? file : null
    const place = (name) => name && (known ?? this.fileOf(itemOf(name)) ?? 'none')
    const [status, data] = super.answer(method, id && place(id) + form, body, { ...asked, item: place(item) })
    if (method === 'PUT' && status === 200 && !this.names.has(place(id))) this.names.set(place(id), itemOf(id))
    const shown = (record) => ({ ...record, file: itemOf(record.id), id: (id ? itemOf(id) : item ?? this.names.get(itemOf(record.id))) + (record.id.endsWith(PAGES) ? PAGES : '') })
    if (data.books) return [status, { books: data.books.map(shown) }]
    if (data.record) return [status, { ...data, record: shown(data.record) }]
    if (method === 'PUT' && status === 200) return [status, { ...data, id: this.names.get(place(id)) + form, file: place(id) }]
    return [status, method === 'GET' && data.revision ? shown(data) : data]
  }

  replace(keepsOld) {
    this.current.set('a', 'new')
    if (keepsOld) {
      this.current.set('mine', 'old')
      this.names.set('old', 'old name')
    } else {
      this.names = new Map([...this.names].map(([file, name]) => [file === 'old' ? 'new' : file, name]))
      for (const [id, row] of [...this.rows]) if (itemOf(id) === 'old') { this.rows.delete(id); this.rows.set(id.replace('old', 'new'), { ...row, id: id.replace('old', 'new') }) }
    }
  }
}

const leafOf = (x, pages) => Math.floor((x * pages) / 2)
const isFlagged = ({ pages, bookmarks, flagNames }, x) => bookmarks.some((leaf) => flagNames?.[leaf] === x && Math.abs((2 * leaf) / pages - x) < 0.03)
function flagAt(x, { pages, bookmarks, flagNames }) {
  const leaf = leafOf(x, pages)
  return { bookmarks: [...bookmarks, leaf].sort((a, b) => a - b), flagNames: { ...flagNames, [leaf]: x } }
}
let tabs = 0

class Tab {
  static async open(browser, { pull = true } = {}) {
    const tab = new Tab()
    tabs += 1
    const name = String(tabs)
    const { account } = browser
    const fetch = async (url, how = {}) => {
      const [, id = null, asked] = url.match(/\/reading(?:\/([^?]+))?(?:\?(.+))?$/)
      const body = how.body && JSON.parse(how.body)
      const trouble = tab.trouble?.({ method: how.method, id, body })
      if (tab.isGone) return new Promise(() => {})
      if (browser.offline || trouble === 'unsent') throw new TypeError('Failed to fetch')
      if (trouble instanceof Promise) await trouble
      const [status, data] = account.answer(how.method, id, body, Object.fromEntries(new URLSearchParams(asked)))
      const text = JSON.stringify(data)
      if (trouble === 'unheard') throw new TypeError('Failed to fetch')
      return { ok: status < 300, status, json: async () => JSON.parse(text) }
    }
    Object.assign(tab, { browser, timers: [], waits: [], opened: null, ink: new Map(), unsaved: new Set(), shown: [] })
    worlds.set(name, Object.assign(tab, {
      db: Promise.resolve(), books: browser.books, marks: browser.marks, files: browser.files, told: 0, dropped: [], lines: new Map(),
      globals: { ...browser.streams, localStorage: tab.storage(), fetch, setTimeout: (job, ms) => { tab.waits.push(ms); return tab.timers.push(job) }, clearTimeout: (n) => { tab.timers[n - 1] = null }, Date: { now: () => account.now }, console: { warn() {} } },
    }))
    for (const [part, address] of [['place', `${HOME}place.js`], ['store', `${HOME}store.js`], ['engine', 'fake:engine']]) tab[part] = await import(`${address}?tab=${name}`)
    await tab.store.ready
    if (pull) await calmly(tab.place.pull())
    await tab.store.listBooks()
    tab.place.inHand({
      isOpen: (id) => tab.opened === id,
      isBusy: () => tab.opened !== null,
      save: (id) => { if (tab.opened === id) tab.save() },
      notes: (id) => (tab.opened === id ? tab.ink : null),
      rewrite: (id, page, strokes) => { if (tab.opened === id) tab.ink.set(page, strokes) },
      show: async (id, news) => { tab.shown.push(news) },
      adopt: async (id, { text }) => { if (text) await tab.setAnew(id, text.choice.size) },
    })
    return tab
  }

  storage() {
    const { storage } = this.browser
    const write = (name, ...values) => { if (!this.isGone) storage[name](...values) }
    return { get length() { return storage.length }, key: (k) => storage.key(k), getItem: (name) => storage.getItem(name), setItem: (...values) => write('setItem', ...values), removeItem: (name) => write('removeItem', name) }
  }

  async reload() {
    this.save()
    await this.db
    this.isGone = true
    return Tab.open(this.browser)
  }

  book(id = 'a') { return this.place.bookOf(id) }

  file(id = 'a') { return this.browser.storage.getItem(`library.file.${id}@7`) }

  bring(id = 'a', kind = {}) {
    const since = this.place.moment()
    const done = (this.lines.get(id) ?? Promise.resolve()).then(async () => {
      if (this.store.isCurrent(id, kind)) return
      if (this.book(id) && !await this.place.makeRoomFor(id, kind.file) && this.store.isHere(id)) return
      await this.importAs(id, since, kind)
    })
    this.lines.set(id, done.catch(() => {}))
    return done
  }

  async importAs(id, since, { text, pages = 100, file, fromRead, ...more }) {
    this.browser.account.now += 1
    if (this.browser.account.hidden.has(itemOf(id))) throw new Error('This item is not in the library')
    const dress = (book) => {
      const before = this.book(id)
      if (before?.pages === book.pages) Object.assign(book, structuredClone(before))
      else if (before) this.place.readOnFrom(before, book)
    }
    const arrival = { id, since, source: {}, file, fromRead, dress }
    const importIt = async () => {
      const { choice } = this.book(id)?.text ?? text ?? {}
      const book = { id, pages: pages * (choice?.size ?? 1), spread: 0, openedAt: 0, bookmarks: [], look: { cloth: 'blue' }, ...structuredClone(more), ...(choice && { text: { style: 'novel', choice: { ...choice } } }) }
      for (let k = 0; k < 6; k += 1) await later()
      arrival.blob = book.pages
      await this.store.addBook(book)
    }
    do await this.store.receive(arrival, importIt)
    while (arrival.isLate)
  }

  async read(id = 'a', kind) {
    const fromRead = !this.store.isHere(id) && this.place.needsAddition(id)
    await this.bring(id, { ...kind, fromRead })
    await calmly(this.place.bringMarks(id))
    const isDone = await this.place.alone(id, async () => {
      if (!this.store.isHere(id)) return false
      await this.place.goOnFromOther(id)
      await later()
      await this.open(id)
      return true
    })
    if (!isDone) await this.read(id, kind)
  }

  async open(id) {
    assert.equal(this.browser.files.get(id), this.book(id).pages, 'the file has another type')
    this.browser.account.now += 1
    this.opened = id
    this.ink = new Map()
    this.change(id, { openedAt: this.browser.account.now })
    this.ink = await this.store.getMarks(id)
  }

  change(id, patch) {
    this.browser.account.now += 1
    void this.store.putBook(Object.assign(this.book(id), patch))
  }

  turn(spread, id = 'a') { this.change(id, { spread, openedAt: this.browser.account.now + 1 }) }

  write(page, stroke, id = 'a') {
    if (this.opened !== id) throw new Error('open the book first')
    this.ink.set(page, this.ink.get(page) ?? [])
    this.ink.get(page).push(stroke)
    this.unsaved.add(page)
  }

  save() {
    for (const page of this.unsaved) void this.store.putMarks(this.opened, page, this.ink.get(page) ?? [])
    this.unsaved.clear()
  }

  async close() {
    this.save()
    this.opened = null
    this.ink = new Map()
    await this.place.flush()
  }

  typeset(id, size) { return this.place.alone(id, () => this.setAnew(id, size)) }

  async setAnew(id, size) {
    if (!this.store.isHere(id)) throw new Error('What this book was made from is missing')
    await later()
    if (this.opened !== id) return this.setPages(id, size, await this.store.getMarks(id))
    this.save()
    this.held = this.setPages(id, size, this.ink).then(async () => { this.ink = await this.store.getMarks(id) })
    return this.held
  }

  async setPages(id, size, marks) {
    await later()
    const book = this.book(id)
    if (!book) return
    const pages = 100 * size
    const moved = new Map()
    for (const stroke of [...marks.values()].flat()) {
      const page = 1 + Math.floor(stroke.x * pages)
      moved.set(page, [...moved.get(page) ?? [], stroke])
    }
    for (const strokes of moved.values()) strokes.sort((a, b) => a.x - b.x)
    const { flagNames = {} } = book
    const flags = (book.bookmarks ?? []).map((flag) => [flag in flagNames ? leafOf(flagNames[flag], pages) : Math.round((flag * pages) / book.pages), flagNames[flag]])
    const names = Object.fromEntries(flags.filter(([, name]) => name !== undefined))
    Object.assign(book, { spread: Math.round((book.spread * pages) / book.pages), bookmarks: [...new Set(flags.map(([flag]) => flag))].sort((a, b) => a - b), flagNames: names, pages, text: { style: 'novel', choice: { size } } })
    await this.store.resetBook(book, pages, {}, moved)
  }

  front() { return this.place.inFront([...this.browser.books.keys()].map((id) => this.book(id)).filter(Boolean))[0]?.id }

  async goOnIn(to, choose, kind) {
    await this.bring(to, kind)
    await calmly(this.place.bringMarks(to))
    const share = await this.place.alone(itemOf(to), () => this.place.alone(itemOf(to) + PAGES, () => (!this.book(to) || this.store.isHere(to) ? this.lay(to, choose) : undefined)))
    return share === undefined ? this.goOnIn(to, choose, kind) : share
  }

  async lay(to, choose) {
    const from = otherOf(to)
    this.browser.account.now += 1
    if (!this.book(to) || !this.book(from)) return null
    const isOpen = this.opened === from
    if (isOpen) this.save()
    const { spread } = this.place.wayBack(this.book(to), this.book(from)) ?? { spread: choose(to) }
    await later()
    if (!this.book(to) || !this.book(from)) return null
    this.place.goOnIn(this.book(to), this.book(from), { spread })
    this.change(to, {})
    this.opened = null
    if (isOpen) await this.open(to)
    return spread / this.book(to).pages
  }

  takeOff(id = 'a') {
    this.browser.account.now += 1
    return this.store.deleteBook(id)
  }

  settled() {
    const [noted, settled] = ['noted', 'settled'].map((name) => this.browser.storage.getItem(`library.${name}@7`))
    return noted === settled
  }
}

const browserFor = (account, streams = REPEATABLE) => ({ account, streams, books: new Map(), marks: new Map(), files: new Map(), storage: new Storage(), offline: false })
async function until(isTrue) {
  for (let k = 0; k < 500 && !isTrue(); k += 1) await new Promise(setImmediate)
  assert.ok(isTrue(), 'it did not happen')
}
const EVERY = Number(process.env.EVERY ?? 23)
const EXPECTED = /Failed to fetch|not in the library|taken off|is missing/
const calmly = (job) => Promise.resolve(job).catch((failure) => { if (!EXPECTED.test(failure.message)) throw failure })
async function atEveryMoment(prepare, act, check, every = EVERY) {
  for (let moment = 0; ; moment += every) {
    const world = await prepare()
    let isOver = false
    const work = calmly(world.work()).then(() => { isOver = true })
    for (let k = 0; k < moment; k += 1) await null
    if (isOver) return
    const acting = act(world)
    await Promise.race([work, new Promise(setImmediate)])
    await acting
    await new Promise(setImmediate)
    await check(world, `moment ${moment}`)
  }
}
const stroke = (x, n = 0) => ({ x, n })
const settle = async (...all) => { for (let k = 0; k < 4; k += 1) for (const tab of all) { await tab.place.flush(); await tab.place.pull(); for (const id of ['a', 'b', 'a.pages']) await calmly(tab.place.bringMarks(id)) } }
const pagesOf = async (tab, id = 'a') => [...(await tab.store.getMarks(id)).keys()].sort((a, b) => a - b)
const strokesOf = async (tab, id = 'a') => [...(await tab.store.getMarks(id)).values()].flat().map(({ x }) => x).sort()

const additionsTo = (account) => account.log.filter(({ body }) => body?.adding).map(({ id }) => id)

test('the first Read marks the addition once, and import, opening, reloading and syncing never do', async () => {
  const account = new Account()
  const tab = await Tab.open(browserFor(account))
  await tab.bring('a')
  await tab.read('a')
  await tab.close()
  await tab.place.pull()
  assert.deepEqual(additionsTo(account), [])
  await tab.read('b', { file: 'f'.repeat(64) })
  await tab.close()
  assert.deepEqual(additionsTo(account), ['b'])
  const again = await tab.reload()
  await again.read('b')
  await again.close()
  await settle(again)
  assert.deepEqual(additionsTo(account), ['b'])
  assert.deepEqual(account.log.filter(({ method }) => method === 'POST'), [])
})

test('a first Read whose addition is refused still sends its place', async () => {
  for (const code of ['on_shelf', 'wrong_edition', 'invalid_request']) {
    const account = new Account()
    const answer = account.answer.bind(account)
    let refused = 0
    account.answer = (method, id, body, asked) => {
      if (!body?.adding) return answer(method, id, body, asked)
      refused += 1
      return [409, { error: { code } }]
    }
    const tab = await Tab.open(browserFor(account))
    await tab.read()
    tab.turn(9)
    await tab.close()
    assert.deepEqual([refused, account.rows.get('a').book.spread, await tab.place.leave()], [1, 9, true], code)
  }
})

test('a book that was taken off is an addition again at its next Read', async () => {
  const account = new Account()
  const tab = await Tab.open(browserFor(account))
  await tab.read()
  await tab.close()
  await tab.takeOff()
  await tab.place.flush()
  assert.equal(account.rows.get('a').removed, true)
  account.log.length = 0
  await tab.read()
  await tab.close()
  assert.equal(account.rows.get('a').removed, false)
  assert.equal(account.log.findLast(({ method }) => method === 'PUT').body.adding, true)
})

test('the last words of a first Read keep its addition', async () => {
  const account = new Account()
  const tab = await Tab.open(browserFor(account))
  await tab.read()
  tab.place.lastWords()
  await new Promise(setImmediate)
  assert.deepEqual(additionsTo(account), ['a'])
})

async function one(more = {}) {
  const account = new Account()
  const laptop = await Tab.open(browserFor(account))
  await laptop.bring('a', more)
  await laptop.place.flush()
  return { account, laptop }
}

async function two(more) {
  const { account, laptop } = await one(more)
  return { account, laptop, phone: await Tab.open(browserFor(account)) }
}

test('place, bookmarks and notes reach the other device', async () => {
  const account = new Account()
  const [laptop, phone] = await Promise.all([1, 2].map(() => Tab.open(browserFor(account, REAL))))
  await laptop.bring()
  await laptop.read()
  laptop.turn(12)
  laptop.change('a', { bookmarks: [12] })
  laptop.write(24, stroke(0.1))
  await laptop.close()
  await settle(phone)
  assert.deepEqual([phone.book().spread, phone.book().bookmarks, await pagesOf(phone)], [12, [12], [24]])
  assert.equal(await phone.place.leave(), true)
})

test('nothing counts as sent before the account has it', async () => {
  const { account, laptop } = await one()
  await laptop.bring('b')
  await laptop.place.flush()
  await laptop.read()
  laptop.write(5, stroke(0.1))
  let answer
  laptop.trouble = ({ method, id }) => (method === 'PUT' && id === 'a' ? new Promise((done) => { answer = done }) : null)
  laptop.save()
  const sending = laptop.place.flush()
  await until(() => answer)
  laptop.change('b', { spread: 4 })
  assert.equal(laptop.settled(), false)
  laptop.trouble = null
  const reborn = await Tab.open(laptop.browser)
  await reborn.place.flush()
  assert.notEqual(account.rows.get('a').marksTag, null)
  answer()
  await sending
  assert.equal(await laptop.place.leave(), true)
})

test('a note that is written while the one before is on its way is sent too', async () => {
  const { account, laptop, phone } = await two()
  await laptop.read()
  laptop.write(5, stroke(0.1))
  laptop.save()
  let answer
  laptop.trouble = ({ method }) => (method === 'PUT' ? new Promise((done) => { answer = done }) : null)
  const sending = laptop.place.flush()
  await until(() => answer)
  laptop.trouble = null
  laptop.write(9, stroke(0.2))
  laptop.change('a', { bookmarks: [4] })
  laptop.save()
  answer()
  await sending
  assert.equal(laptop.settled(), false)
  await laptop.place.flush()
  await settle(phone)
  assert.deepEqual([await pagesOf(phone), account.rows.get('a').book.bookmarks], [[5, 9], [4]])
})

test('opening a book is not reading it: the place of the other device stays', async () => {
  const { laptop, phone } = await two()
  await phone.read()
  phone.turn(40)
  await phone.close()
  await laptop.read()
  await laptop.place.flush()
  assert.equal(laptop.book().spread, 40)
  assert.deepEqual(laptop.shown.at(-1), { moved: true })
})

test('both read on: the later reading gives the place', async () => {
  const { laptop, phone } = await two()
  laptop.browser.offline = true
  await laptop.read()
  laptop.turn(9)
  await phone.read()
  phone.turn(20)
  await phone.close()
  await phone.read()
  laptop.turn(11)
  await phone.close()
  laptop.browser.offline = false
  await laptop.place.flush()
  await settle(laptop, phone)
  assert.deepEqual([laptop.book().spread, phone.book().spread], [11, 11])
})

test('a slow account still gives its place to a new browser, also after the first pages, and in another type', async () => {
  for (const [kind, size, place] of [[{}, 1, 40], [text, 2, 80]]) {
    const { account, laptop } = await one(kind)
    if (size > 1) await laptop.typeset('a', size)
    laptop.turn(place)
    laptop.change('a', { bookmarks: [7] })
    await laptop.place.flush()
    const slow = await Tab.open(browserFor(account), { pull: false })
    await slow.read('a', kind)
    slow.turn(2)
    await slow.place.flush()
    assert.deepEqual([slow.book().pages, slow.book().spread, slow.book().bookmarks], [100 * size, place, [7]])
  }
})

test('a bookmark that was taken out stays out, and one that was set stays', async () => {
  const { laptop, phone } = await two({ bookmarks: [3, 8] })
  laptop.change('a', { bookmarks: [8] })
  phone.change('a', { bookmarks: [3, 8, 15] })
  await settle(laptop, phone)
  assert.deepEqual([laptop.book().bookmarks, phone.book().bookmarks], [[8, 15], [8, 15]])
})

test('a shelf and a binding that were chosen here stay when the other device reads on', async () => {
  const { laptop, phone } = await two({ look: { cloth: 'red', material: 'cloth' } })
  phone.turn(20)
  await phone.place.flush()
  laptop.change('a', { shelf: 's-1', look: { cloth: 'red', material: 'leather' } })
  await settle(laptop, phone)
  for (const { spread, shelf, look } of [laptop.book(), phone.book()]) assert.deepEqual([spread, shelf, look.material], [20, 's-1', 'leather'])
})

test('a cover that is found later does not move the pages twice', async () => {
  const cover = { look: { coverMode: 'image' }, from: 3, spread: 9, bookmarks: [9] }
  const { account, laptop, phone } = await two(cover)
  laptop.change('a', { look: { coverMode: 'cloth' }, spread: 10, bookmarks: [10] })
  delete laptop.book().from
  laptop.change('a', {})
  phone.change('a', { shelf: 's-1' })
  await settle(laptop, phone)
  for (const tab of [laptop, phone]) assert.deepEqual([tab.book().from, tab.book().spread, tab.book().bookmarks, tab.book().shelf], [undefined, 10, [10], 's-1'])
  assert.equal(account.rows.get('a').book.spread, 10)
})

test('notes that arrive while the book is open are shown, and survive what is written next', async () => {
  const { laptop, phone } = await two()
  await laptop.read()
  await phone.read()
  phone.write(30, stroke(0.3))
  await phone.close()
  laptop.write(10, stroke(0.1))
  await laptop.place.refresh('a')
  laptop.write(10, stroke(0.2))
  laptop.save()
  assert.deepEqual([...laptop.ink.keys()].sort(), [10, 30])
  await laptop.close()
  await settle(phone)
  assert.deepEqual(await strokesOf(phone), [0.1, 0.2, 0.3])
})

test('a stroke that is drawn while other notes arrive on its page stays', async () => {
  const prepare = async () => {
    const { laptop, phone } = await two()
    await written(phone, 0.3)
    await phone.place.flush()
    await laptop.read()
    return { tab: laptop, phone, work: () => laptop.place.refresh('a') }
  }
  await atEveryMoment(prepare, ({ tab }) => tab.write(31, stroke(0.301)), async ({ tab, phone }, moment) => {
    await written(phone, 0.302)
    await phone.place.flush()
    await tab.close()
    await settle(tab, phone)
    for (const one of [tab, phone]) assert.deepEqual([await strokesOf(one), await pagesOf(one)], [[0.3, 0.301, 0.302], [31]], moment)
  }, 1)
})

test('notes that both devices made on one page are joined, and what was erased stays erased', async () => {
  const { laptop, phone } = await two()
  await laptop.read()
  laptop.write(5, stroke(0.1))
  laptop.write(6, stroke(0.2))
  await laptop.close()
  await settle(phone)
  await laptop.read()
  laptop.ink.set(6, [])
  laptop.unsaved.add(6)
  laptop.write(5, stroke(0.3))
  await phone.read()
  phone.write(5, stroke(0.4))
  await phone.close()
  await laptop.close()
  await settle(laptop, phone)
  for (const tab of [laptop, phone]) assert.deepEqual(await strokesOf(tab), [0.1, 0.3, 0.4])
})

test('a removed book leaves the other device, but not one that is open there, and that one brings its notes back', async () => {
  const { account, laptop, phone } = await two()
  await laptop.read()
  laptop.write(5, stroke(0.1))
  await laptop.close()
  await settle(phone)
  await laptop.takeOff()
  await new Promise(setImmediate)
  assert.equal(account.rows.get('a').removed, true)
  await phone.read()
  await phone.place.refresh('a')
  await phone.close()
  assert.deepEqual([account.rows.get('a').removed, account.rows.get('a').marksTag !== null], [false, true])
  assert.equal(await phone.place.leave(), true)
  const third = await Tab.open(browserFor(account))
  await phone.takeOff()
  await new Promise(setImmediate)
  await third.place.pull()
  assert.deepEqual([third.book(), third.dropped, third.browser.books.size], [undefined, ['a'], 0])
})

test('a book that is taken off without a connection does not come back', async () => {
  const { account, laptop } = await one()
  laptop.browser.offline = true
  await laptop.takeOff()
  await laptop.place.flush()
  assert.equal(laptop.settled(), false)
  laptop.browser.offline = false
  const later = await Tab.open(laptop.browser)
  await later.place.flush()
  assert.deepEqual([later.book(), account.rows.get('a').removed], [undefined, true])
})

test('what was read after a removal without a connection stays, and comes back to the device that took it off', async () => {
  const { account, laptop, phone } = await two()
  laptop.browser.offline = true
  laptop.takeOff()
  await phone.read()
  phone.write(5, stroke(0.1))
  await phone.close()
  account.now += 1000
  laptop.browser.offline = false
  await laptop.place.flush()
  assert.equal(account.rows.get('a').removed, false)
  await settle(laptop)
  assert.deepEqual([await strokesOf(laptop), await laptop.place.leave()], [[0.1], true])
})

const leftIn = (tab) => [tab.browser.books.size, [...tab.browser.marks.values()].flatMap((marks) => [...marks.keys()]), ['a', 'a.pages'].filter((id) => tab.book(id))]
const NOTHING_LEFT = [0, [], []]
const pageFor = (tab, x) => 1 + Math.floor(x * tab.book().pages)

async function written(tab, x) {
  await tab.read()
  tab.write(pageFor(tab, x), stroke(x))
  tab.save()
  tab.opened = null
}

async function hasOnly(tab, notes, about) {
  assert.ok((await tab.store.listBooks()).some(({ id }) => itemOf(id) === 'a'), about)
  assert.deepEqual([await strokesOf(tab), await pagesOf(tab)], [notes, notes.map((x) => pageFor(tab, x))], about)
  for (const [id, pages] of tab.browser.files) assert.equal(pages, tab.book(id).pages, `the file has another type, ${about}`)
}

const WORKS = {
  'its first way to the account': async () => {
    const laptop = await Tab.open(browserFor(new Account()))
    await laptop.bring('a', text)
    await written(laptop, 0.3)
    return { tab: laptop, work: laptop.place.flush, notes: [0.3] }
  },
  'notes on their way here': async () => {
    const { laptop, phone } = await two(text)
    for (const x of [0.1, 0.2, 0.3]) await written(laptop, x)
    await laptop.place.flush()
    return { tab: phone, work: () => settle(phone), notes: [0.1, 0.2, 0.3] }
  },
  'its file on its way here': async () => {
    const { account, laptop } = await one(text)
    await laptop.typeset('a', 2)
    await written(laptop, 0.3)
    await laptop.place.flush()
    const phone = await Tab.open(browserFor(account))
    return { tab: phone, work: () => phone.bring('a', text), notes: [0.3] }
  },
  'another type on its way here': async () => {
    const { laptop, phone } = await two(text)
    await written(phone, 0.4)
    await phone.typeset('a', 2)
    await phone.place.flush()
    return { tab: laptop, work: laptop.place.pull, notes: [0.4] }
  },
  'another type for notes that were not sent': async () => {
    const { laptop, phone } = await two(text)
    await phone.read()
    await phone.typeset('a', 2)
    phone.turn(80)
    await phone.close()
    await written(laptop, 0.3)
    return { tab: laptop, work: laptop.place.flush, notes: [0.3] }
  },
  'a change of type': async () => {
    const { laptop } = await one(text)
    await written(laptop, 0.3)
    return { tab: laptop, work: async () => { await calmly(laptop.typeset('a', 3)); await laptop.place.flush() }, notes: [0.3] }
  },
  'a change of form': async () => {
    const { laptop } = await one(text)
    await laptop.bring('a.pages')
    await written(laptop, 0.3)
    return { tab: laptop, work: () => laptop.goOnIn('a.pages', () => 9), notes: [0.3] }
  },
  'the shelf': async () => {
    const { laptop } = await one(text)
    await written(laptop, 0.3)
    return { tab: laptop, work: async () => { await laptop.store.listBooks(); await laptop.place.pull() }, notes: [0.3] }
  },
}

const ARRIVAL = {
  'its way to a new device': async () => {
    const { account, laptop } = await one(text)
    await laptop.typeset('a', 2)
    await written(laptop, 0.3)
    await laptop.place.flush()
    const phone = await Tab.open(browserFor(account), { pull: false })
    return { tab: phone, work: () => phone.bring('a', text), notes: [0.3] }
  },
}

async function amidAll(act, check, works = { ...WORKS, ...ARRIVAL }, every = EVERY) {
  for (const [name, prepare] of Object.entries(works)) await atEveryMoment(prepare, act, (world, moment) => check(world, `${name}, ${moment}`), every)
}

async function isGone({ tab }, about) {
  assert.deepEqual(leftIn(tab), NOTHING_LEFT, about)
  tab.browser.offline = false
  await settle(tab)
  const other = await Tab.open(browserFor(tab.browser.account))
  for (const one of [tab, other]) assert.deepEqual(leftIn(one), NOTHING_LEFT, about)
  assert.equal(await tab.place.leave(), true, about)
}

test('a book that is taken off in the middle of any work leaves nothing behind, also without a connection', async () => {
  for (const offline of [false, true]) await amidAll(({ tab }) => { tab.browser.offline = offline; return tab.takeOff() }, isGone, WORKS)
})

test('an item that becomes private in the middle of any work leaves nothing behind', () => amidAll(({ tab }) => { tab.browser.account.hidden.add('a'); return calmly(tab.place.refresh('a')) }, async ({ tab }, about) => {
  await settle(tab)
  assert.deepEqual(leftIn(tab), NOTHING_LEFT, about)
}))

test('a book that is taken off and brought in again in the middle of any work starts anew everywhere', () => amidAll(({ tab }) => { void tab.takeOff(); return tab.bring('a', text) }, async ({ tab }, about) => {
  await settle(tab)
  const other = await Tab.open(browserFor(tab.browser.account))
  for (const notes of [[], [0.5]]) {
    if (notes.length) await written(tab, 0.5)
    await settle(tab, other)
    for (const one of [tab, other]) await hasOnly(one, notes, about)
    assert.equal(await tab.place.leave(), true, about)
  }
}, WORKS))

test('a book that is taken off and brought in again before the account has answered starts anew too', async () => {
  const laptop = await Tab.open(browserFor(new Account()))
  await laptop.bring('a', text)
  await written(laptop, 0.3)
  let answer
  laptop.trouble = ({ method }) => (method === 'PUT' ? new Promise((done) => { answer = done }) : null)
  const sending = laptop.place.flush()
  await until(() => answer)
  laptop.trouble = null
  void laptop.takeOff()
  await laptop.bring('a', text)
  answer()
  await sending
  const phone = await Tab.open(browserFor(laptop.browser.account))
  await settle(laptop, phone)
  for (const tab of [laptop, phone]) await hasOnly(tab, [])
})

test('a page that is closed in the middle of any work loses nothing', async () => {
  const removal = async () => { const { tab } = await WORKS['notes on their way here'](); await settle(tab); return { tab, work: () => tab.takeOff(), notes: null } }
  await amidAll(({ tab }) => { tab.isGone = true }, async ({ tab: { browser }, notes }, about) => {
    const again = await Tab.open(browser)
    await settle(again)
    const other = await Tab.open(browserFor(browser.account))
    await settle(other)
    for (const tab of [again, other]) {
      if (notes) await hasOnly(tab, notes, about)
      else assert.deepEqual(leftIn(tab), NOTHING_LEFT, about)
    }
    assert.equal(await again.place.leave(), true, about)
  }, { ...WORKS, ...ARRIVAL, 'its removal': removal })
})

const ACTS = {
  'its way to the account': (tab) => tab.place.flush(),
  'news': (tab) => tab.place.pull(),
  'its notes': (tab) => calmly(tab.place.refresh('a')),
  'another type': (tab) => calmly(tab.typeset('a', 3)),
  'the shelf': (tab) => tab.store.listBooks(),
  'a bookmark': (tab) => { if (tab.book()) tab.change('a', flagAt(tab.flag = 0.6, tab.book())) },
  'a note': (tab) => written(tab, tab.note = 0.5),
}

async function keepsAll({ tab, notes }, about) {
  await settle(tab)
  const other = await Tab.open(browserFor(tab.browser.account))
  await settle(tab, other)
  for (const one of [tab, other]) {
    await hasOnly(one, tab.note ? [...notes, tab.note] : notes, about)
    if (tab.flag) assert.ok(isFlagged(one.book(), tab.flag), about)
  }
  assert.equal(await tab.place.leave(), true, about)
}

for (const [name, act] of Object.entries(ACTS)) test(`${name} in the middle of any other work loses nothing`, () => amidAll(({ tab }) => act(tab), keepsAll))

test('no single moment tears a type from its notes, or keeps a book that is taken off', async () => {
  const pairs = [[ACTS['its way to the account'], 'a change of type', keepsAll], [ACTS['the shelf'], 'another type on its way here', keepsAll], [(tab) => tab.takeOff(), 'another type on its way here', isGone]]
  for (const [act, work, check] of pairs) await amidAll(({ tab }) => act(tab), check, { [work]: WORKS[work] }, 7)
})

test('an item that turns out to be private leaves nothing behind, whatever else happens', async () => {
  const ways = { 'a look': (tab) => tab.place.refresh('a'), 'a turned page': (tab) => { tab.turn(5); return tab.place.flush() } }
  for (const [name, find] of Object.entries(ways)) {
    const prepare = async () => {
      const { account, laptop } = await one(text)
      await written(laptop, 0.3)
      await laptop.place.flush()
      account.hidden.add('a')
      return { tab: laptop, work: () => find(laptop) }
    }
    const acts = { ...ACTS, 'its opening': (tab) => tab.read() }
    for (const [what, act] of Object.entries(acts)) await atEveryMoment(prepare, ({ tab }) => calmly(act(tab)), async ({ tab }, moment) => {
      if (tab.opened) assert.ok(tab.book(), `${name}, ${what}, ${moment}`)
      await tab.close()
      await settle(tab)
      assert.deepEqual(leftIn(tab), NOTHING_LEFT, `${name}, ${what}, ${moment}`)
    }, 7)
  }
})

test('books that arrive at the same time do not get into each other', async () => {
  const laptop = await Tab.open(browserFor(new Account()))
  await Promise.all([laptop.bring('a', text), laptop.bring('b'), laptop.bring('a.pages')])
  assert.deepEqual(['a', 'b', 'a.pages'].map((id) => [laptop.store.isHere(id), laptop.book(id)?.id, laptop.book(id)?.text?.choice.size]), [[true, 'a', 1], [true, 'b', undefined], [true, 'a.pages', undefined]])
})

test('all devices agree on a book that is taken off here while the first news of it arrive from elsewhere', async () => {
  const ends = new Set()
  const prepare = async () => {
    const { account, laptop } = await one(text)
    await written(laptop, 0.2)
    await laptop.place.flush()
    const phone = await Tab.open(browserFor(account), { pull: false })
    await phone.bring('a', text)
    return { tab: phone, laptop, work: phone.place.pull }
  }
  await atEveryMoment(prepare, ({ tab }) => tab.takeOff(), async ({ tab, laptop }, moment) => {
    await settle(tab, laptop)
    const found = await Promise.all([tab, laptop].map((one) => strokesOf(one)))
    assert.deepEqual([found[0], tab.browser.books.size], [found[1], laptop.browser.books.size], moment)
    ends.add(found[0].length)
  }, 5)
  assert.deepEqual(ends, new Set([0, 1]))
})

test('a note keeps a book that was opened before it was taken off elsewhere', async () => {
  const { account, laptop, phone } = await two()
  await phone.read()
  phone.browser.offline = true
  laptop.takeOff()
  await new Promise(setImmediate)
  account.now += 1000
  phone.write(5, stroke(0.1))
  await phone.close()
  phone.browser.offline = false
  await settle(phone, laptop)
  assert.deepEqual([account.rows.get('a').removed, await strokesOf(laptop)], [false, [0.1]])
})

test('a book that was taken off and is read again starts anew in the account', async () => {
  const { account, laptop } = await one()
  await laptop.read()
  laptop.turn(30)
  await laptop.close()
  laptop.browser.offline = true
  await laptop.takeOff()
  await laptop.read()
  laptop.turn(4)
  laptop.browser.offline = false
  await laptop.close()
  assert.deepEqual([account.rows.get('a').removed, account.rows.get('a').book.spread], [false, 4])
  assert.equal(await laptop.place.leave(), true)
})

test('the last words of a book that was taken off and brought in again do not bring its notes back', async () => {
  const { laptop } = await one()
  await written(laptop, 0.3)
  await laptop.place.flush()
  laptop.browser.offline = true
  await laptop.takeOff()
  await laptop.bring()
  laptop.turn(9)
  laptop.browser.offline = false
  laptop.place.lastWords()
  await new Promise(setImmediate)
  const again = await laptop.reload()
  await settle(again)
  assert.deepEqual([again.book().spread, await strokesOf(again)], [9, []])
})

test('once everything is sent and the book is closed, the browser knows it', async () => {
  const { laptop } = await one()
  await laptop.read()
  laptop.write(5, stroke(0.1))
  await laptop.place.flush()
  assert.equal(laptop.settled(), false)
  await laptop.close()
  for (const job of laptop.timers.splice(0)) job?.()
  await until(() => laptop.settled())
  laptop.turn(9)
  assert.equal(laptop.settled(), false)
})

test('a page turn is on its way to the account in three seconds, and quick turns do not put it off', async () => {
  const { account, laptop } = await one()
  await laptop.read()
  laptop.turn(20)
  await laptop.place.flush()
  await laptop.close()
  for (const job of laptop.timers.splice(0)) job?.()
  await until(() => laptop.settled())
  Object.assign(laptop, { timers: [], waits: [] })
  for (const leaf of [30, 31, 32]) laptop.turn(leaf)
  assert.deepEqual(laptop.waits, [3000])
  for (const job of laptop.timers.splice(0)) job?.()
  await until(() => account.rows.get('a').book.spread === 32)
})

test('an account that was set back gets everything again', async () => {
  const { account, laptop } = await one()
  const backup = structuredClone(account.rows.get('a'))
  await laptop.read()
  laptop.turn(30)
  laptop.write(5, stroke(0.1))
  await laptop.close()
  for (const state of [new Map([['a', backup]]), new Map()]) for (const isTold of [true, false]) {
    account.rows = structuredClone(state)
    if (isTold) await laptop.place.pull()
    else laptop.turn(laptop.book().spread + 1)
    await laptop.place.flush()
    assert.deepEqual([account.rows.get('a').book.spread, account.rows.get('a').marksTag !== null], [laptop.book().spread, true])
    assert.equal(await laptop.place.leave(), true)
  }
  assert.equal(laptop.book().spread, 32)
})

test('an account that was set back gets everything again, also when a device that knew nothing of it writes first', async () => {
  const firsts = { 'a place': (tab) => tab.turn(9), 'a note': (tab) => written(tab, 0.6), 'another type': async (tab) => { await tab.read(); await tab.typeset('a', 3); await tab.close() } }
  for (const [what, write] of Object.entries(firsts)) for (const keeps of ['the writer', 'a reader', 'a reader without the file']) {
    const about = `${keeps} has it, ${what} comes first`
    const { account, laptop, phone } = await two(text)
    const other = await Tab.open(browserFor(account))
    for (const tab of keeps.endsWith('file') ? [other] : [phone, other]) await tab.bring('a', text)
    const backup = structuredClone(account.rows)
    await written(laptop, 0.3)
    await settle(laptop, phone)
    account.rows = backup
    await write(other)
    await other.place.flush()
    const keeper = keeps === 'the writer' ? laptop : phone
    await settle(keeper, other)
    if (what === 'another type' && !keeper.store.isHere('a')) {
      assert.equal(await keeper.place.leave(), false, about)
      await keeper.read('a', text)
      await keeper.close()
      await settle(keeper, other)
    }
    for (const tab of [keeper, other]) await hasOnly(tab, what === 'a note' ? [0.3, 0.6] : [0.3], about)
    assert.deepEqual([keeper.book().pages, await keeper.place.leave()], [other.book().pages, true], about)
  }
})

test('a bookmark that was set after the account was set back stays when the file of its book comes again', async () => {
  const { account, laptop, phone } = await two(text)
  account.rows.clear()
  for (const tab of [phone, laptop]) await tab.place.pull()
  phone.browser.offline = true
  phone.change('a', flagAt(0.4, phone.book()))
  await phone.bring('a', text)
  await laptop.place.flush()
  phone.browser.offline = false
  await settle(phone, laptop)
  for (const tab of [phone, laptop]) assert.ok(isFlagged(tab.book(), 0.4))
})

test('what was erased stays erased for a device and an account that name no writers yet', async () => {
  const { account, laptop, phone } = await two()
  await written(laptop, 0.3)
  await settle(laptop, phone)
  delete account.rows.get('a').writes
  const { storage } = phone.browser
  const name = 'library.reading.a@7'
  storage.setItem(name, JSON.stringify({ ...JSON.parse(storage.getItem(name)), by: undefined }))
  const later = await phone.reload()
  await laptop.read()
  laptop.ink.set(31, [])
  laptop.unsaved.add(31)
  await laptop.close()
  await settle(later, laptop)
  for (const tab of [later, laptop]) assert.deepEqual(await strokesOf(tab), [])
})

test('an account that denies every record is not asked for ever', async () => {
  const { account, laptop } = await one()
  let asked = 0
  account.answer = () => {
    asked += 1
    if (asked > 50) throw new Error('It is asked for ever.')
    return [404, { error: { code: 'not_found' } }]
  }
  laptop.turn(9)
  assert.equal(await laptop.place.flush(), false)
  assert.ok(asked < 10)
})

const shelfOf = async (tab) => (await tab.store.listBooks()).map(({ id }) => id)

async function twoNames() {
  const account = new AccountOfFiles()
  const laptop = await Tab.open(browserFor(account))
  account.names.set('b', 'a')
  await laptop.read('b')
  laptop.write(31, stroke(0.3), 'b')
  await laptop.close()
  return { account, laptop }
}

test('two books of one file are one on the shelf, with what was written in both', async () => {
  const account = new AccountOfFiles()
  let laptop = await Tab.open(browserFor(account))
  for (const [id, x] of [['a', 0.1], ['b', 0.2]]) {
    await laptop.read(id)
    laptop.write(1 + Math.floor(100 * x), stroke(x), id)
    await laptop.close()
  }
  laptop.browser.offline = true
  await laptop.read('b')
  laptop.turn(30, 'b')
  laptop.write(41, stroke(0.4), 'b')
  await calmly(laptop.close())
  laptop.browser.offline = false
  account.names.set('b', 'a')
  account.rows.delete('b')
  laptop = await laptop.reload()
  await settle(laptop)
  assert.deepEqual(await shelfOf(laptop), ['a'])
  for (const id of ['a', 'b']) assert.deepEqual([await strokesOf(laptop, id), laptop.book(id).spread], [[0.1, 0.2, 0.4], 30])
  assert.equal(account.log.some(({ method }) => method === 'DELETE'), false)
  assert.equal(await laptop.place.leave(), true)
  const phone = await Tab.open(browserFor(account))
  await phone.read()
  assert.deepEqual([[...phone.browser.books.keys()], await strokesOf(phone), phone.book().spread], [['a'], [0.1, 0.2, 0.4], 30])
})

async function readOld() {
  const account = new AccountOfEditions()
  const laptop = await Tab.open(browserFor(account))
  await laptop.read('a', { file: 'old' })
  laptop.write(31, stroke(0.3))
  laptop.turn(20)
  await laptop.close()
  return { account, laptop }
}

test('a new edition with the same pages keeps the place and the notes, also those that were not sent', async () => {
  const { account, laptop } = await readOld()
  laptop.browser.offline = true
  await laptop.read('a', { file: 'old' })
  laptop.write(41, stroke(0.4))
  await calmly(laptop.close())
  account.replace(false)
  laptop.browser.offline = false
  await laptop.read('a', { file: 'new' })
  assert.deepEqual([await strokesOf(laptop), laptop.book().spread, laptop.file()], [[0.3, 0.4], 20, 'new'])
  await laptop.close()
  const phone = await Tab.open(browserFor(account))
  await phone.read('a', { file: 'new' })
  assert.deepEqual([await strokesOf(phone), [...account.rows.keys()]], [[0.3, 0.4], ['new']])
})

test('notes that stay with the old edition do not get into the new one', async () => {
  const { account, laptop } = await readOld()
  laptop.browser.offline = true
  await laptop.read('a', { file: 'old' })
  laptop.write(41, stroke(0.4))
  await calmly(laptop.close())
  account.replace(true)
  laptop.browser.offline = false
  const phone = await Tab.open(browserFor(account))
  await phone.read('a', { file: 'new' })
  phone.write(51, stroke(0.5))
  await phone.close()
  await laptop.read('a', { file: 'new' })
  assert.deepEqual([await strokesOf(laptop), laptop.file()], [[0.5], 'new'])
  await laptop.close()
  await settle(laptop, phone)
  for (const tab of [laptop, phone]) {
    await tab.read('old name', { file: 'old' })
    await tab.close()
    assert.deepEqual([await strokesOf(tab, 'old name'), await strokesOf(tab)], [[0.3, 0.4], [0.5]])
    assert.equal(await tab.place.leave(), true)
  }
})

test('the shelf shows both editions if both were read, and a book that waits for the account keeps its file', async () => {
  const { account, laptop } = await readOld()
  account.replace(true)
  await settle(laptop)
  assert.deepEqual((await shelfOf(laptop)).length, 1)
  laptop.browser.offline = true
  await laptop.read('a', { file: 'old' })
  laptop.write(61, stroke(0.6))
  await calmly(laptop.close())
  await calmly(laptop.bring('a', { file: 'new' }))
  assert.deepEqual([await strokesOf(laptop), laptop.file()], [[0.3, 0.6], 'old'])
  laptop.browser.offline = false
  await laptop.read('a', { file: 'new' })
  await laptop.close()
  await settle(laptop)
  assert.deepEqual((await shelfOf(laptop)).toSorted(), ['a', 'old name'])
  await laptop.place.bringMarks('old name')
  assert.deepEqual([await strokesOf(laptop), await strokesOf(laptop, 'old name')], [[], [0.3, 0.6]])
})

test('a book that is known but not here takes no notes of the old edition into the new one', async () => {
  const { account } = await readOld()
  const phone = await Tab.open(browserFor(account))
  await calmly(phone.place.bringMarks('a'))
  assert.deepEqual([await strokesOf(phone), phone.store.isHere('a')], [[0.3], false])
  account.replace(true)
  await phone.read('a', { file: 'new' })
  await phone.close()
  await settle(phone)
  assert.deepEqual([await strokesOf(phone), account.rows.get('new').marks], [[], null])
  await phone.read('old name', { file: 'old' })
  assert.deepEqual(await strokesOf(phone, 'old name'), [0.3])
})

test('a removal takes the edition that was read, and not the other one', async () => {
  const { account, laptop } = await readOld()
  account.replace(true)
  const phone = await Tab.open(browserFor(account))
  await phone.read('a', { file: 'new' })
  phone.turn(9)
  await phone.close()
  await laptop.takeOff()
  await settle(laptop, phone)
  assert.deepEqual([account.rows.get('old').removed, account.rows.get('new').removed], [true, false])
})

test('a second tab that learns the other name of a file takes no note away', async () => {
  const { account, laptop } = await twoNames()
  await laptop.read('b')
  const second = await Tab.open(laptop.browser)
  await settle(second)
  assert.deepEqual(await shelfOf(second), ['a'])
  laptop.write(61, stroke(0.6), 'b')
  await laptop.close()
  const phone = await Tab.open(browserFor(account))
  await phone.read()
  assert.deepEqual(await strokesOf(phone), [0.3, 0.6])
})

test('a book with another name gives everything again after the account was set back', async () => {
  for (const hasRecord of [true, false]) {
    const account = new AccountOfFiles()
    const laptop = await Tab.open(browserFor(account))
    account.names.set('b', 'a')
    await laptop.bring('b')
    await laptop.place.flush()
    const backup = structuredClone(account.rows)
    await laptop.read('b')
    laptop.write(31, stroke(0.3), 'b')
    await laptop.close()
    await laptop.place.pull()
    account.rows = hasRecord ? backup : new Map()
    await laptop.place.pull()
    await laptop.place.flush()
    const phone = await Tab.open(browserFor(account))
    await phone.read()
    assert.deepEqual(await strokesOf(phone), [0.3], `the backup has the book: ${hasRecord}`)
  }
})

test('what is written under one name does not hide that a note under the other name was lost', async () => {
  const { account, laptop } = await twoNames()
  await settle(laptop)
  for (const [name, other] of [['a', 'b'], ['b', 'a']]) {
    const backup = structuredClone(account.rows)
    const x = name === 'a' ? 0.6 : 0.8
    await laptop.read(name)
    laptop.write(1 + Math.floor(100 * x), stroke(x), name)
    await laptop.close()
    account.rows = backup
    await laptop.read(other)
    laptop.turn(50 * x, other)
    await laptop.close()
    await settle(laptop)
  }
  const phone = await Tab.open(browserFor(account))
  await phone.read()
  assert.deepEqual(await strokesOf(phone), [0.3, 0.6, 0.8])
})

test('what is erased elsewhere stays erased in a book with another name, and nothing is sent twice', async () => {
  const { account, laptop } = await twoNames()
  await settle(laptop)
  const phone = await Tab.open(browserFor(account))
  await phone.read()
  phone.ink.set(31, [])
  phone.unsaved.add(31)
  await phone.close()
  await settle(laptop, phone)
  for (const [tab, id] of [[laptop, 'a'], [laptop, 'b'], [phone, 'a']]) assert.deepEqual(await strokesOf(tab, id), [])
  const sent = account.log.filter(({ method }) => method === 'PUT').length
  await settle(await laptop.reload())
  assert.equal(account.log.filter(({ method }) => method === 'PUT').length, sent)
})

test('a file is taken off under all its names', async () => {
  for (const [name, offline] of [['a', false], ['b', false], ['a', true], ['b', true]]) {
    const { account, laptop } = await twoNames()
    if (name === 'a') await settle(laptop)
    laptop.browser.offline = offline
    await laptop.takeOff(name)
    assert.deepEqual([...laptop.browser.books.keys()], [])
    laptop.browser.offline = false
    const later = await laptop.reload()
    await settle(later)
    assert.deepEqual([[...later.browser.books.keys()], account.rows.get('a').removed, await later.place.leave()], [[], true, true], `${name}, ${offline}`)
  }
})

test('the shelf shows one book also when the names of a file change places', async () => {
  const { account, laptop } = await twoNames()
  await settle(laptop)
  account.names = new Map([['a', 'b']])
  account.rows = new Map([['b', { ...account.rows.get('a'), id: 'b' }]])
  await settle(laptop)
  assert.deepEqual(await shelfOf(laptop), ['b'])
  for (const id of ['a', 'b']) assert.deepEqual(await strokesOf(laptop, id), [0.3])
  assert.equal(await laptop.place.leave(), true)
})

test('a book that this browser knows of but does not have comes again', async () => {
  const { phone } = await two()
  phone.browser.books.clear()
  const again = await Tab.open(phone.browser)
  assert.equal(again.book()?.pages, 100)
})

test('two tabs of one browser do not hide unsent notes from each other', async () => {
  const { account, laptop: one } = await two()
  await one.bring('b')
  await one.place.flush()
  const other = await Tab.open(one.browser)
  one.browser.offline = true
  await one.read()
  one.write(5, stroke(0.1))
  await one.close()
  await other.read('a')
  other.turn(3)
  one.browser.offline = false
  await other.close()
  assert.equal(await other.place.leave(), true)
  assert.notEqual(account.rows.get('a').marksTag, null)
})

test('a missed flag is found by looking at the notes themselves', async () => {
  const { account, laptop } = await one()
  await laptop.engine.putMarks('a', 4, [stroke(0.5)])
  await laptop.place.flush()
  assert.equal(account.rows.get('a').marksTag, null)
  assert.equal(await laptop.place.leave(), true)
  assert.notEqual(account.rows.get('a').marksTag, null)
})

test('notes that are too large stay here, and the place goes on being sent, but not another type', async () => {
  const { account, laptop } = await one(text)
  await laptop.read()
  laptop.write(5, { x: 0.1, much: randomBytes(7_000_000).toString('base64') })
  laptop.turn(8)
  await laptop.close()
  await laptop.place.flush()
  assert.deepEqual([account.rows.get('a').book.spread, account.rows.get('a').marksTag, laptop.told], [8, null, 1])
  assert.equal(account.log.some(({ body }) => body?.marks), false)
  await laptop.typeset('a', 2)
  assert.equal(await laptop.place.leave(), false)
  const requests = account.log.length
  await laptop.place.flush()
  assert.deepEqual([account.log.length, account.rows.get('a').book.pages, laptop.book().pages], [requests, 100, 200])
})

test('a late change does not bring back a book that was taken off', async () => {
  const { laptop } = await one()
  const book = laptop.book()
  await laptop.takeOff()
  const { putBook, putBooks, putMarks, resetBook, turnBook } = laptop.store
  const marks = new Map([[1, [stroke(0.1)]]])
  await Promise.all([putBook(book), putBooks([book]), putMarks('a', ...[...marks][0]), resetBook(book, null, {}, marks), turnBook(book, marks)])
  assert.deepEqual(leftIn(laptop), NOTHING_LEFT)
})

test('an item that became private leaves the shelf, also with notes that were never fetched', async () => {
  const { account, laptop, phone } = await two()
  await laptop.read()
  laptop.write(5, stroke(0.1))
  await laptop.close()
  await phone.place.pull()
  account.hidden.add('a')
  const later = await Tab.open(phone.browser)
  await later.place.flush()
  assert.deepEqual([later.book(), later.browser.books.size, await later.place.leave()], [undefined, 0, true])
  await laptop.place.refresh('a')
  assert.deepEqual([laptop.book(), laptop.browser.books.size], [undefined, 0])
})

const text = { pages: 100, text: { style: 'novel', choice: { size: 1 } } }

test('a broken record in the account does not reach the shelf, and is put right', async () => {
  const { account, laptop } = await one()
  Object.assign(account.rows.get('a'), { revision: 5, book: { spread: 1 } })
  const phone = await Tab.open(browserFor(account))
  assert.equal(phone.book(), undefined)
  await laptop.place.pull()
  await laptop.place.flush()
  assert.deepEqual([laptop.book().pages, account.rows.get('a').book.pages], [100, 100])
})

test('a type that was changed elsewhere is taken over by an open book, with its notes', async () => {
  const { account, laptop, phone } = await two(text)
  await laptop.read()
  laptop.write(6, stroke(0.05))
  await laptop.place.flush()
  await settle(phone)
  await phone.read()
  await phone.typeset('a', 4)
  phone.write(101, stroke(0.25))
  await phone.close()
  laptop.write(91, stroke(0.9))
  await laptop.place.refresh('a')
  await laptop.close()
  assert.equal(account.rows.get('a').book.pages, 400)
  await settle(laptop, phone)
  for (const tab of [laptop, phone]) assert.deepEqual([tab.book().pages, await strokesOf(tab)], [400, [0.05, 0.25, 0.9]])
})

test('a type that an open book takes over is not sent back, and what was erased with it stays erased', async () => {
  const { account, laptop, phone } = await two({ ...text, bookmarks: [20], flagNames: { 20: 0.41 } })
  for (const x of [0.3, 0.6]) await written(laptop, x)
  await laptop.read()
  await laptop.place.flush()
  await settle(phone)
  await phone.bring('a', text)
  await phone.store.putMarks('a', 31, [])
  await phone.typeset('a', 2)
  await phone.place.flush()
  await laptop.place.refresh('a')
  assert.deepEqual([laptop.book().pages, await strokesOf(laptop)], [200, [0.6]])
  const requests = account.log.length
  await laptop.place.flush()
  assert.equal(account.log.length, requests)
})

test('an open book that cannot be set anew keeps its type and its file until it is closed', async () => {
  const { laptop, phone } = await two(text)
  await laptop.read()
  laptop.setAnew = async () => { throw new Error('A font is missing') }
  await phone.bring('a', text)
  await phone.typeset('a', 2)
  await phone.place.flush()
  await laptop.place.pull()
  assert.deepEqual([laptop.book().pages, laptop.dropped], [100, []])
  await laptop.close()
  await laptop.place.flush()
  assert.deepEqual([laptop.book().pages, laptop.dropped], [200, ['a']])
})

test('large type that was read on in counts as such, also when the account has small type', async () => {
  const { account, laptop } = await one(text)
  await written(laptop, 0.7)
  laptop.turn(40)
  await laptop.place.flush()
  const slow = await Tab.open(browserFor(account), { pull: false })
  await slow.read('a', text)
  await slow.typeset('a', 4)
  slow.turn(10)
  await slow.place.flush()
  assert.deepEqual([slow.book().pages, slow.book().spread], [100, 3])
})

test('a text without its file and without notes of its own takes every type that the account gets', async () => {
  const { laptop, phone } = await two(text)
  await written(laptop, 0.3)
  await phone.store.putMarks('a', 3, [])
  for (const size of [3, 2]) {
    await laptop.typeset('a', size)
    await laptop.place.flush()
    await phone.place.refresh('a')
    assert.deepEqual([phone.book().pages, await strokesOf(phone)], [100 * size, [0.3]])
  }
  assert.equal(await phone.place.leave(), true)
})

test('the last note stays erased when the type changes elsewhere, also without the file', async () => {
  const { laptop, phone } = await two(text)
  await written(laptop, 0.001)
  await settle(laptop, phone)
  phone.browser.offline = true
  await phone.store.putMarks('a', 1, [])
  await laptop.typeset('a', 3)
  await laptop.place.flush()
  phone.browser.offline = false
  await settle(phone, laptop)
  for (const tab of [laptop, phone]) assert.deepEqual([tab.book().pages, await strokesOf(tab)], [300, []])
})

test('a closed book is typeset again at its next opening', async () => {
  const { laptop, phone } = await two(text)
  await phone.read()
  phone.turn(20)
  phone.write(41, stroke(0.4))
  await phone.typeset('a', 2)
  await phone.close()
  await laptop.place.pull()
  assert.deepEqual([laptop.dropped, laptop.book().pages, laptop.book().spread, await pagesOf(laptop)], [['a'], 200, 40, [81]])
})

test('a shelf, a binding and a bookmark that were chosen here stay when the type changes', async () => {
  const ways = {
    'the other device sets the type of a closed book': [() => {}, (phone) => phone.typeset('a', 2), 200],
    'the other device sets the type of a book with a note that was not sent': [(laptop) => written(laptop, 0.3), (phone) => phone.typeset('a', 2), 200],
    'the other device sets the type of a book that is open here': [(laptop) => laptop.read(), (phone) => phone.typeset('a', 2), 200],
    'the type is set here': [(laptop) => laptop.typeset('a', 3), (phone) => phone.turn(9), 300],
    'both set the type': [(laptop) => laptop.typeset('a', 2), async (phone) => { await phone.typeset('a', 3); phone.turn(9) }, 300],
    'both set the same type': [(laptop) => laptop.typeset('a', 2), (phone) => phone.typeset('a', 2), 200],
  }
  for (const [name, [here, there, pages]] of Object.entries(ways)) {
    const { laptop, phone } = await two({ ...text, bookmarks: [20], flagNames: { 20: 0.41 } })
    await phone.read()
    await here(laptop)
    laptop.change('a', { shelf: 's-1', look: { cloth: 'blue', material: 'leather' }, ...flagAt(0.2, laptop.book()) })
    await there(phone)
    phone.change('a', flagAt(0.8, phone.book()))
    await phone.close()
    await laptop.place.flush()
    if (laptop.opened) await laptop.close()
    await settle(laptop, phone)
    for (const book of [laptop.book(), phone.book()]) {
      assert.deepEqual([book.pages, book.shelf, book.look.material], [pages, 's-1', 'leather'], name)
      for (const x of [0.2, 0.41, 0.8]) assert.ok(isFlagged(book, x), `${name}, ${x}`)
    }
  }
})

test('a PDF that was turned round elsewhere keeps the place and the bookmark that were made here', async () => {
  const { laptop, phone } = await two({ bookmarks: [3, 8, 20] })
  laptop.turn(30)
  laptop.change('a', { bookmarks: [3, 8, 10, 20] })
  phone.change('a', { turned: 100, bookmarks: [42, 47] })
  await phone.place.flush()
  await settle(laptop, phone)
  for (const { turned, spread, bookmarks } of [laptop.book(), phone.book()]) assert.deepEqual([turned, spread, bookmarks], [100, 20, [40, 42, 47]])
})

test('a type that cannot be set here leaves the notes of both devices where they are, until it can', async () => {
  const { account, laptop, phone } = await two(text)
  await written(laptop, 0.3)
  await laptop.store.forgetFile('a')
  await phone.read()
  await phone.typeset('a', 2)
  phone.write(pageFor(phone, 0.25), stroke(0.25))
  await phone.close()
  await laptop.place.flush()
  const requests = account.log.length
  await laptop.place.flush()
  assert.deepEqual([account.log.length, await laptop.place.leave()], [requests, false])
  await hasOnly(laptop, [0.3])
  await hasOnly(phone, [0.25])
  await laptop.read()
  await hasOnly(laptop, [0.25, 0.3])
  await laptop.close()
  await settle(laptop, phone)
  for (const tab of [laptop, phone]) await hasOnly(tab, [0.25, 0.3])
})

test('the last words tell the place, but not another type without its notes', async () => {
  const { account, laptop } = await one(text)
  await written(laptop, 0.3)
  await laptop.place.flush()
  const told = async () => {
    laptop.place.lastWords()
    await new Promise(setImmediate)
    const { pages, spread } = account.rows.get('a').book
    return [pages, spread]
  }
  laptop.turn(30)
  assert.deepEqual(await told(), [100, 30])
  const { writes, revision } = account.rows.get('a')
  assert.deepEqual(writes, { [`${laptop.browser.storage.getItem('library.browser@7')}.a`]: revision })
  await laptop.place.pull()
  await laptop.typeset('a', 2)
  assert.deepEqual(await told(), [100, 30])
  await (await laptop.reload()).place.flush()
  assert.deepEqual([account.rows.get('a').book.pages, Object.keys(account.rows.get('a').writes).length], [200, 1])
})

test('a change of type and a turned page do not undo each other', async () => {
  const { laptop, phone } = await two(text)
  await laptop.typeset('a', 3)
  phone.turn(10)
  await phone.place.flush()
  await settle(laptop, phone)
  for (const tab of [laptop, phone]) assert.equal(tab.book().pages, 300)
})

async function bothForms() {
  const { account, laptop, phone } = await two(text)
  await laptop.bring('a.pages')
  await laptop.place.flush()
  await settle(phone)
  return { account, laptop, phone }
}
const notesOf = (tab) => Promise.all(['a', 'a.pages'].map((id) => strokesOf(tab, id)))

test('a change of form takes the place along, and each form keeps its notes', async () => {
  const { laptop, phone } = await bothForms()
  await laptop.read()
  laptop.turn(20)
  laptop.write(41, stroke(0.4))
  await laptop.goOnIn('a.pages', () => 9)
  laptop.write(7, stroke(0.07), 'a.pages')
  await laptop.close()
  await settle(phone)
  assert.deepEqual([phone.front(), phone.book('a.pages').spread, await notesOf(phone)], ['a.pages', 9, [[0.4], [0.07]]])
  await phone.goOnIn('a', () => 21)
  await phone.place.flush()
  await settle(laptop)
  assert.deepEqual([laptop.front(), laptop.book().spread, await notesOf(laptop)], ['a', 21, [[0.4], [0.07]]])
})

test('a book goes on in the form that was read last, and the text that is asked for goes on where the pages were left', async () => {
  const { laptop, phone } = await bothForms()
  await laptop.typeset('a', 2)
  await laptop.read('a.pages')
  laptop.turn(12, 'a.pages')
  await laptop.close()
  await settle(phone)
  assert.equal(phone.front(), 'a.pages')
  await phone.read('a')
  await phone.close()
  await settle(laptop, phone)
  for (const tab of [laptop, phone]) assert.deepEqual([tab.front(), tab.book().spread, tab.book('a.pages').spread], ['a', 24, 12])
})

test('the way back to the other form leads to the page that was left, unless something was read since', async () => {
  const { laptop, phone } = await bothForms()
  await laptop.typeset('a', 2)
  const goOn = async (id, spread) => { await laptop.goOnIn(id, () => spread); return laptop.book(id).spread }
  await laptop.read('a')
  assert.equal(await goOn('a.pages', 5), 5)
  laptop.turn(12, 'a.pages')
  await laptop.close()
  await laptop.read('a')
  assert.deepEqual([laptop.book().spread, await goOn('a.pages', 3), await goOn('a', 3)], [24, 12, 24])
  laptop.turn(30)
  assert.deepEqual([await goOn('a.pages', 7), await goOn('a', 3)], [7, 30])
  assert.equal(await goOn('a.pages', 3), 7)
  await laptop.close()
  await laptop.read('a')
  assert.equal(laptop.book().spread, 30)
  await settle(phone)
  await phone.read('a.pages')
  phone.turn(20, 'a.pages')
  await phone.close()
  await laptop.place.pull()
  assert.deepEqual([laptop.book('a.pages').spread, await goOn('a.pages', 3)], [20, 3])
})

test('a book keeps a form once it has a place, a bookmark or a note in it', async () => {
  for (const use of [(tab) => tab.turn(4), (tab) => tab.change('a', { bookmarks: [2] }), (tab) => { tab.write(5, stroke(0.1)); tab.save() }]) {
    const { laptop, phone } = await bothForms()
    await laptop.read()
    assert.equal(laptop.place.formInUse('a'), undefined)
    use(laptop)
    assert.equal(laptop.place.formInUse('a'), 'a')
    await laptop.close()
    await settle(phone)
    assert.equal(phone.place.formInUse('a.pages'), 'a')
  }
})

test('another type on one device does not bring the text in front of the pages that are read on the other', async () => {
  const { laptop, phone } = await bothForms()
  await laptop.read()
  laptop.turn(20)
  await laptop.close()
  await settle(phone)
  laptop.browser.offline = true
  await laptop.typeset('a', 3)
  await phone.goOnIn('a.pages', () => 9)
  await phone.place.flush()
  laptop.browser.offline = false
  await settle(laptop, phone)
  for (const tab of [laptop, phone]) assert.deepEqual([tab.front(), tab.book().pages, tab.book().spread], ['a.pages', 300, 60])
})

test('a removed book goes in both forms, and stays in both while one of them is open', async () => {
  const { account, laptop, phone } = await bothForms()
  await laptop.read('a.pages')
  laptop.write(5, stroke(0.05), 'a.pages')
  await laptop.close()
  await laptop.read('a')
  laptop.write(9, stroke(0.09))
  await laptop.close()
  await settle(phone)
  await phone.read('a.pages')
  laptop.takeOff()
  await new Promise(setImmediate)
  assert.deepEqual([...account.rows.values()].map(({ removed }) => removed), [true, true])
  await phone.place.pull()
  await phone.close()
  await phone.place.flush()
  assert.deepEqual([[...account.rows.values()].map(({ removed }) => removed), await notesOf(phone)], [[false, false], [[0.09], [0.05]]])
  const third = await Tab.open(browserFor(account))
  await settle(third)
  assert.deepEqual(await notesOf(third), [[0.09], [0.05]])
  phone.takeOff()
  await new Promise(setImmediate)
  await third.place.pull()
  for (const tab of [phone, third]) assert.deepEqual(leftIn(tab), NOTHING_LEFT)
  assert.deepEqual(new Set(third.dropped), new Set(['a', 'a.pages']))
})

test('news of one book are asked for alone', async () => {
  const { account, laptop, phone } = await bothForms()
  await laptop.bring('b')
  await laptop.read('a.pages')
  laptop.turn(12, 'a.pages')
  laptop.change('b', { spread: 7 })
  await laptop.close()
  account.log.length = 0
  assert.equal(await phone.place.pull('a'), true)
  assert.deepEqual([phone.book('a.pages').spread, phone.book('b'), account.log.length], [12, undefined, 1])
  await phone.place.pull()
  assert.equal(phone.book('b').spread, 7)
})

function chance(seed) {
  let state = seed
  return (below) => {
    state = (Math.imul(state ^ (state >>> 15), 2246822519) + 0x9e3779b9) | 0
    return ((state ^ (state >>> 13)) >>> 0) % below
  }
}

async function simulate(seed, steps, { forms = ['a'], removal = false, backups = false, ...more }) {
  const random = chance(seed)
  const account = new Account()
  const browsers = Array.from({ length: 3 }, () => browserFor(account))
  const tabsOf = await Promise.all(browsers.map((browser) => Tab.open(browser)))
  const written = new Map()
  const erased = new Set()
  const flagged = new Set()
  const unflagged = new Set()
  let last = null
  let removedAt = 0
  let backup = null
  const story = []
  const isText = (id) => !!more.text && !id.endsWith(PAGES)
  const makeOf = (id) => (isText(id) || !more.text ? structuredClone(more) : { pages: 100 })
  const pageOf = (tab, id, x) => 1 + Math.floor(x * (isText(id) ? tab.book(id).pages : 100))
  const firstOf = ({ pages }) => (FIRST_PAGES + 1) * pages / 100
  const anySpread = (tab, id) => firstOf(tab.book(id)) + random(tab.book(id).pages / 2 - firstOf(tab.book(id)) + 1)
  const turnOn = (tab, id) => {
    const spread = anySpread(tab, id)
    if (spread !== tab.book(id).spread) last = { id, share: spread / tab.book(id).pages }
    tab.turn(spread, id)
  }
  const goOnFrom = (tab, id, share) => {
    last = { id, share }
    if (tab.book(id)?.spread < firstOf(tab.book(id))) turnOn(tab, id)
  }

  const readOn = async (tab, id) => {
    const since = account.now
    await tab.read(id, makeOf(id))
    const { placeAt, spread, pages } = tab.book(id)
    if (placeAt >= since) goOnFrom(tab, id, spread / pages)
  }

  for (let step = 0; step < steps; step += 1) {
    const which = random(3)
    const browser = browsers[which]
    const tab = tabsOf[which]
    await tab.held
    account.now += 1 + random(50)
    const act = random(16 + 2 * (forms.length - 1) + removal + backups)
    const id = tab.opened ?? tab.front() ?? 'a'
    story.push(`${which}:${act}`)
    if (act === 0) browser.offline = !browser.offline
    else if (act === 1) {
      if (random(2)) tab.place.lastWords()
      if (random(2)) await new Promise(setImmediate)
      tabsOf[which] = await tab.reload()
    } else if (!tab.book(id)) {
      const job = removal && random(3) ? tab.place.flush() : tab.bring(id, makeOf(id))
      if (random(2)) await job
    }
    else if (act === 2) { if (tab.opened) await tab.close(); else await readOn(tab, id) }
    else if (act === 3) { tab.trouble = () => ['unsent', 'unheard', null][random(3)]; await tab.place.flush(); tab.trouble = null }
    else if (act <= 7) {
      const job = act <= 5 ? tab.place.flush() : act === 6 ? calmly(tab.place.refresh(id)) : calmly(tab.place.pull(random(2) ? null : 'a'))
      if (!random(4)) void tab.store.listBooks()
      if (random(2)) await job
      else {
        for (let k = random(30); k > 0; k -= 1) await null
        continue
      }
    }
    else if (act <= 10) turnOn(tab, id)
    else if (act === 11) {
      const { pages, bookmarks, flagNames = {} } = tab.book(id)
      const x = (1 + random(15)) / 16
      const flag = bookmarks.length && !random(3) ? bookmarks[random(bookmarks.length)] : leafOf(x, pages)
      if (bookmarks.includes(flag)) {
        const { [flag]: name, ...names } = flagNames
        unflagged.add(`${id} ${name}`)
        tab.change(id, { bookmarks: bookmarks.filter((other) => other !== flag), flagNames: names })
      } else {
        flagged.add(`${id} ${x}`)
        tab.change(id, flagAt(x, tab.book(id)))
      }
    } else if (act <= 13) {
      if (!tab.opened) await readOn(tab, id)
      if (tab.opened !== id) continue
      const x = (step * 7919 + random(997)) % PLACES / PLACES + step / 1e6
      tab.write(pageOf(tab, id, x), stroke(x), id)
      written.set(x, { id, at: account.now })
      if (random(3)) tab.save()
      if (random(2)) await tab.db
    } else if (act === 14 && tab.opened) {
      const all = [...tab.ink].flatMap(([page, strokes]) => strokes.map((one) => [page, one]))
      if (all.length) {
        const [page, one] = all[random(all.length)]
        tab.ink.set(page, tab.ink.get(page).filter((other) => other !== one))
        tab.unsaved.add(page)
        tab.save()
        erased.add(one.x)
      }
    } else if (act === 15 && isText(id)) await calmly(tab.typeset(id, 1 + random(4)))
    else if (act === 17 && !tab.opened && id === 'a.pages') await readOn(tab, 'a')
    else if (act === 16 || act === 17) {
      const to = otherOf(id)
      const share = await tab.goOnIn(to, () => anySpread(tab, to), makeOf(to))
      if (share !== null) goOnFrom(tab, to, share)
    } else if (act === 18 && backups) {
      if (backup && random(2)) account.rows = structuredClone(backup)
      else backup = structuredClone(account.rows)
    } else if (act === 18 && !tab.opened) {
      tab.takeOff()
      removedAt = account.now
      last = null
    }
    await new Promise(setImmediate)
  }

  for (const browser of browsers) browser.offline = false
  for (const tab of tabsOf) if (tab.opened) await tab.close()
  await settle(...tabsOf)
  const ends = []
  for (const [k, browser] of browsers.entries()) {
    const tab = await Tab.open(browser)
    await settle(tab)
    ends[k] = tab
  }
  await settle(...ends)
  if (backups || removal) for (const tab of ends) if (!await tab.place.leave()) {
    for (const id of new Set(['a', last?.id ?? 'a'])) { await tab.read(id, makeOf(id)); await tab.close() }
    await settle(...ends)
  }
  const about = `seed ${seed}: ${story.join(' ')}`
  const stored = (book) => book && JSON.parse(JSON.stringify({ ...book, openedAt: 0 }))
  const found = await Promise.all(ends.filter((tab) => tab.front()).map(async (tab) => ({
    front: tab.front(),
    books: Object.fromEntries(forms.map((id) => [id, stored(tab.book(id))])),
    strokes: Object.fromEntries(await Promise.all(forms.map(async (id) => [id, await strokesOf(tab, id)]))),
  })))
  const [first, ...rest] = found
  for (const other of rest) assert.deepEqual(other, first, about)
  if (removal) assert.ok([0, 3].includes(found.length), `the book is not taken off everywhere, ${about}`)
  if (!first) return
  for (const tab of ends) {
    for (const id of forms) {
      const strokes = [...(await tab.store.getMarks(id))].flatMap(([page, list]) => list.map(({ x }) => [page, x]))
      assert.equal(new Set(strokes.map(([, x]) => x)).size, strokes.length, `a note is there twice, ${about}`)
      for (const [page, x] of strokes) assert.equal(page, pageOf(tab, id, x), `a note is on another page, ${about}`)
    }
  }
  for (const [x, { id, at }] of written) if (!erased.has(x) && at > removedAt) assert.ok(first.strokes[id].includes(x), `a note was lost, ${about}`)
  if (!removal) for (const flag of flagged) if (!unflagged.has(flag)) {
    const [id, x] = flag.split(' ')
    assert.ok(isFlagged(first.books[id], Number(x)), `a bookmark was lost, ${about}`)
  }
  if (last) assert.equal(first.front, last.id, `the other form is in front, ${about}`)
  if (last) { const { spread, pages } = first.books[last.id]; assert.ok(Math.abs(spread / pages - last.share) < (isText(last.id) ? 0.02 : 1e-9), `the last place was lost, ${about}`) }
  for (const tab of ends) assert.equal(await tab.place.leave(), true, `not everything was sent, ${about}`)
}

const both = { ...text, forms: ['a', 'a.pages'] }
for (const [name, more] of [['a PDF', { pages: 100 }], ['a text whose type changes', text], ['a book in two forms', both], ['a book in two forms that is taken off now and then', { ...both, removal: true }], ['a book in two forms whose account is set back now and then', { ...both, backups: true }]]) {
  test(`three devices with bad connections lose nothing of ${name}`, async () => {
    const [from, to] = (process.env.SEEDS ?? '1-20').split('-').map(Number)
    for (let seed = from; seed <= to; seed += 1) await simulate(seed, 70, more)
  })
}

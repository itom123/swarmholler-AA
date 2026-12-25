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
  store: `
    const copy = (value) => JSON.parse(JSON.stringify(value))
    const inTurn = (job) => { if (w.isGone) return new Promise(() => {}); w.tick(); const turn = w.db.then(job); w.db = turn.catch(() => {}); return turn }
    export const listBooks = () => inTurn(() => [...w.books.values()].map(copy))
    export const putBook = (book) => { const kept = copy(book); return inTurn(() => { w.books.set(kept.id, kept) }) }
    export const getMarks = (id) => inTurn(() => new Map([...w.marks.get(id) ?? []].map(([page, strokes]) => [page, copy(strokes)])))
    export const putMarks = (id, page, strokes) => { const kept = copy(strokes); return inTurn(() => { const marks = w.marks.get(id) ?? new Map(); if (kept.length) marks.set(page, kept); else marks.delete(page); w.marks.set(id, marks) }) }
    export const turnBook = (book, marks) => { const [kept, rows] = [copy(book), copy([...marks])]; return inTurn(() => { w.books.set(kept.id, kept); w.marks.set(kept.id, new Map(rows)) }) }
    export const deleteBook = (id) => inTurn(() => { w.books.delete(id); w.marks.delete(id) })`,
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
  realm: 'export const host = { account: 7, tooMuch: () => { w.told += 1 } }',
  files: 'export const remove = async (id) => { w.dropped.push(id) }',
}
const FAKED = { '../js/store.js?engine': 'store', '../js/leaves.js': 'leaves', './realm.js': 'realm', './files.js': 'files' }
const own = (tab) => `const w = globalThis.worlds.get(${JSON.stringify(tab)}); const { localStorage, fetch, setTimeout, clearTimeout, Date, console, Blob, Response, CompressionStream, DecompressionStream } = w.globals;\n`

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
    const source = url.startsWith('fake:') ? FAKES[url.slice(5).split('?')[0]] : readFileSync(fileURLToPath(url.split('?')[0]), 'utf8')
    return { format: 'module', source: own(tab) + source, shortCircuit: true }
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
    this.log.push({ method, id, body })
    if (id && this.hidden.has(itemOf(id)) && method !== 'DELETE') return [404, { error: { code: 'no_item' } }]
    const row = this.rows.get(id)
    const rowsOf = (item) => [...this.rows.values()].filter((one) => !item || itemOf(one.id) === item)
    if (method === 'GET' && !id) return [200, { books: rowsOf(item).filter((one) => !this.hidden.has(itemOf(one.id))).map(this.record) }]
    if (method === 'GET') return row ? [200, { ...this.record(row), marks: row.marks }] : [404, { error: { code: 'not_found' } }]
    if (method === 'DELETE') {
      const forms = rowsOf(itemOf(id)).filter(({ removed }) => !removed)
      const decided = this.now - since
      if (forms.every(({ at }) => at <= decided)) for (const form of forms) Object.assign(form, { revision: form.revision + 1, removed: true, book: {}, marks: null, marksTag: null, at: decided })
      return [200, { ok: true }]
    }
    if ((row?.revision ?? 0) > body.base) return [409, { error: { code: 'changed' }, record: { ...this.record(row), marks: row.marks } }]
    const next = row ?? { id, marks: null, marksTag: null }
    Object.assign(next, { revision: Math.max(row?.revision ?? 0, body.base) + 1, removed: false, at: this.now, book: body.book })
    if ('marks' in body) Object.assign(next, { marks: body.marks?.data ?? null, marksTag: body.marks?.tag ?? null })
    this.rows.set(id, next)
    return [200, { ok: true, revision: next.revision }]
  }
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
      tab.tick()
      if (tab.isGone) return new Promise(() => {})
      if (browser.offline || trouble === 'unsent') throw new TypeError('Failed to fetch')
      if (trouble instanceof Promise) await trouble
      const [status, data] = account.answer(how.method, id, body, Object.fromEntries(new URLSearchParams(asked)))
      const text = JSON.stringify(data)
      if (trouble === 'unheard') throw new TypeError('Failed to fetch')
      return { ok: status < 300, status, json: async () => JSON.parse(text) }
    }
    Object.assign(tab, { browser, timers: [], opened: null, ink: new Map(), unsaved: new Set(), shown: [], tick() {} })
    worlds.set(name, Object.assign(tab, {
      db: Promise.resolve(), get books() { return browser.books }, get marks() { return browser.marks }, told: 0, dropped: [],
      globals: { ...browser.streams, localStorage: tab.storage(), fetch, setTimeout: (job) => tab.timers.push(job), clearTimeout: (n) => { tab.timers[n - 1] = null }, Date: { now: () => account.now }, console: { warn() {} } },
    }))
    tab.place = await import(`${HOME}place.js?tab=${name}`)
    tab.store = await import(`fake:store?tab=${name}`)
    if (pull) await tab.place.pull().catch(() => {})
    tab.place.know(await tab.store.listBooks())
    tab.place.inHand({
      isOpen: (id) => tab.opened === id,
      isBusy: () => tab.opened !== null,
      save: (id) => { if (tab.opened === id) tab.save() },
      show: async (id, news) => {
        tab.shown.push(news)
        await tab.opening
        if (!news.inked || tab.opened !== id) return
        tab.save()
        tab.ink = await tab.store.getMarks(id)
      },
      adopt: async (id, { text }) => { if (text) await tab.typeset(id, text.choice.size) },
    })
    return tab
  }

  storage() {
    const { storage } = this.browser
    const write = (name, ...values) => { if (!this.isGone) storage[name](...values) }
    return { get length() { return storage.length }, key: (k) => storage.key(k), getItem: (name) => storage.getItem(name), setItem: (...values) => write('setItem', ...values), removeItem: (name) => write('removeItem', name) }
  }

  async reload() {
    await this.db
    this.isGone = true
    return Tab.open(this.browser)
  }

  book(id = 'a') { return this.place.bookOf(id) }

  bring(id = 'a', more = {}) {
    const { account } = this.browser
    account.now += 1
    const before = this.book(id)
    const book = { id, pages: 100, spread: 0, openedAt: 0, bookmarks: [], look: { cloth: 'blue' }, ...more, ...(before && structuredClone(before)) }
    this.place.begin(book)
    void this.store.putBook(book)
    return book
  }

  async read(id = 'a') {
    await this.setting
    this.browser.account.now += 1
    this.opened = id
    this.ink = new Map()
    this.opening = this.store.getMarks(id).then((ink) => { this.ink = ink })
    this.change(id, { openedAt: this.browser.account.now })
    await this.opening
  }

  change(id, patch, marked) {
    this.browser.account.now += 1
    const book = Object.assign(this.book(id), patch)
    this.place.note(book, marked)
    void this.store.putBook(book)
  }

  turn(spread, id = 'a') { this.change(id, { spread, openedAt: this.browser.account.now + 1 }) }

  write(page, stroke, id = 'a') {
    if (this.opened !== id) this.ink = new Map()
    this.ink.set(page, [...this.ink.get(page) ?? [], stroke])
    this.unsaved.add(page)
    if (this.opened !== id) throw new Error('open the book first')
  }

  save() {
    for (const page of this.unsaved) {
      this.place.noteMarks(this.opened)
      void this.store.putMarks(this.opened, page, this.ink.get(page) ?? [])
    }
    this.unsaved.clear()
  }

  async close() {
    this.save()
    this.opened = null
    this.ink = new Map()
    await this.place.flush()
  }

  typeset(id, size) {
    const setting = Promise.resolve(this.setting).then(() => this.setAnew(id, size))
    this.setting = setting.catch(() => {})
    return setting
  }

  async setAnew(id, size) {
    await this.opening
    const book = this.book(id)
    const pages = 100 * size
    const marks = this.opened === id ? this.ink : await this.store.getMarks(id)
    if (!this.book(id)) return
    const moved = new Map()
    for (const stroke of [...marks.values()].flat()) {
      const page = 1 + Math.floor(stroke.x * pages)
      moved.set(page, [...moved.get(page) ?? [], stroke])
    }
    for (const strokes of moved.values()) strokes.sort((a, b) => a.x - b.x)
    Object.assign(book, { spread: Math.round((book.spread * pages) / book.pages), bookmarks: [], pages, text: { style: 'novel', choice: { size } } })
    this.place.note(book, true)
    await this.store.turnBook(book, moved)
    if (this.opened !== id) return
    this.ink = structuredClone(moved)
    this.unsaved.clear()
  }

  front() { return this.place.inFront([...this.browser.books.keys()].map((id) => this.book(id)).filter(Boolean))[0]?.id }

  async goOnIn(to, choose) {
    const from = otherOf(to)
    this.browser.account.now += 1
    const isOpen = this.opened === from
    if (isOpen) this.save()
    await Promise.all([this.place.bringMarks(to).catch(() => {}), this.setting])
    if (!this.book(to)) return null
    this.opened = null
    const spread = choose(to)
    this.place.goOnIn(this.book(to), this.book(from), { spread })
    this.change(to, {})
    if (isOpen) await this.read(to)
    return spread / this.book(to).pages
  }

  takeOff(id = 'a') {
    const forms = [id, otherOf(id)]
    forms.forEach(this.place.gone)
    for (const form of forms) void this.store.deleteBook(form)
  }

  settled() {
    const [noted, settled] = ['noted', 'settled'].map((name) => this.browser.storage.getItem(`library.${name}@7`))
    return noted === settled
  }
}

const browserFor = (account, streams = REPEATABLE) => ({ account, streams, books: new Map(), marks: new Map(), storage: new Storage(), offline: false })
async function until(isTrue) {
  for (let k = 0; k < 500 && !isTrue(); k += 1) await new Promise(setImmediate)
  assert.ok(isTrue(), 'it did not happen')
}
async function inTheMiddle(tab, work, act, [step, later]) {
  let acting = null
  tab.tick = () => {
    step -= 1
    if (step === 0) acting = (async () => { for (let k = 0; k <= later; k += 1) await null; act() })()
  }
  await work()
  await acting
  await tab.db
  return !!acting
}
async function atEveryMoment(job) {
  for (let step = 1; ; step += 1) for (let later = 0; later < 12; later += 1) if (!await job([step, later])) return
}
const stroke = (x, n = 0) => ({ x, n })
const settle = async (...all) => { for (let k = 0; k < 4; k += 1) for (const tab of all) { await tab.place.flush(); await tab.place.pull(); for (const id of ['a', 'b', 'a.pages']) await tab.place.bringMarks(id).catch(() => {}) } }
const pagesOf = async (tab, id = 'a') => [...(await tab.store.getMarks(id)).keys()].sort((a, b) => a - b)
const strokesOf = async (tab, id = 'a') => [...(await tab.store.getMarks(id)).values()].flat().map(({ x }) => x).sort()

async function two(more = {}) {
  const account = new Account()
  const laptop = await Tab.open(browserFor(account))
  laptop.bring('a', more)
  await laptop.place.flush()
  const phone = await Tab.open(browserFor(account))
  return { account, laptop, phone }
}

test('place, bookmarks and notes reach the other device', async () => {
  const account = new Account()
  const [laptop, phone] = await Promise.all([1, 2].map(() => Tab.open(browserFor(account, REAL))))
  laptop.bring()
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
  const { account, laptop } = await two()
  laptop.bring('b')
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
  assert.deepEqual(laptop.shown.at(-1), { moved: true, inked: false })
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

test('a slow account still gives its place to a new browser, also after the first pages', async () => {
  const { account, laptop } = await two()
  laptop.turn(40)
  laptop.change('a', { bookmarks: [7] })
  await laptop.place.flush()
  const slow = await Tab.open(browserFor(account), { pull: false })
  slow.bring()
  await slow.read()
  slow.turn(2)
  await slow.place.flush()
  assert.deepEqual([slow.book().spread, slow.book().bookmarks], [40, [7]])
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
  laptop.place.gone('a')
  await new Promise(setImmediate)
  assert.equal(account.rows.get('a').removed, true)
  await phone.read()
  await phone.place.refresh('a')
  await phone.close()
  assert.deepEqual([account.rows.get('a').removed, account.rows.get('a').marksTag !== null], [false, true])
  assert.equal(await phone.place.leave(), true)
  const third = await Tab.open(browserFor(account))
  phone.place.gone('a')
  await new Promise(setImmediate)
  await third.place.pull()
  assert.deepEqual([third.book(), third.dropped, third.browser.books.size], [undefined, ['a'], 0])
})

test('a book that is taken off without a connection does not come back', async () => {
  const { account, laptop } = await two()
  laptop.browser.offline = true
  laptop.place.gone('a')
  laptop.browser.books.delete('a')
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

const leftIn = ({ browser }) => [browser.books.size, [...browser.marks.values()].flatMap((marks) => [...marks.keys()])]

test('a book that is taken off in the middle of any work leaves nothing behind', async () => {
  const jobs = {
    'its first way to the account': async () => {
      const laptop = await Tab.open(browserFor(new Account()))
      laptop.bring('a', text)
      return [laptop, () => laptop.place.flush()]
    },
    'notes on their way here': async () => {
      const { laptop, phone } = await two(text)
      await laptop.read()
      for (const n of [1, 2, 3]) laptop.write(n * 10, stroke(n / 10))
      await laptop.close()
      return [phone, () => settle(phone)]
    },
    'another type on its way here': async () => {
      const { laptop, phone } = await two(text)
      await phone.read()
      phone.turn(20)
      await phone.typeset('a', 2)
      await phone.close()
      return [laptop, () => laptop.place.pull()]
    },
    'another type for notes that were not sent': async () => {
      const { laptop, phone } = await two(text)
      await phone.typeset('a', 2)
      await phone.read()
      phone.change('a', { bookmarks: [7] })
      await phone.close()
      await laptop.read()
      laptop.write(30, stroke(0.3))
      laptop.save()
      laptop.opened = null
      return [laptop, () => laptop.place.flush()]
    },
  }
  for (const [name, prepare] of Object.entries(jobs)) {
    await atEveryMoment(async (moment) => {
      const [tab, work] = await prepare()
      const { account } = tab.browser
      const about = `${name}, moment ${moment}`
      const wasOff = await inTheMiddle(tab, work, () => { account.now += 1; tab.takeOff() }, moment)
      if (!wasOff) return false
      assert.deepEqual(leftIn(tab), [0, []], about)
      await settle(tab)
      const other = await Tab.open(browserFor(account))
      assert.deepEqual([tab, other].map(leftIn), [[0, []], [0, []]], about)
      assert.equal(await tab.place.leave(), true, about)
      return true
    })
  }
})

test('all devices agree on a book that is taken off here while the first news of it arrive from elsewhere', async () => {
  const ends = new Set()
  await atEveryMoment(async (moment) => {
    const { account, laptop } = await two(text)
    await laptop.read()
    laptop.write(20, stroke(0.2))
    await laptop.close()
    const phone = await Tab.open(browserFor(account), { pull: false })
    phone.bring('a', text)
    const wasOff = await inTheMiddle(phone, phone.place.pull, () => { account.now += 1; phone.takeOff() }, moment)
    await settle(phone, laptop)
    const found = await Promise.all([phone, laptop].map((tab) => strokesOf(tab)))
    assert.deepEqual([found[0], phone.browser.books.size], [found[1], laptop.browser.books.size], `moment ${moment}`)
    ends.add(found[0].length)
    return wasOff
  })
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
  const { account, laptop } = await two()
  await laptop.read()
  laptop.turn(30)
  await laptop.close()
  laptop.browser.offline = true
  laptop.place.gone('a')
  laptop.bring()
  await laptop.read()
  laptop.turn(4)
  laptop.browser.offline = false
  await laptop.close()
  assert.deepEqual([account.rows.get('a').removed, account.rows.get('a').book.spread], [false, 4])
  assert.equal(await laptop.place.leave(), true)
})

test('once everything is sent and the book is closed, the browser knows it', async () => {
  const { laptop } = await two()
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

test('an account that was set back gets everything again', async () => {
  const { account, laptop } = await two()
  const backup = structuredClone(account.rows.get('a'))
  await laptop.read()
  laptop.turn(30)
  laptop.write(5, stroke(0.1))
  await laptop.close()
  for (const state of [new Map([['a', backup]]), new Map()]) {
    account.rows = structuredClone(state)
    await laptop.place.pull()
    await laptop.place.flush()
    assert.deepEqual([account.rows.get('a').book.spread, account.rows.get('a').marksTag !== null], [30, true])
    assert.equal(await laptop.place.leave(), true)
  }
})

test('two tabs of one browser do not hide unsent notes from each other', async () => {
  const { account, laptop: one } = await two()
  one.bring('b')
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
  const { account, laptop } = await two()
  await laptop.store.putMarks('a', 4, [stroke(0.5)])
  await laptop.place.flush()
  assert.equal(account.rows.get('a').marksTag, null)
  assert.equal(await laptop.place.leave(), true)
  assert.notEqual(account.rows.get('a').marksTag, null)
})

test('notes that are too large stay here, and the place goes on being sent', async () => {
  const { account, laptop } = await two()
  await laptop.read()
  laptop.write(5, { x: 0.1, much: randomBytes(7_000_000).toString('base64') })
  laptop.turn(8)
  await laptop.close()
  await laptop.place.flush()
  assert.deepEqual([account.rows.get('a').book.spread, account.rows.get('a').marksTag, laptop.told], [8, null, 1])
  assert.equal(account.log.some(({ body }) => body?.marks), false)
  assert.equal(await laptop.place.leave(), false)
  const requests = account.log.length
  await laptop.place.flush()
  assert.equal(account.log.length, requests)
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
  const { account, laptop } = await two()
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
  await phone.typeset('a', 4)
  await phone.read()
  phone.write(101, stroke(0.25))
  await phone.close()
  laptop.write(91, stroke(0.9))
  await laptop.place.refresh('a')
  await laptop.close()
  assert.equal(account.rows.get('a').book.pages, 400)
  await settle(laptop, phone)
  for (const tab of [laptop, phone]) assert.deepEqual([tab.book().pages, await strokesOf(tab)], [400, [0.05, 0.25, 0.9]])
})

test('a closed book is typeset again at its next opening', async () => {
  const { laptop, phone } = await two(text)
  await phone.read()
  phone.turn(20)
  phone.write(41, stroke(0.4))
  await phone.typeset('a', 2)
  await phone.close()
  await laptop.place.pull()
  assert.deepEqual([laptop.dropped, laptop.book().pages, laptop.book().spread], [['a'], 200, 40])
  await laptop.place.bringMarks('a')
  assert.deepEqual(await pagesOf(laptop), [81])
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
  laptop.bring('a.pages')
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

test('a book goes on in the form that was read last, and a look at the other form changes nothing', async () => {
  const { laptop, phone } = await bothForms()
  await laptop.read('a.pages')
  laptop.turn(12, 'a.pages')
  await laptop.close()
  await settle(phone)
  await phone.read('a')
  assert.equal(phone.front(), 'a')
  await phone.close()
  await settle(laptop, phone)
  assert.deepEqual([laptop.front(), phone.front()], ['a.pages', 'a.pages'])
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
  assert.deepEqual([third.browser.books.size, new Set(third.dropped)], [0, new Set(['a', 'a.pages'])])
})

test('news of one book are asked for alone', async () => {
  const { account, laptop, phone } = await bothForms()
  laptop.bring('b')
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

async function simulate(seed, steps, { forms = ['a'], removal = false, ...more }) {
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
  const story = []
  const isText = (id) => !!more.text && !id.endsWith(PAGES)
  const makeOf = (id) => (isText(id) || !more.text ? structuredClone(more) : { pages: 100 })
  const pageOf = (tab, id, x) => 1 + Math.floor(x * (isText(id) ? tab.book(id).pages : 100))
  const anySpread = (tab, id) => FIRST_PAGES + 1 + random(tab.book(id).pages / 2 - FIRST_PAGES)

  for (let step = 0; step < steps; step += 1) {
    const which = random(3)
    const browser = browsers[which]
    const tab = tabsOf[which]
    account.now += 1 + random(50)
    const act = random(16 + 2 * (forms.length - 1) + removal)
    const id = tab.opened ?? tab.front() ?? 'a'
    story.push(`${which}:${act}`)
    if (act === 0) browser.offline = !browser.offline
    else if (act === 1) {
      if (random(2)) tab.place.lastWords()
      if (random(2)) await new Promise(setImmediate)
      tabsOf[which] = await tab.reload()
    } else if (!tab.book(id)) { if (removal && random(3)) await tab.place.flush(); else tab.bring(id, makeOf(id)) }
    else if (act === 2) { if (tab.opened) await tab.close(); else await tab.read(id) }
    else if (act === 3) { tab.trouble = () => ['unsent', 'unheard', null][random(3)]; await tab.place.flush(); tab.trouble = null }
    else if (act <= 7) {
      const job = act <= 5 ? tab.place.flush() : act === 6 ? tab.place.refresh(id).catch(() => {}) : tab.place.pull(random(2) ? null : 'a').catch(() => {})
      if (random(2)) await job
      else {
        for (let k = random(30); k > 0; k -= 1) await null
        continue
      }
    }
    else if (act <= 10) {
      const spread = anySpread(tab, id)
      if (spread !== tab.book(id).spread) last = { id, share: spread / tab.book(id).pages }
      tab.turn(spread, id)
    } else if (act === 11 && !isText(id)) {
      const flags = new Set(tab.book(id).bookmarks)
      const flag = random(50)
      if (flags.delete(flag)) unflagged.add(`${id} ${flag}`)
      else { flags.add(flag); flagged.add(`${id} ${flag}`) }
      tab.change(id, { bookmarks: [...flags].sort((a, b) => a - b) })
    } else if (act <= 13) {
      if (!tab.opened) await tab.read(id)
      const x = (step * 7919 + random(997)) % PLACES / PLACES + step / 1e6
      tab.write(pageOf(tab, id, x), stroke(x), id)
      written.set(x, { id, at: account.now })
      if (random(3)) tab.save()
      else { tab.save(); await tab.db }
    } else if (act === 14 && tab.opened) {
      const all = [...tab.ink].flatMap(([page, strokes]) => strokes.map((one) => [page, one]))
      if (all.length) {
        const [page, one] = all[random(all.length)]
        tab.ink.set(page, tab.ink.get(page).filter((other) => other !== one))
        tab.unsaved.add(page)
        tab.save()
        erased.add(one.x)
      }
    } else if (act === 15 && isText(id)) await tab.typeset(id, 1 + random(4))
    else if (act === 16 || act === 17) {
      const to = otherOf(id)
      if (!tab.book(to)) tab.bring(to, makeOf(to))
      const share = await tab.goOnIn(to, () => anySpread(tab, to))
      if (share !== null) last = { id: to, share }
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
  const about = `seed ${seed}: ${story.join(' ')}`
  const found = await Promise.all(ends.filter((tab) => tab.front()).map(async (tab) => ({
    front: tab.front(),
    books: Object.fromEntries(forms.map((id) => [id, tab.book(id) && { ...tab.book(id), openedAt: 0 }])),
    strokes: Object.fromEntries(await Promise.all(forms.map(async (id) => [id, await strokesOf(tab, id)]))),
  })))
  const [first, ...rest] = found
  for (const other of rest) assert.deepEqual(other, first, about)
  if (removal) assert.ok([0, 3].includes(found.length), `the book is not taken off everywhere, ${about}`)
  if (!first) return
  for (const [x, { id, at }] of written) if (!erased.has(x) && at > removedAt) assert.ok(first.strokes[id].includes(x), `a note was lost, ${about}`)
  if (!removal) for (const flag of flagged) if (!unflagged.has(flag)) { const [id, n] = flag.split(' '); assert.ok(first.books[id].bookmarks.includes(Number(n)), `a bookmark was lost, ${about}`) }
  if (last) assert.equal(first.front, last.id, `the other form is in front, ${about}`)
  if (last) { const { spread, pages } = first.books[last.id]; assert.ok(Math.abs(spread / pages - last.share) < (isText(last.id) ? 0.02 : 1e-9), `the last place was lost, ${about}`) }
  for (const tab of ends) assert.equal(await tab.place.leave(), true, `not everything was sent, ${about}`)
}

const both = { ...text, forms: ['a', 'a.pages'] }
for (const [name, more] of [['a PDF', { pages: 100 }], ['a text whose type changes', text], ['a book in two forms', both], ['a book in two forms that is taken off now and then', { ...both, removal: true }]]) {
  test(`three devices with bad connections lose nothing of ${name}`, async () => {
    const [from, to] = (process.env.SEEDS ?? '1-40').split('-').map(Number)
    for (let seed = from; seed <= to; seed += 1) await simulate(seed, 70, more)
  })
}

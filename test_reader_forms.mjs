import { test } from 'node:test'
import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'

const FAKES = {
  numbers: 'export const inEdition = async (_edition, _blob, job) => job()',
  leaves: `
    export const [leavesOf, pagesFor, relay] = []
    export const fromFor = () => 1
    export const fromOf = () => 1
    export const firstInside = () => 1
    export const spreadOf = (_, page) => Math.floor(page / 2)
    export const onRight = (_, page) => page % 2 === 1
    export const startOf = (book) => (book.rtl ? Math.ceil(book.pages / 2) : 0)
    export const pagesAt = (_, pages, spread) => ({ left: spread ? 2 * spread : null, right: 2 * spread < pages ? 2 * spread + 1 : null })`,
  pdfdoc: 'export const canvasToBlob = async () => null; export const renderPageToCanvas = async () => ({}); export const openPdf = async () => ({ numPages: 3, getPage: async () => ({ getViewport: () => ({ width: 600, height: 900 }) }), destroy() {} }); export const openBookPdf = async (id, { turned }) => { const doc = { pages: turned ? made.files[id].toReversed() : made.files[id], read: 0, open: true, destroy() { doc.open = false } }; made.opened.push(doc); return doc }',
  text: `export const readPage = async (doc, page) => { doc.read += 1; return { str: (await doc.pages[page - 1]) ?? '' } }`,
  turned: 'export const turnAround = null',
  cover: 'export const judgeCover = async () => ({})',
  textures: 'export const chooseLook = () => ({}); export const luminance = () => 0',
  graphics: 'export const [drawable, rehearse] = []',
  pdf: 'export const ticketOf = () => null',
  library: 'export const importFiles = async ([file]) => { made.steps.push(file.name); return { failed: [] } }',
  source: 'export class Source { refused = new Promise(() => {}) }; export const download = (...asked) => made.download(...asked)',
  account: 'export const [pageTags, tagOf] = []; export const call = (...asked) => made.answer(...asked)',
  realm: `export const [isShown, whenShown] = []; export const hold = () => () => {}; export const wait = async () => made.events.shift()?.(); export const host = { item: (id) => made.item(id) }`,
  icons: 'export const ICON = {}',
  books: 'export const fetchForm = (...asked) => made.fetch(...asked); export const soon = (job) => job; export const tell = (words) => made.told.push(words)',
  place: `
    export const bookOf = (id) => made.books[id]
    export const moment = () => 0
    export const makeRoomFor = (id, file) => made.makeRoomFor(id, file)
    export const bringMarks = async () => made.news?.()
    export const wayBack = () => null
    export const goOnIn = (next, before, spot) => Object.assign(next, spot)
    export async function alone(id, job) {
      made.steps.push(id)
      const done = await job()
      if (made.steps[0] === id) made.steps.push('free')
      return done
    }`,
  store: `
    export const isHere = (id) => !!made.books[id] && !made.books[id].isFar
    export const isCurrent = (id, item) => isHere(id) && (!item?.file || made.books[id].file === item.file)
    export const addressOf = (id) => id
    export const addBook = async () => {}
    export const receive = async ({ id, file, fromRead }, job) => { made.arrived?.(id, fromRead); const done = await job(); made.books[id] = file ? { file } : {}; return done }
    export const getFile = async (id) => { made.look?.(); return { arrayBuffer: async () => id } }
    export const putBook = async () => { made.steps.push('kept') }
    export const marksRead = async () => { await null; made.steps.push('notes') }`,
}
const FAKED = { '../js/leaves.js': 'leaves', '../js/pdfdoc.js': 'pdfdoc', '../js/text.js': 'text', '../js/icons.js': 'icons', '../js/turned.js': 'turned', '../js/cover.js': 'cover', '../js/library.js': 'library', '../js/textures.js': 'textures', './graphics.js': 'graphics', './pdf.js': 'pdf', './source.js': 'source', './numbers.js': 'numbers', './account.js': 'account', './realm.js': 'realm', './books.js': 'books', './place.js': 'place', './store.js': 'store' }
const made = (globalThis.made = { opened: [], files: {}, books: {}, steps: [], events: [], told: [], answer: null, fetch: null, download: null })
globalThis.matchMedia = () => ({ matches: true })

registerHooks({
  resolve: (specifier, context, next) => (FAKED[specifier] ? { url: `fake:${FAKED[specifier]}`, shortCircuit: true } : next(specifier, context)),
  load: (url, context, next) => (url.startsWith('fake:') ? { format: 'module', source: FAKES[url.slice(5)], shortCircuit: true } : next(url, context)),
})

const { itemOf, isPages, otherOf, pagesOf } = await import('./babel/reader/forms.js')
const { pageWith, probesOf, samePlace } = await import('./babel/reader/passage.js')
const { asPages, follow, isLooked, isOver } = await import('./babel/reader/print.js')
const { connect } = await import('./babel/reader/change.js')
const { fetchForm } = await import('./babel/reader/books.js?own')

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

test('pieces of a print that do not come do not keep the reader waiting', async () => {
  const never = new Promise(() => {})
  made.files = { 'a': setIn(story(12_000), 300), 'a.pages': Array(80).fill(never) }
  made.opened = []
  let arrive
  const late = new Promise((done) => { arrive = done })
  for (const filesOf of [fileOf, (id) => (id === 'a' ? fileOf(id) : late)]) assert.deepEqual(await samePlace(bookOf('a', { spread: 10 }), bookOf('a.pages'), filesOf, 20), { spread: 20 })
  arrive(await fileOf('a.pages'))
  await new Promise(setImmediate)
  assert.deepEqual(made.opened.map(({ open }) => open), Array(4).fill(false))
})

async function until(isTrue) {
  for (let k = 0; k < 2000 && !isTrue(); k += 1) await new Promise(setImmediate)
  assert.ok(isTrue(), 'it did not happen')
}

class Reader {
  isOpen = true
  phase = 'reading'
  s = 0
  syncFinger() {}
  updateBar() {}
  finishClose() {}
  hold() { this.meta.spread = (this.finger ?? this).s }
  async reopen() {
    const { meta } = this
    this.finishClose(true)
    Object.assign(this, { meta, s: meta.spread })
    made.steps.push('open')
  }
}

function begin(state = {}) {
  const words = story(12_000)
  made.files = { 'a': setIn(words, 300, { head: 'A' }), 'a.pages': setIn(words, 300, { head: 'B' }) }
  Object.assign(made, { books: { 'a': bookOf('a') }, steps: [], events: [], told: [], look: null, news: null, item: (id) => ({ id, name: id + '.epub', pages: true }), fetch: async ({ id }) => { made.books[id] = bookOf(id) }, answer: async () => ({ state: 'ready', size: 5 }) })
  const seen = { row: null, activeElement: null }
  const buttonFor = (form) => ({ form, dataset: { form }, setAttribute(name, value) { this[name] = value }, removeAttribute(name) { delete this[name] }, style: { setProperty(_, share) { seen.share = share } }, focus() { seen.activeElement = this } })
  globalThis.document = {
    get activeElement() { return seen.activeElement },
    querySelector: (query) => (query.includes('data-forms') ? seen.row : { prepend: ({ firstChild }) => { seen.row = firstChild } }),
    createElement: () => ({
      set innerHTML(html) {
        const buttons = [...html.matchAll(/data-form="([^"]+)"/g)].map(([, form]) => buttonFor(form))
        const lens = { dataset: {} }
        this.firstChild = { on: {}, children: [lens, ...buttons], dataset: { forms: html.match(/data-forms="([^"]+)"/)[1] }, contains: (one) => buttons.includes(one), querySelector: () => buttons.find((one) => one['aria-checked'] === 'true'), querySelectorAll: (query) => (query === '[data-form]' ? buttons : []), addEventListener(name, job) { this.on[name] = job } }
      },
    }),
  }
  const reader = Object.assign(new Reader(), { meta: made.books.a }, state)
  const ui = { panelMode: 'type', openType() {}, openPanel() {}, openDetails() {}, syncName() {} }
  connect({ reader, ui, metas: [made.books.a] })
  ui.openType()
  return {
    reader, seen,
    press: (form) => seen.row.on.click({ target: seen.row.children.find((one) => one.form === form) }),
    chosen: () => seen.row.children.filter((one) => one['aria-checked'] === 'true').map((one) => [one.form, one['aria-busy'] ?? ''].join(' ').trim()),
  }
}

test('a form that is on its way keeps only itself waiting', async () => {
  const arrive = {}
  const asked = []
  Object.assign(made, { books: {}, steps: [], download: (id) => new Promise((done) => { asked.push(id); arrive[id] = () => done(new Blob(['x'])) }) })
  const [slow, again, other] = ['a', 'a', 'b'].map((id) => fetchForm({ id, ext: 'epub', name: id, size: 9 }, () => {}))
  await until(() => arrive.b)
  arrive.b()
  await other
  assert.deepEqual([asked, made.steps], [['a', 'b'], ['b.epub']])
  arrive.a()
  await Promise.all([slow, again])
  assert.deepEqual([asked, made.steps], [['a', 'b'], ['b.epub', 'a.epub']])
})

test('a book that arrives in full and one that arrives in pieces both know if Read brought them', async () => {
  const arrived = []
  Object.assign(made, { books: {}, steps: [], download: async () => new Blob(['x']), arrived: (...news) => arrived.push(news) })
  const ways = [['a', 'epub', 3, true], ['b', 'pdf', 7e6, true], ['c', 'pdf', 7e6, false]]
  for (const [id, ext, size, fromRead] of ways) await fetchForm({ id, ext, name: id, size, title: '', author: '' }, () => {}, undefined, fromRead)
  made.arrived = null
  assert.deepEqual(arrived, [['a', true], ['b', true], ['c', false]])
})

test('the other form opens at the page that lies open once the book lies still, and is free when its notes are there', async () => {
  const ways = {
    'while it lies still': [{}, []],
    'while it opens': [{ phase: 'opening' }, [{ phase: 'reading' }]],
    'while pages fly to the place of a jump': [{ fan: {}, s: 2 }, [{ fan: null, s: 15, finger: { s: 4 }, jumpLanded: 15 }]],
    'while a stroke is drawn': [{ drawing: {} }, [{ drawing: null }]],
  }
  for (const [name, [state, next]] of Object.entries(ways)) {
    const { reader, press } = begin({ s: 15, ...state })
    made.events = next.map((then) => () => { Object.assign(reader, then); made.steps.push('still') })
    press('a.pages')
    await until(() => made.steps.at(-1) === 'free')
    assert.deepEqual([reader.meta.id, reader.s, made.books.a.spread, made.steps], ['a.pages', 15, 15, ['a', 'a.pages', ...next.map(() => 'still'), 'kept', 'open', 'notes', 'free']], name)
  }
})

test('the control says what is on its way, and its line does not go back', async () => {
  const { reader, seen, press, chosen } = begin()
  const states = [{ state: 'coming', share: 0.4 }, { state: 'coming', share: 0.8 }, { state: 'ready', size: 5 }]
  const lines = []
  made.answer = async () => states.shift()
  made.events = Array(2).fill(() => { lines.push(seen.share) })
  const { fetch } = made
  made.fetch = async (form, say) => { for (const share of [0, 0.5, 1]) { say(share); lines.push(seen.share) } await fetch(form) }
  assert.deepEqual(chosen(), ['a'])
  press('a.pages')
  assert.deepEqual(chosen(), ['a.pages true'])
  await until(() => made.steps.at(-1) === 'free')
  await until(() => seen.row.dataset.forms === 'a.pages')
  assert.deepEqual([chosen(), reader.meta.id, made.told], [['a.pages'], 'a.pages', []])
  assert.deepEqual(lines, lines.toSorted((a, b) => a - b))
  assert.ok(lines.length === 5 && lines.at(-1) === 1)
})

test('a choice that is taken back while the form changes leaves a control that works', async () => {
  const { reader, seen, press, chosen } = begin()
  const reopen = reader.reopen
  reader.reopen = async () => { press('a'); reader.reopen = reopen; await reopen.call(reader) }
  seen.row.children[1].focus()
  press('a.pages')
  await until(() => seen.row.dataset.forms === 'a.pages')
  assert.deepEqual([reader.meta.id, chosen(), seen.activeElement], ['a.pages', ['a.pages'], seen.row.children[2]])
  press('a')
  await until(() => seen.row.dataset.forms === 'a')
  assert.deepEqual([reader.meta.id, chosen(), made.told], ['a', ['a'], []])
})

test('a choice that is taken back before the form is here changes nothing', async () => {
  const { reader, press, chosen } = begin()
  const { fetch } = made
  made.fetch = async (form) => { press('a'); await fetch(form); made.steps.push('here') }
  press('a.pages')
  await until(() => made.steps.length)
  await new Promise(setImmediate)
  assert.deepEqual([reader.meta.id, chosen(), made.steps, made.told], ['a', ['a'], ['here'], []])
})

test('a print that cannot be made is told, and can be asked for again', async () => {
  const { reader, press, chosen } = begin()
  const { answer } = made
  made.answer = async () => ({ state: 'text' })
  press('a.pages')
  await until(() => made.told.length)
  assert.deepEqual([made.told, chosen(), reader.meta.id], [['The original pages could not be made.'], ['a'], 'a'])
  made.answer = answer
  press('a.pages')
  await until(() => reader.meta.id === 'a.pages')
})

test('a book that is taken off while its other form is made, fetched or opened stays off, without a word', async () => {
  const takeOff = () => { made.books = {} }
  const ways = {
    'made': () => { made.answer = async () => { takeOff(); return { state: 'ready', size: 5 } }; made.fetch = async () => { made.steps.push('fetched') } },
    'fetched': () => { const { fetch } = made; made.fetch = async (form) => { await fetch(form); takeOff() } },
    'refused': () => { made.fetch = async () => { takeOff(); throw new Error('This book was taken off.') } },
    'brought up to date': () => { made.news = takeOff },
    'opened': () => { made.look = takeOff },
  }
  for (const [name, prepare] of Object.entries(ways)) {
    const { reader, press, chosen } = begin({ s: 5 })
    prepare()
    press('a.pages')
    await until(() => !chosen()[0].includes('true'))
    const steps = { 'opened': ['a', 'a.pages', 'open', 'notes', 'free'], 'brought up to date': ['a', 'a.pages', 'free'] }
    assert.deepEqual([reader.meta.id, made.steps, made.told, made.books], ['a', steps[name] ?? [], [], {}], name)
  }
})

test('a form whose file went because its type changed elsewhere is fetched again before it opens', async () => {
  const { reader, press } = begin({ s: 15 })
  const { fetch } = made
  made.fetch = async (form) => { made.steps.push('fetched'); await fetch(form) }
  made.news = () => { made.news = null; made.books['a.pages'].isFar = true }
  press('a.pages')
  await until(() => made.steps.at(-1) === 'notes')
  assert.deepEqual([reader.meta.id, reader.s, made.steps, made.told], ['a.pages', 15, ['fetched', 'a', 'a.pages', 'fetched', 'a', 'a.pages', 'kept', 'open', 'notes'], []])
})

test('a text that is taken off while its pages are left is not fetched again', async () => {
  const { seen, press, chosen } = begin()
  press('a.pages')
  await until(() => seen.row.dataset.forms === 'a.pages')
  let fetched = 0
  const { fetch } = made
  made.fetch = async (form) => { fetched += 1; await fetch(form) }
  made.news = () => { made.books = {} }
  made.books.a.isFar = true
  press('a')
  await until(() => !chosen()[0].includes('true'))
  assert.deepEqual([fetched, made.books, made.told], [1, {}, []])
})

test('a form that is here opens without a connection', async () => {
  const { reader, press } = begin()
  made.books['a.pages'] = bookOf('a.pages')
  made.answer = async () => { throw new Error('No connection.') }
  press('a.pages')
  await until(() => made.steps.at(-1) === 'free')
  assert.deepEqual([reader.meta.id, made.told], ['a.pages', []])
})

function changed(more) {
  const asked = []
  Object.assign(made, { steps: [], makeRoomFor: async () => true, download: async (address) => { asked.push(address); return new Blob(['new']) }, books: { a: { file: 'old' } }, ...more })
  return { asked, fetch: (file, signal) => fetchForm({ id: 'a', ext: 'epub', name: 'a.epub', size: 3, title: '', author: '', file }, () => {}, signal) }
}

test('a book whose file is the same is not fetched again, and one with a new file is, once', async () => {
  const { asked, fetch } = changed()
  await fetch('old')
  await fetch(undefined)
  assert.deepEqual(asked, [])
  await Promise.all([fetch('new'), fetch('new')])
  assert.deepEqual([asked, made.books], [['a'], { a: { file: 'new' } }])
})

test('the file that is here stays if the new one does not arrive, unless the reader left', async () => {
  const { fetch } = changed({ download: async () => { throw new Error('No connection.') } })
  await fetch('new')
  assert.deepEqual(made.books, { a: { file: 'old' } })
  await assert.rejects(fetch('new', { throwIfAborted() {}, aborted: true }), /No connection/)
  made.books = {}
  await assert.rejects(fetch('new'), /No connection/)
})

test('an edition with its own notes goes to the account before the new one takes its place', async () => {
  const { asked, fetch } = changed({ makeRoomFor: async (id, file) => { asked.push(`room for ${file}`); delete made.books[id]; return true } })
  await fetch('new')
  assert.deepEqual([asked, made.books], [['room for new', 'a'], { a: { file: 'new' } }])
  const waiting = changed({ makeRoomFor: async () => false })
  await waiting.fetch('new')
  assert.deepEqual([waiting.asked, made.books], [[], { a: { file: 'old' } }])
})

test('a form that is not here cannot be fetched without its item', async () => {
  const { reader, press, chosen } = begin()
  made.books['a.pages'] = { ...bookOf('a.pages'), isFar: true }
  made.item = () => null
  press('a.pages')
  await until(() => made.told.length)
  assert.deepEqual([reader.meta.id, chosen(), made.steps], ['a', ['a'], []])
})

test('keys on the control stay with it, but Escape goes on', () => {
  const { seen } = begin()
  const [, text, pages] = seen.row.children
  const stopped = []
  const press = (key, target) => seen.row.on.keydown({ key, target, currentTarget: seen.row, stopPropagation: () => stopped.push(key) })
  press('ArrowRight', text)
  assert.equal(seen.activeElement, pages)
  press('ArrowLeft', pages)
  assert.equal(seen.activeElement, text)
  for (const key of [' ', 'Escape']) press(key, text)
  assert.deepEqual([stopped, seen.activeElement], [['ArrowRight', 'ArrowLeft', ' '], text])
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

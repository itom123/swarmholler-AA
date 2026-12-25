import { test, beforeEach, afterEach, mock } from 'node:test'
import assert from 'node:assert/strict'

const from = (name) => import(new URL(`./babel/frontend/src/library/${name}.ts`, import.meta.url))
const { applyAnswer, mergeItems, singleFlight } = await from('sync')
const { authorsOf, citationOf } = await from('citation')
const { currentSection, lensAt, pickSection, railStart, releasePick, seeSection } = await from('section-spy')
const { addressOf, hasTerms, termsOf } = await from('search-address')
const { createPageCache } = await from('page-cache')
const { languageName, plainTitle, shortAuthors, typeName } = await from('names')
const { createJobPoll } = await from('jobs')
const { frameToLine } = await import(new URL('./babel/frontend/src/ui/glass-line.ts', import.meta.url))
const { indexed, searchUploads } = await from('user-library')

const item = (id, createdAt, title = id) => ({ id, createdAt, title })
const ids = (items) => items.map(({ id }) => id)

test('only changed items are replaced, and the newest stays first', () => {
  const known = [item('c', 3), item('b', 2), item('a', 1)]
  const merged = mergeItems(known, [item('b', 2, 'renamed'), item('d', 4)], ['a'])
  assert.deepEqual(ids(merged), ['d', 'c', 'b'])
  assert.equal(merged[1], known[0])
  assert.equal(merged[2].title, 'renamed')
  assert.equal(mergeItems(known, [], []), known)
})

test('an answer changes only the sections that it carries', () => {
  const known = { items: [item('a', 1)], users: [{ id: 1 }], settings: { days: 7 } }
  const next = applyAnswer(known, { cursor: 'x', changes: { settings: { days: 2 } }, items: [], gone: [] })
  assert.equal(next.items, known.items)
  assert.equal(next.users, known.users)
  assert.equal(next.settings.days, 2)
  const full = { items: [], users: [], settings: { days: 1 } }
  assert.equal(applyAnswer(known, { cursor: 'y', state: full }), full)
})

test('a new page also takes the answer of an older server', () => {
  const known = { items: [item('a', 1)], settings: { days: 7 } }
  const full = { items: [], settings: { days: 1 } }
  assert.equal(applyAnswer(known, { state: full, csrf_token: 'made-up' }), full)
  assert.equal(applyAnswer(known, {}), known)
})

test('languages have one written form, whatever the source calls them', () => {
  for (const [from, to] of [['en', 'English'], ['english', 'English'], ['rus', 'Russian'], ['pt-BR', 'Brazilian Portuguese'], ['en; fr', 'English, French'], ['Old Norse', 'Old Norse'], ['qq', 'QQ'], ['other', ''], ['', '']]) assert.equal(languageName(from), to)
})

test('a type shows only if it tells the reader something', () => {
  for (const [from, to] of [['journal_article', 'Journal article'], ['book_fiction', 'Fiction'], ['book_unknown', ''], ['book', ''], ['other', ''], ['', '']]) assert.equal(typeName(from), to)
})

test('titles lose page tags and keep their signs', () => {
  assert.equal(plainTitle('Growth of <i>E. coli</i> in H<sub>2</sub>O<p>)'), 'Growth of E. coli in H2O)')
  assert.equal(plainTitle('When a <b and c> d<br/>holds'), 'When a <b and c> d holds')
  assert.equal(plainTitle('<span class="x">Notes</span>'), 'Notes')
})

test('a long author list keeps the first names and the one that was asked for', () => {
  const line = 'Ada One; Ben Two; Cy Three; Dee Four; Eve Five; Flo Six'
  assert.equal(shortAuthors(line, ['five']), 'Ada One; Ben Two; Cy Three; Eve Five; et al.')
  assert.equal(shortAuthors(line, []), 'Ada One; Ben Two; Cy Three; et al.')
  assert.equal(shortAuthors('One, Ada; Two, Ben', ['ben']), 'One, Ada; Two, Ben')
})

const sparseBook = (overrides = {}) => ({
  id: 'sparse', ownerId: 1, kind: 'book', visibility: 'public', deletedAt: null, createdAt: 1, updatedAt: 1,
  meta: {
    title: 'Of Clouds and Clocks', subtitle: '', authors: ['Karl Popper'], language: '', year: null,
    publisher: '', isbn: '', journalName: '', issn: '', volume: '', issue: '', pages: '', doi: '',
    abstract: '', keywords: [], subjects: [], description: '',
  },
  suggestion: null,
  file: { name: 'Of Clouds and Clocks.pdf', ext: 'pdf', mime: 'application/pdf', size: 10, sha256: 'deadbeef', pages: null },
  extra: { collection: 'The Reading Room', relative_path: 'Academic Library/The Reading Room/Popper/Of Clouds and Clocks.pdf', original_filename: 'Of Clouds and Clocks.pdf', asset_role: 'collection_file' },
  ...overrides,
})

test('a sparse upload index uses its metadata and not storage provenance', () => {
  const book = sparseBook()
  assert.equal(indexed(book).subject.text, '')
  assert.equal(searchUploads([book], 1, { q: 'clocks' }).length, 1)
  assert.equal(searchUploads([book], 1, { q: 'popper' }).length, 1)
  assert.equal(searchUploads([book], 1, { q: 'reading' }).length, 0)
  assert.equal(searchUploads([book], 1, { q: 'pdf' }).length, 0)
})

test('a refresh asked for during another one runs after it, once', async () => {
  let runs = 0
  const gates = []
  const refresh = singleFlight(() => { runs += 1; return new Promise((done) => gates.push(done)) })
  const first = refresh()
  const second = refresh()
  assert.equal(second, refresh())
  assert.equal(runs, 1)
  gates[0]()
  await first
  await new Promise(setImmediate)
  assert.equal(runs, 2)
  gates[1]()
  await second
})

test('citations follow the Chicago bibliography form', () => {
  const book = { kind: 'book', title: 'An Atlas of the Harbour', subtitle: 'Tides & Trade', authors: ['Ines Varga', 'Lindahl, Oskar'], publisher: 'Fixture Press', year: 1999 }
  assert.equal(citationOf(book).text, 'Varga, Ines, and Oskar Lindahl. An Atlas of the Harbour: Tides & Trade. Fixture Press, 1999.')
  assert.equal(citationOf(book).html, 'Varga, Ines, and Oskar Lindahl. <i>An Atlas of the Harbour: Tides &amp; Trade.</i> Fixture Press, 1999.')
  const article = { kind: 'journal', title: 'Who Reads Almanacs?', authors: ['Aiko Tanabe'], journalName: 'Made-up Studies', volume: '12', issue: '3', pages: '101-119', year: 2004, doi: 'https://doi.org/10.0000/fixture' }
  assert.equal(citationOf(article).text, 'Tanabe, Aiko. “Who Reads Almanacs?” Made-up Studies 12, no. 3 (2004): 101–119. https://doi.org/10.0000/fixture.')
  assert.match(citationOf(article).html, /<i>Made-up Studies<\/i> 12, no\. 3/)
  assert.equal(citationOf({ kind: 'book', title: 'Untraced', authors: [] }).text, 'Untraced. n.d.')
})

test('author names are inverted once, with particles, suffixes and long lists', () => {
  assert.equal(authorsOf(['Anneliese van der Berg']), 'van der Berg, Anneliese')
  assert.equal(authorsOf(['Sam Rowe Jr.']), 'Rowe, Sam, Jr.')
  assert.equal(authorsOf(['Homer']), 'Homer')
  assert.equal(authorsOf(['村上 春樹']), '村上 春樹')
  assert.equal(authorsOf(['A One', 'B Two', 'C Three']), 'One, A, B Two, and C Three')
  assert.equal(authorsOf(['A One', 'B Two', 'C Three', 'D Four', 'E Five', 'F Six', 'G Seven']), 'One, A, B Two, C Three, et al.')
  assert.equal(authorsOf(['', ' ']), '')
})

test('a chosen section keeps the lens until the reader scrolls', () => {
  let rail = railStart('sec-library')
  assert.equal(lensAt(rail), 'sec-library')
  rail = pickSection(rail, 'sec-zlib')
  rail = seeSection(rail, 'sec-index')
  assert.equal(lensAt(rail), 'sec-zlib')
  assert.equal(lensAt(releasePick(rail)), 'sec-index')
  assert.equal(currentSection([{ id: 'sec-zlib', top: -40 }, { id: 'sec-index', top: 300 }], 120), 'sec-zlib')
  assert.equal(currentSection([], 120), null)
})

test('a search address keeps every term and leaves out the defaults', () => {
  const terms = { source: 'D2', q: 'war & peace', title: '', author: 'Tolstoy' }
  const address = addressOf(terms)
  assert.deepEqual(termsOf(new URL(address, 'http://x').searchParams), terms)
  assert.equal(addressOf({ source: 'D0', q: 'lantern', title: '', author: '' }), '/?q=lantern')
  assert.equal(addressOf({ source: 'D2', q: '', title: '', author: '' }), '/')
  assert.equal(hasTerms(termsOf(new URLSearchParams('q=%20'))), false)
})

test('the page cache drops the page that was used longest ago', () => {
  const pages = createPageCache(2)
  pages.set('a', 1)
  pages.set('b', 2)
  assert.equal(pages.get('a'), 1)
  pages.set('c', 3)
  assert.deepEqual([pages.get('a'), pages.get('b'), pages.get('c')], [1, undefined, 3])
})

const job = (status, loaded = 0) => ({ id: 'a', status, loaded })
const settle = async () => { for (let i = 0; i < 5; i++) await Promise.resolve() }

beforeEach(() => {
  const listeners = new Set()
  globalThis.document = { hidden: false, addEventListener: (_, listener) => listeners.add(listener), removeEventListener: (_, listener) => listeners.delete(listener), emit: () => listeners.forEach((listener) => listener()) }
  mock.timers.enable({ apis: ['setTimeout'] })
})
afterEach(() => {
  mock.timers.reset()
  delete globalThis.document
})

function pollWith(answers) {
  const asked = []
  const shown = []
  const online = []
  const poll = createJobPoll(async (full) => { asked.push(full); const next = answers.length > 1 ? answers.shift() : answers[0]; if (next instanceof Error) throw next; return next }, (jobs) => shown.push(jobs), (state) => online.push(state))
  return { poll, asked, shown, online }
}

test('jobs are asked for quickly while one runs and slowly afterwards', async () => {
  const { poll, asked, shown } = pollWith([[job('downloading')], [job('downloading', 5)], [job('ready', 9)]])
  poll.start()
  await settle()
  mock.timers.tick(700)
  await settle()
  mock.timers.tick(700)
  await settle()
  assert.deepEqual(asked, [true, false, false])
  assert.equal(shown.length, 3)
  mock.timers.tick(4999)
  await settle()
  assert.equal(asked.length, 3)
  mock.timers.tick(1)
  await settle()
  assert.equal(asked.length, 4)
  assert.equal(shown.length, 3, 'an unchanged list is not shown again')
  poll.stop()
})

test('a failed poll waits longer each time and then reads the whole list', async () => {
  const { poll, asked, online } = pollWith([new Error('off'), new Error('off'), [job('ready')]])
  poll.start()
  await settle()
  mock.timers.tick(700)
  await settle()
  mock.timers.tick(1399)
  await settle()
  assert.equal(asked.length, 2)
  mock.timers.tick(1)
  await settle()
  assert.deepEqual(asked, [true, true, true])
  assert.deepEqual(online, [false, false, true])
  poll.stop()
})

test('a hidden page rests unless a job runs, and catches up when shown', async () => {
  const { poll, asked } = pollWith([[]])
  document.hidden = true
  poll.start()
  await settle()
  mock.timers.tick(60_000)
  await settle()
  assert.equal(asked.length, 1)
  document.hidden = false
  document.emit()
  await settle()
  assert.deepEqual(asked, [true, true])
  poll.stop()
})

const FRAMES = { light: { hairlineCap: 0.3 }, dark: { hairlineCap: 0 } }

test('glass without a frame is not changed', () => {
  const lens = { width: 40, blob: { r: 4, material: { frost: 0.6 } } }
  assert.equal(frameToLine(lens), lens)
  assert.equal(frameToLine(null), null)
})

test('a framed dialog or toast gets a thin line, dark on light glass and light on dark glass', () => {
  const light = frameToLine({ width: 40, borderAlpha: 0, frame: { ...FRAMES.light, body: 1 } })
  assert.equal('frame' in light, false)
  assert.deepEqual([light.width, light.border, light.borderAlpha, light.borderWidth], [40, [0, 0, 0], 0.08, 0.3])
  const dark = frameToLine({ frame: { ...FRAMES.dark, body: 0.5 } })
  assert.deepEqual([dark.border, dark.borderAlpha], [[1, 1, 1], 0.395])
})

test('the line of an opening menu is on the menu, not on its button', () => {
  const blob = { r: 24, material: { frost: 0.6, blur: 10 } }
  const lens = frameToLine({ blob, frame: { ...FRAMES.dark, body: 0 } })
  assert.equal(lens.border, undefined)
  assert.deepEqual(lens.blob, { r: 24, material: { frost: 0.6, blur: 10, borderAlpha: 0.79, borderWidth: 0.3, borderShade: 1 } })
  assert.deepEqual(blob.material, { frost: 0.6, blur: 10 })
  const plain = { r: 24 }
  assert.equal(frameToLine({ blob: plain, frame: { ...FRAMES.light, body: 0 } }).blob, plain)
})

import { test, beforeEach, afterEach, mock } from 'node:test'
import assert from 'node:assert/strict'

const from = (name) => import(new URL(`./babel/frontend/src/library/${name}.ts`, import.meta.url))
const { applyAnswer, mergeItems, putIn, singleFlight } = await from('sync')
const { authorsOf, citationOf, noteOf } = await from('citation')
const { currentSection, lensAt, pickSection, railStart, releasePick, seeSection } = await from('section-spy')
const { addressOf, hasTerms, termsOf } = await from('search-address')
const { createPageCache } = await from('page-cache')
const { languageName, plainTitle, shortAuthors, typeName } = await from('names')
const { createJobPoll } = await from('jobs')
const { frameToLine } = await import(new URL('./babel/frontend/src/ui/glass-line.ts', import.meta.url))
const { bookAt, canAdd, indexed, isArrival, isEntry, isKept, isMine, itemNamed, labelOf, mayLeave, onTheWay, readingName, searchUploads } = await from('user-library')
const { filterArrivals, NO_FILTER } = await from('item-filter')
const { journey } = await from('journey')
const shelf = await from('shelf-list')
const { isEcho } = await from('echo')
const { picturesOf } = await from('covers')
const { jacketOf } = await from('cloth')
const { columnsOf, initialsOf, languageOf, linesOf, titleParts, uprightTitle } = await from('lettering')
const { inkOf, paint, printJacket } = await from('jacket')
const notes = await from('notes')
const inside = await from('book-pages')
const { paginate } = await from('page-size')
const { bestDoor, shortTitle } = await from('door-choice')
const choice = await from('edition-choice')
const desk = await from('agent-desk')

test('a note opens the matching PDF page only, never a tablet EPUB position', () => {
  const original = { format: 'pdf', page: 15, sourcePage: 12 }
  assert.equal(notes.pageToRead(original), 12)
  assert.deepEqual(notes.sheetOf(original), { look: 'pdf', number: 12, tablet: 15 })
  for (const format of ['notebook', 'epub']) {
    assert.equal(notes.pageToRead({ ...original, format }), null)
    assert.equal(notes.sheetOf({ ...original, format }).number, 15)
  }
  assert.equal(notes.pageToRead({ ...original, sourcePage: null }), null)
  assert.equal(notes.queryOf(' 한 '), '한')
})

test('a page has one card and no machine reading is shared with it', () => {
  const typed = { id: 'a', kind: 'typed', format: 'pdf', revision: 'r', shared: false }
  const ink = { ...typed, id: 'b', kind: 'ink', origin: 'machine' }
  const other = { ...typed, id: 'c', revision: 's', format: 'epub' }
  const hits = [typed, ink, other]
  assert.deepEqual(notes.lanesOf(hits).map(lane => [lane.format, lane.pages.length]), [['pdf', 1], ['epub', 1]])
  const shared = notes.withShare({ hits }, 'r', true)
  assert.deepEqual(shared.hits.map(hit => hit.shared), [true, false, false])
  assert.equal(typed.shared, false)
})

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

const ME = 1
const OTHER = 2
const book = (id, overrides = {}) => {
  const made = sparseBook({ id, ownerId: OTHER, ...overrides })
  return { ...made, file: { ...made.file, sha256: overrides.sha256 ?? 'one-file' } }
}
const coming = (id, overrides = {}) => ({ id, found: `md5:${id}`, state: 'coming', kind: 'book', title: 'Of Clouds and Clocks', authors: ['Karl Popper'], coverHue: 120, share: 0.4, error: null, jobId: 'job', itemId: null, createdAt: 9, ...overrides })

test('one file shows once in the search, and the own copy stands for it', () => {
  const shared = book('shared', { shownAs: 'own' })
  const own = book('own', { ownerId: ME, visibility: 'private', readsAs: 'shared' })
  assert.deepEqual(searchUploads([own, shared], ME, { q: 'clocks' }).map(({ item }) => item.id), ['own'])
  assert.deepEqual([isEntry(own), isEntry(shared)], [true, false])
  assert.deepEqual([readingName(own), readingName(shared)], ['shared', 'shared'])
})

test('an address leads to the book that stands for its file', () => {
  const shared = book('shared', { shownAs: 'own' })
  const own = book('own', { ownerId: ME, visibility: 'private', readsAs: 'shared' })
  const at = (id, items, arrivals = []) => bookAt(id, { items, arrivals, viewerId: ME })
  assert.equal(at('shared', [own, shared]), own)
  assert.equal(at('own', [own, shared]), own)
  assert.equal(at('shared', [own]), own)
  const trashed = { ...own, deletedAt: 5 }
  const again = book('shared')
  assert.equal(at('own', [trashed, again]), again)
  assert.equal(at('shared', [trashed, again]), again)
  assert.equal(at('own', [trashed]), null)
  assert.equal(at('own', [trashed, book('hidden', { visibility: 'private' })]), null)
  assert.equal(at('own', [trashed, book('else', { sha256: 'another-file' })]), null)
  assert.equal(at('nowhere', [own, shared]), null)
})

test('the reader finds a book by the name under which it was read', () => {
  const own = book('own', { ownerId: ME, visibility: 'private', readsAs: 'shared' })
  const twin = book('twin', { readsAs: 'first' })
  const first = book('first')
  const named = (name, items) => itemNamed(name, { items, viewerId: ME })
  assert.equal(named('shared', [own]), own)
  assert.equal(named('first', [twin, first]), first)
  assert.equal(named('first', [twin]), twin)
  assert.equal(named('own', [own]), null)
  assert.equal(named('first', [{ ...first, deletedAt: 5 }]), null)
})

test('an administrator, who sees the private copies of others, reads the own one or the public one', () => {
  const own = book('own', { ownerId: ME, visibility: 'private', readsAs: 'first' })
  const theirs = book('theirs', { visibility: 'private', readsAs: 'first' })
  const first = book('first', { visibility: 'private' })
  const shared = book('shared', { readsAs: 'first' })
  const named = (items) => itemNamed('first', { items, viewerId: ME })
  assert.equal(named([theirs, first, shared, own]), own)
  assert.equal(named([theirs, first, shared]), shared)
  assert.equal(named([theirs, first]), first)
  assert.equal(named([theirs]), theirs)
})

test('a book on its way has its address from the first moment', () => {
  const at = (id, items, arrivals) => bookAt(id, { items, arrivals, viewerId: ME })
  const way = coming('new')
  assert.equal(at('new', [], [way]), way)
  assert.ok(isArrival(way))
  const failed = coming('new', { state: 'failed', error: 'no_space' })
  assert.equal(at('new', [], [failed]), failed)
  assert.equal(at('new', [], [coming('new', { state: 'offered' })]), null)
  const item = book('new', { ownerId: ME, visibility: 'private' })
  assert.equal(at('new', [item], [coming('new', { state: 'ready', itemId: 'new' })]), item)
  assert.ok(!isArrival(item))
  const older = book('older', { ownerId: ME, visibility: 'private' })
  assert.equal(at('new', [older], [coming('new', { state: 'ready', itemId: 'older' })]), older)
  assert.equal(at('new', [{ ...older, deletedAt: 5 }], [coming('new', { state: 'ready', itemId: 'older' })]), null)
  assert.equal(at('new', [], []), null)
})

test('a book can be added while it is public and not in the own vault', () => {
  const shared = book('shared')
  assert.ok(canAdd(shared, [shared], ME))
  assert.ok(!canAdd(shared, [shared], OTHER))
  assert.ok(!canAdd(shared, [shared], null))
  assert.ok(!canAdd({ ...shared, visibility: 'private' }, [shared], ME))
  assert.ok(!canAdd({ ...shared, deletedAt: 5 }, [shared], ME))
  const own = book('own', { ownerId: ME, visibility: 'private' })
  assert.ok(!canAdd(shared, [own, shared], ME))
  assert.ok(canAdd(shared, [{ ...own, deletedAt: 5 }, shared], ME))
  assert.ok(canAdd(shared, [book('else', { ownerId: ME, sha256: 'another-file' }), shared], ME))
})

test('a public book that a member keeps is their own book', () => {
  const shared = book('shared')
  const kept = book('shared', { keptAt: 5 })
  assert.deepEqual([shared, kept, book('own', { ownerId: ME })].map((item) => [isKept(item), isMine(item, ME)]), [[false, false], [true, true], [false, true]])
  assert.ok(!canAdd(kept, [kept], ME))
  assert.ok(!canAdd(book('twin'), [kept, book('twin')], ME))
  const twin = book('twin', { readsAs: 'first' })
  assert.equal(itemNamed('first', { items: [twin, { ...kept, readsAs: 'first' }], viewerId: ME }).id, 'shared')
})

test('the vault shows the books on their way and the failed ones, and no offers', () => {
  const list = [coming('a'), coming('b', { state: 'offered' }), coming('c', { state: 'failed', error: 'not_found' }), coming('d', { state: 'ready', itemId: 'd' })]
  assert.deepEqual(ids(onTheWay(list)), ['a', 'c'])
  const again = coming('c')
  assert.deepEqual(putIn(list, again).map(({ id, state }) => [id, state]), [['a', 'coming'], ['b', 'offered'], ['c', 'coming'], ['d', 'ready']])
  assert.deepEqual(ids(putIn(list, coming('e'))), ['e', 'a', 'b', 'c', 'd'])
})

test('the finder of the vault also finds the books on their way', () => {
  const list = [coming('a'), coming('b', { title: 'Notes on the Harbour', authors: ['Ines Varga'], kind: 'journal' })]
  const found = (filter) => ids(filterArrivals(list, { ...NO_FILTER, ...filter }))
  assert.deepEqual(found({}), ['a', 'b'])
  assert.deepEqual(found({ q: 'popper cloud' }), ['a'])
  assert.deepEqual(found({ kind: 'journal' }), ['b'])
  assert.deepEqual(found({ format: 'pdf' }), [])
})

test('a cover has its title and its authors before the file is there', () => {
  assert.deepEqual([labelOf(coming('a')).title, labelOf(coming('a')).authors], ['Of Clouds and Clocks', ['Karl Popper']])
  const { title, authors } = labelOf(book('a'))
  assert.deepEqual([title, authors], [indexed(book('a')).name, indexed(book('a')).meta.authors])
})

test('one bar leads to the library and into the reader, and never goes back', () => {
  const way = journey(true)
  const steps = [way.toLibrary(null), way.toLibrary(0.5), way.toLibrary(0.2), way.toLibrary(null), way.toLibrary(1), way.intoReader(0), way.intoReader(0.5), way.intoReader(0.1), way.intoReader(1), way.intoReader(1.2)]
  assert.equal(steps[0], 0)
  for (let i = 1; i < steps.length; i += 1) assert.ok(steps[i] >= steps[i - 1], `${steps[i - 1]} to ${steps[i]}`)
  assert.ok(steps[4] < 1)
  assert.equal(steps[5], steps[4])
  assert.equal(steps.at(-1), 1)
  const near = journey(false)
  assert.deepEqual([near.intoReader(0), near.intoReader(0.5), near.intoReader(0.25)], [0, 0.5, 0.5])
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

test('a quotation gets a Chicago note with its page', () => {
  const book = { kind: 'book', title: 'An Atlas of the Harbour', subtitle: 'Tides & Trade', authors: ['Ines Varga', 'Lindahl, Oskar'], publisher: 'Fixture Press', year: 1999 }
  assert.deepEqual(noteOf(book, '104–105'), {
    text: 'Ines Varga and Oskar Lindahl, An Atlas of the Harbour: Tides & Trade (Fixture Press, 1999), 104–105.',
    html: 'Ines Varga and Oskar Lindahl, <i>An Atlas of the Harbour: Tides &amp; Trade</i> (Fixture Press, 1999), 104–105.',
  })
  assert.equal(noteOf({ kind: 'book', title: 'Rain', authors: ['A B', 'C D', 'E F'] }, 'xi').text, 'A B et al., Rain (n.d.), xi.')
  assert.equal(noteOf({ kind: 'journal', title: 'Who Reads Almanacs?', authors: ['Aiko Tanabe'], journalName: 'Made-up Studies', volume: '12', issue: '3', year: 2004 }, '101').text, 'Aiko Tanabe, “Who Reads Almanacs?” Made-up Studies 12, no. 3 (2004): 101.')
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

test('a second click at the same place does not press what took the place of the first control', () => {
  const cancel = {}
  const download = {}
  const click = (control, at, x = 100, y = 100) => ({ control, at, x, y })
  const first = click(cancel, 1000)
  assert.equal(isEcho(first, click(download, 1200, 103, 98)), true)
  assert.equal(isEcho(first, click(cancel, 1200)), false)
  assert.equal(isEcho(first, click(download, 1600)), false)
  assert.equal(isEcho(first, click(download, 1200, 160)), false)
  assert.equal(isEcho(null, click(download, 1200)), false)
})

const card = (id, more = {}) => ({ id, page: '12', last: '340', share: 0.1, status: 'reading', openedAt: 1, addedAt: 1, aspect: 0.66, cloth: null, shelf: null, marks: [], ...more })
const titled = (id, title, author) => book(id, { sha256: id, meta: { ...sparseBook().meta, title, authors: [author] } })
const stockOf = (...books) => ({ books, shelves: [{ id: 's-1', name: 'Thesis' }] })
const LIBRARY = { viewerId: ME, items: [titled('tide', 'The Measure of the Tide', 'Nadia Okafor'), titled('quarry', 'The Quiet Quarry', 'Tobias Achterberg'), titled('orchard', 'Reading the Orchard', 'Priya Raman')] }
const STOCK = stockOf(card('tide', { openedAt: 3, status: 'finished', marks: [{ page: 4, label: '4', name: '', at: 0.1 }] }), card('quarry', { openedAt: 9, addedAt: 2, shelf: 's-1' }), card('orchard', { openedAt: 5, addedAt: 7, status: 'unread' }), card('gone'))

test('old shelf colours do not override a fresh jacket and a chosen cloth still wins', () => {
  const saved = stockOf(card('tide', { cloth: '#123456', marks: [{ page: 4 }] }), card('orchard', { chosenCloth: '#547698' }))
  const [orchard, tide] = shelf.shelvedIn(saved, LIBRARY, new Set()).sort((a, b) => a.id.localeCompare(b.id))
  assert.equal(tide.chosenCloth, undefined)
  assert.equal(orchard.chosenCloth, '#547698')
  assert.deepEqual(tide.marks, [{ page: 4 }])
  assert.equal(tide.page, '12')
  assert.equal(jacketOf(tide.item).title, LIBRARY.items[0].meta.title)
})

test('the shelf has the books that the library still has, the last one first', () => {
  assert.deepEqual(ids(shelf.shelvedIn(STOCK, LIBRARY, new Set())), ['quarry', 'orchard', 'tide'])
  assert.deepEqual(ids(shelf.shelvedIn(STOCK, LIBRARY, new Set(['quarry']))), ['orchard', 'tide'])
  assert.deepEqual(shelf.shelvedIn(null, LIBRARY, new Set()), [])
})

test('groups, shelves, words and order narrow the shelf together', () => {
  const books = shelf.shelvedIn(STOCK, LIBRARY, new Set())
  const found = (patch) => ids(shelf.filterBooks(books, { ...shelf.NO_FILTER, ...patch }).results)
  assert.deepEqual(shelf.filterBooks(books, shelf.NO_FILTER).counts, { all: 3, reading: 1, finished: 1, bookmarked: 1 })
  assert.deepEqual([found({ group: 'finished' }), found({ group: 'bookmarked' }), found({ group: 'reading' })], [['tide'], ['tide'], ['quarry']])
  assert.deepEqual([found({ shelf: 's-1' }), found({ shelf: shelf.NO_SHELF })], [['quarry'], ['orchard', 'tide']])
  assert.deepEqual([found({ q: 'quiet' }), found({ q: 'raman' }), found({ q: 'raman', group: 'finished' })], [['quarry'], ['orchard'], []])
  assert.deepEqual([found({ order: 'title' }), found({ order: 'author' }), found({ order: 'added' })], [['orchard', 'tide', 'quarry'], ['quarry', 'tide', 'orchard'], ['orchard', 'quarry', 'tide']])
  assert.deepEqual(shelf.filterBooks(books, { ...shelf.NO_FILTER, q: 'tide', group: 'reading' }).counts, { all: 1, reading: 0, finished: 1, bookmarked: 1 })
})

test('the name of a shelf is tidy and not too long', () => {
  assert.equal(shelf.tidyName('  My   thesis '), 'My thesis')
  assert.equal(shelf.tidyName('x'.repeat(99)).length, shelf.MOST_NAME)
})

const { apiAddress, blocksOf, conditionOf, crumbsOf, foundIn, githubAddress, isMoving, LINES_IN_BLOCK, matching, queryOf, repositoryAddress, searchAddress, splitPath, spotOf, totalsOf } = await from('repositories')

const repository = (facts = {}) => ({ id: 7, name: 'atlas', description: 'Tide tables', onGithub: 'yes', wanted: true, state: 'ready', copiedAt: 5, changedAt: 5, late: false, removing: false, size: 10, github: 'https://github.com/maker/atlas', ...facts })

test('the address of a repository keeps the place, and reads back the same', () => {
  for (const spot of [{}, { view: 'history', at: 'a'.repeat(40) }, { path: 'src/深/a b&c?.txt', line: 12 }, { branch: 'feature/x', path: 'src' }, { view: 'backup' }]) {
    const address = repositoryAddress(7, spot)
    const url = new URL(address, 'http://library')
    assert.equal(url.pathname, '/admin/repositories/7')
    const back = spotOf(url.searchParams)
    assert.deepEqual(Object.fromEntries(Object.entries(back).filter(([, value]) => value !== undefined)), { view: 'files', ...spot })
  }
  assert.equal(repositoryAddress(7, { path: 'src/a.py' }), '/admin/repositories/7?path=src/a.py')
  assert.equal(repositoryAddress(7, { at: 'abc', branch: 'main' }), '/admin/repositories/7?at=abc')
  assert.deepEqual(spotOf(new URLSearchParams('view=other&line=-3&path=')), { view: 'files', branch: undefined, at: undefined, path: undefined, line: undefined })
})

test('each part of a path has its own link', () => {
  assert.deepEqual(crumbsOf('src/a/b.py'), [{ name: 'src', path: 'src' }, { name: 'a', path: 'src/a' }, { name: 'b.py', path: 'src/a/b.py' }])
  assert.deepEqual(crumbsOf(undefined), [])
  assert.equal(githubAddress(repository(), 'abc', 'src/a b#.py'), 'https://github.com/maker/atlas/blob/abc/src/a%20b%23.py')
  assert.equal(githubAddress(repository(), 'abc', 'src', true), 'https://github.com/maker/atlas/tree/abc/src')
  assert.equal(apiAddress(7, 'raw', { at: 'abc', path: 'a&b.txt', skip: undefined }), '/api/v2/repositories/7/raw?at=abc&path=a%26b.txt')
})

test('one condition says what a repository needs', () => {
  const cases = [
    [{}, 'ready'], [{ wanted: false }, 'off'], [{ copiedAt: null, state: 'waiting' }, 'waiting'], [{ state: 'copying' }, 'copying'], [{ state: 'failed' }, 'retrying'],
    [{ state: 'failed', late: true }, 'late'], [{ onGithub: 'gone', state: 'failed' }, 'gone'], [{ onGithub: 'moved' }, 'moved'], [{ removing: true, onGithub: 'gone' }, 'removing'],
  ]
  for (const [facts, condition] of cases) assert.equal(conditionOf(repository(facts)), condition)
  assert.equal(isMoving(repository()), false)
  assert.equal(isMoving(repository({ state: 'copying' })), true)
})

test('the totals count what should be safe', () => {
  const totals = totalsOf([repository(), repository({ copiedAt: null, size: 0, changedAt: null }), repository({ wanted: false }), repository({ onGithub: 'gone', changedAt: 9 }), repository({ late: true })])
  assert.deepEqual(totals, { wanted: 3, safe: 2, size: 40, changedAt: 9, late: 1 })
})

test('the filter needs every word, in the name or the description', () => {
  const list = [repository(), repository({ name: 'lamp', description: '' })]
  assert.equal(matching(list, ' '), list)
  assert.deepEqual(matching(list, 'TIDE atl').map(({ name }) => name), ['atlas'])
  assert.deepEqual(matching(list, 'tide lamp'), [])
})

test('a long text becomes a few blocks with its own line numbers', () => {
  const { blocks, lines } = blocksOf(Array.from({ length: LINES_IN_BLOCK + 3 }, (_, n) => `line ${n + 1}`).join('\r\n') + '\n')
  assert.equal(lines, LINES_IN_BLOCK + 3)
  assert.deepEqual(blocks.map(({ from, count }) => [from, count]), [[1, LINES_IN_BLOCK], [LINES_IN_BLOCK + 1, 3]])
  assert.equal(blocks[1].numbers, `${LINES_IN_BLOCK + 1}\n${LINES_IN_BLOCK + 2}\n${LINES_IN_BLOCK + 3}`)
  assert.equal(blocks[1].code.split('\n')[0], `line ${LINES_IN_BLOCK + 1}`)
  assert.deepEqual(blocksOf('one'), { blocks: [{ from: 1, count: 1, numbers: '1', code: 'one' }], lines: 1 })
})

test('the search of the repositories uses the words of the field and the title', () => {
  assert.equal(queryOf({ q: ' tide*  table ', title: 'atlas', author: 'nobody' }), 'tide table atlas')
  assert.equal(queryOf({ q: '*', title: '', author: 'nobody' }), '')
  assert.equal(searchAddress('a&b 港口'), '/api/v2/repositories/search?q=a%26b+%E6%B8%AF%E5%8F%A3')
})

test('repositories come before files, and each match has its own key', () => {
  const file = { repository: 7, path: 'src/a.py', branch: null, size: 1, tip: 'abc', lines: [] }
  const { list, more } = foundIn({ named: [7], files: [file, { ...file, path: 'a.py' }], more: true, repositories: { 7: { name: 'atlas', private: true } } })
  assert.deepEqual(list.map(({ key, repository, file }) => [key, repository, file?.path]), [['7 ', 'atlas', undefined], ['7 src/a.py', 'atlas', 'src/a.py'], ['7 a.py', 'atlas', 'a.py']])
  assert.equal(more, true)
  assert.deepEqual([splitPath('src/deep/a.py'), splitPath('a.py')], [{ folder: 'src/deep', name: 'a.py' }, { folder: '', name: 'a.py' }])
})

const { nextCopies, nextIndex, readChoice, readCopiesMode, readDeep, saveChoice, saveCopiesMode, saveDeep, shownSections, turn } = await from('section-filter')
const { moneyLeft, moneySpent } = await from('money')
const SECTIONS = ['sec-library', 'sec-notes', 'sec-github', 'sec-zlib', 'sec-copies', 'sec-index']

test('GitHub is off until the reader switches it on, and the choice is remembered', () => {
  const store = new Map()
  const shelf = { getItem: (key) => store.get(key) ?? null, setItem: (key, value) => store.set(key, value) }
  assert.deepEqual(shownSections(readChoice(shelf), SECTIONS), ['sec-library', 'sec-notes', 'sec-zlib', 'sec-copies', 'sec-index'])
  saveChoice(shelf, turn(readChoice(shelf), SECTIONS, 'sec-github'))
  assert.deepEqual(shownSections(readChoice(shelf), SECTIONS), SECTIONS)
  saveChoice(shelf, turn(readChoice(shelf), SECTIONS, 'sec-zlib'))
  assert.deepEqual(shownSections(readChoice(shelf), SECTIONS), ['sec-library', 'sec-notes', 'sec-github', 'sec-copies', 'sec-index'])
})

test('one section always stays on, also for a person who does not see GitHub', () => {
  const only = { 'sec-library': false, 'sec-notes': false, 'sec-github': true, 'sec-zlib': false, 'sec-copies': false, 'sec-index': false }
  assert.equal(turn(only, SECTIONS, 'sec-github'), only)
  const others = SECTIONS.filter((id) => id !== 'sec-github')
  assert.deepEqual(shownSections(only, others), others)
})

test('Index is on, glows, is off, and is on again', () => {
  const walk = (canDeepen, isLast) => [1, 2, 3].reduce((seen) => [...seen, nextIndex(seen.at(-1), canDeepen, isLast)], ['on'])
  assert.deepEqual(walk(true, false), ['on', 'deep', 'off', 'on'])
  assert.deepEqual(walk(false, false), ['on', 'off', 'on', 'off'])
  assert.deepEqual(walk(true, true), ['on', 'deep', 'on', 'deep'], 'the only source is never off')
  assert.deepEqual(walk(false, true), ['on', 'on', 'on', 'on'])
})

test('the glow is remembered, and is off at first', () => {
  const store = new Map()
  const shelf = { getItem: (key) => store.get(key) ?? null, setItem: (key, value) => store.set(key, value) }
  assert.equal(readDeep(shelf), false)
  saveDeep(shelf, true)
  assert.equal(readDeep(shelf), true)
  saveDeep(shelf, false)
  assert.equal(readDeep(shelf), false)
  assert.equal(readDeep(undefined), false)
  assert.equal(readDeep({ getItem: () => { throw new Error('closed') } }), false)
})

test('Copies is on, glows for library results, is off, and is on again', () => {
  const walk = (canDeepen, isLast) => [1, 2, 3].reduce((seen) => [...seen, nextCopies(seen.at(-1), canDeepen, isLast)], ['on'])
  assert.deepEqual(walk(true, false), ['on', 'deep', 'off', 'on'])
  assert.deepEqual(walk(false, false), ['on', 'off', 'on', 'off'])
  assert.deepEqual(walk(true, true), ['on', 'deep', 'on', 'deep'], 'the only source is never off')
})

test('the Copies stage is remembered and defaults to on', () => {
  const store = new Map()
  const shelf = { getItem: (key) => store.get(key) ?? null, setItem: (key, value) => store.set(key, value) }
  assert.equal(readCopiesMode(shelf), 'on')
  saveCopiesMode(shelf, 'deep')
  assert.equal(readCopiesMode(shelf), 'deep')
  saveCopiesMode(shelf, 'off')
  assert.equal(readCopiesMode(shelf), 'off')
  assert.equal(readCopiesMode({ getItem: () => 'nonsense' }), 'on')
  assert.equal(readCopiesMode(undefined), 'on')
  assert.equal(readCopiesMode({ getItem: () => { throw new Error('closed') } }), 'on')
})

test('money never shows more than is left, and never hides a small cost', () => {
  assert.deepEqual([1, 0.9918, 0.29, 0.004, 0].map(moneyLeft), ['$1.00', '$0.99', '$0.29', '<$0.01', '$0.00'])
  assert.deepEqual([0, 0.0082, 0.0164, 0.126].map(moneySpent), ['$0.00', '<$0.01', '$0.02', '$0.13'])
})

test('a damaged or missing choice is no problem', () => {
  for (const text of ['', 'nonsense', '[]', '3', 'null', '{"sec-zlib":"no","other":false}']) assert.deepEqual(readChoice({ getItem: () => text, setItem: () => {} }), {})
  assert.deepEqual(readChoice(undefined), {})
  assert.deepEqual(readChoice({ getItem: () => { throw new Error('closed') }, setItem: () => {} }), {})
  assert.doesNotThrow(() => saveChoice({ getItem: () => null, setItem: () => { throw new Error('full') } }, {}))
})

test('subject families cross languages and the keyword shade ignores case, duplicates, order and excerpt markers', () => {
  const binding = (subjects, keywords, coverHue = 45) => jacketOf(sparseBook({ coverHue, meta: { ...sparseBook().meta, subjects, keywords } }))
  const novel = binding(['fiction'], ['water', 'wood'])
  assert.deepEqual(binding(['文学'], [' WOOD ', 'excerpt', 'water', 'wood']), novel)
  assert.equal(binding(['소설'], ['water', 'wood'], 320).cloth, novel.cloth)
  assert.notEqual(binding(['fiction'], ['city']).cloth, novel.cloth)
  assert.notEqual(binding(['歴史'], ['water', 'wood']).cloth, novel.cloth)
  assert.equal(binding(['science fiction'], ['water', 'wood']).cloth, novel.cloth)
  assert.equal(binding(['computer science'], []).cloth, binding(['컴퓨터'], []).cloth)
  assert.equal(binding(['政治科学'], []).cloth, binding(['political science'], []).cloth)
  assert.equal(binding([], ['Histoire']).cloth, binding(['history'], ['Histoire']).cloth)
  assert.equal(binding([], ['تنوع'], 40).cloth, binding([], ['تنوع'], 128).cloth)
  assert.deepEqual(binding([], ['excerpt']), binding([], []))
  assert.equal(jacketOf(coming('pending')).cloth, binding([], [], 120).cloth)
  assert.equal(jacketOf(sparseBook({ kind: 'journal' })).paper, true)
  const suggested = sparseBook({ suggestion: { fields: { subjects: ['fiction'], keywords: ['water', 'wood'] } }, coverHue: 45 })
  assert.deepEqual(jacketOf(suggested), novel)
  assert.equal(jacketOf({ ...suggested, meta: { ...suggested.meta, subjects: ['history'] } }).cloth, binding(['history'], ['water', 'wood']).cloth)
})

test('the ink on every automatic cloth has enough contrast for small type', () => {
  const luminance = (hex) => {
    const [r, g, b] = [1, 3, 5].map((index) => parseInt(hex.slice(index, index + 2), 16) / 255)
    const linear = (v) => v < 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * linear(r) + 0.7152 * linear(g) + 0.0722 * linear(b)
  }
  for (let coverHue = 0; coverHue < 360; coverHue++) {
    const { cloth } = jacketOf(coming('new', { coverHue }))
    assert.match(cloth, /^#[\da-f]{6}$/)
    const [dark, light] = [cloth, inkOf(cloth)].map(luminance).sort((a, b) => a - b)
    assert.ok((light + 0.05) / (dark + 0.05) > 4.5, cloth)
  }
})

test('jacket lettering keeps native scripts, joined characters and punctuation', () => {
  assert.deepEqual(uprightTitle('夏の雨'), ['夏', 'の', '雨'])
  for (const line of ['木・火', '青いノート', '春 2020', '한글', '一二三四五六七八九十一二三四五六七八九']) assert.equal(uprightTitle(line), null)
  const japanese = columnsOf('二つの空と二つの街', 'ja')
  assert.equal(japanese.columns.length, 2)
  assert.equal(japanese.columns.flat().join(''), '二つの空と二つの街')
  assert.equal(columnsOf('봄바람', 'ko').style, 'hangul')
  assert.equal(columnsOf('봄 바람', 'ko'), null)
  assert.equal(columnsOf('海上白云', 'zh').style, 'han')
  assert.deepEqual(titleParts('Outer: The Rivers'), ['Outer:', 'The Rivers'])
  assert.deepEqual(titleParts('短篇：风和雨'), ['短篇：', '风和雨'])
  assert.deepEqual(titleParts('Silent Maps 静かな地図'), ['Silent Maps', '静かな地図'])
  assert.equal(titleParts('The 12:30 Train'), null)
  assert.equal(initialsOf('「霞と雨」'), '霞と')
  assert.equal(initialsOf('暮色中的纸'), '暮色')
  assert.equal(initialsOf('A\u0301gua Nova'), 'A\u0301N')
  assert.equal(initialsOf('किताब'), 'कि')
  assert.equal(languageOf('zh_Hant_TW', '書'), 'zh-hant-tw')
  assert.equal(languageOf('', '星の窓'), 'ja')
  assert.equal(languageOf('', '달빛'), 'ko')
  const measure = (text) => Array.from(text).length
  assert.deepEqual(linesOf('北風「海辺」', measure, 3, 3).lines, ['北風', '「海', '辺」'])
  assert.deepEqual(linesOf('river harbour', measure, 7, 2).lines, ['river', 'harbour'])
  assert.deepEqual(linesOf('e\u0301e\u0301e\u0301', measure, 3, 1), { lines: ['e\u0301…'], shortened: true })
  assert.deepEqual(linesOf('星の窓', measure, 4, 1), { lines: ['星の窓'], shortened: false })
})

test('one plain ground, title and author for the shelf and the 3D book', async () => {
  const text = []
  const grounds = []
  const pen = {
    scale() {},
    fillRect(...box) { grounds.push([this.fillStyle, ...box]) },
    measureText(line) {
      const size = Number(this.font.match(/([\d.]+)px/)[1])
      const width = Array.from(line).length * size * 0.55
      return { width, actualBoundingBoxLeft: this.direction === 'rtl' ? width : 0, actualBoundingBoxRight: this.direction === 'rtl' ? 0 : width, actualBoundingBoxAscent: 0.75 * size, actualBoundingBoxDescent: 0.18 * size }
    },
    fillText(line, x, y) { text.push([line, x, y, this.direction, this.font]) },
  }
  const canvas = { getContext: () => pen, toBlob(done) { done('printed') } }
  const work = coming('proof', { title: '夏の雨', authors: ['光'] })
  paint(canvas, jacketOf(work), 2 / 3, 200)
  assert.equal(grounds.length, 1)
  assert.deepEqual(text.map(([line]) => line), ['夏', 'の', '雨', '光'])
  assert.ok(text.every(([, x, y], i) => x > 0 && x < 1000 && (!i || y > text[i - 1][2])))
  assert.ok(text[0][1] === text[1][1] && text[0][1] > text[3][1])
  document.createElement = () => canvas
  const printed = printJacket(work, 2 / 3)
  assert.equal(printJacket(work, 2 / 3), printed)
  assert.equal(await printed, 'printed')
  assert.deepEqual(text.slice(4), text.slice(0, 4))
  assert.deepEqual(grounds[0], grounds[1])
  paint(canvas, jacketOf(coming('rtl', { title: 'نور البحر', authors: [] })), 0.86, 150)
  assert.equal(text.at(-1)[3], 'rtl')
  assert.equal(text.at(-1)[1], 938)
  text.length = 0
  paint(canvas, jacketOf(coming('pair', { title: 'Quiet Maps 静かな地図', authors: [] })), 2 / 3, 150)
  assert.deepEqual(text.slice(-5).map(([line]) => line), ['静', 'か', 'な', '地', '図'])
  assert.ok(text.at(-1)[1] > text[0][1])
  text.length = 0
  paint(canvas, jacketOf(coming('columns', { title: '朝の窓辺にて', authors: [] })), 2 / 3, 150)
  assert.equal(text.map(([line]) => line).join(''), '朝の窓辺にて')
  assert.ok(text[0][1] > text.at(-1)[1])
})

test('a cover offers each size that it has, with its true width', () => {
  const book = (width) => ({ id: 'a1', file: { cover: { width, height: width * 1.5, tint: '102030', version: 'abc-1' } } })
  const at = (size) => `/api/v2/items/a1/cover/${size}?v=abc-1`
  assert.deepEqual(picturesOf(book(1000)), { src: at(320), srcSet: `${at(160)} 160w, ${at(320)} 320w, ${at(640)} 640w, ${at(1200)} 1000w` })
  assert.equal(picturesOf(book(320)).srcSet, `${at(160)} 160w, ${at(320)} 320w`)
  assert.equal(picturesOf(book(120)).srcSet, `${at(160)} 120w`)
  const jacket = { width: 1067, height: 1600, tint: '405060', version: 'def' }
  assert.equal(picturesOf({ id: 'a1', file: { cover: null }, jacket }).src, '/api/v2/items/a1/jacket/320?v=def')
  assert.equal(picturesOf({ ...book(1000), jacket }).src, at(320))
})

test('a work leads to what is here, then to what comes, then to what can be added', () => {
  const card = (at, can = true) => ({ at, can })
  const [here, coming, nowhere, failed, closed] = [card('here', false), card('coming'), card('nowhere'), card('failed'), card('nowhere', false)]
  assert.equal(bestDoor([closed, failed, nowhere, coming, here]), here)
  assert.equal(bestDoor([closed, failed, nowhere, coming]), coming)
  assert.equal(bestDoor([closed, failed, nowhere]), nowhere)
  assert.equal(bestDoor([closed, failed]), failed)
  assert.equal(bestDoor([closed]), null)
})

test('a jacket has the title without the name of its series', () => {
  assert.deepEqual(['The Ferryman (Harbour Classics)', '灯塔（修订版）【精装】', 'The (Un)making of a Quay', '(Untitled)'].map(shortTitle), ['The Ferryman', '灯塔', 'The (Un)making of a Quay', '(Untitled)'])
})

const bookNamed = (id, more = {}) => ({ id, deletedAt: null, ownerId: 1, visibility: 'public', file: { sha256: id, name: `${id}.pdf` }, meta: { title: id, authors: [] }, ...more })
const findIn = (item, more = {}) => ({ item, page: 4, count: 1, line: { before: 'a ', hit: 'lantern', after: ' burns', marks: [[0, 7]], seek: 'lantern burns' }, ...more })

test('the pages of our books are asked for words, not for a title or an author', () => {
  const ask = (q, more) => inside.questionOf({ q, title: '', author: '', ...more })
  assert.deepEqual([ask(' the  lantern '), ask('la'), ask('灯'), ask('lantern', { title: 'x' }), ask('lantern', { author: 'x' })], ['the lantern', '', '灯', '', ''])
  assert.equal(inside.pagesAddress('a b', 'c'), '/api/v2/book-pages?q=a+b&but=c')
})

test('a book is found once, and only if the member may see it', () => {
  const items = [bookNamed('a'), bookNamed('b', { visibility: 'private' }), bookNamed('c', { visibility: 'private', ownerId: 2 }), bookNamed('d', { deletedAt: '2027-01-01' }), bookNamed('e', { shownAs: 'a' })]
  const finds = ['a', 'e', 'b', 'c', 'd', 'gone'].map((id) => findIn(id))
  assert.deepEqual(inside.ownFinds(finds, items, 1).map(({ item }) => item.id), ['a', 'b'])
  assert.deepEqual(inside.ownFinds(finds, items, 1, new Set(['a'])).map(({ item }) => item.id), ['b'])
})

test('a word goes on being looked for in the open book, a line does not', () => {
  const two = findIn('a', { line: { before: '', hit: 'lantern we trim', after: '', marks: [[0, 7], [11, 15]], seek: '' } })
  assert.deepEqual([inside.spotOf(findIn('a'), false), inside.spotOf(findIn('a'), true).words, inside.spotOf(two, false).words], [{ page: 4, words: 'lantern' }, undefined, undefined])
})

test('the first page shows the titles and a taste of the pages; the next ones follow without a gap', () => {
  assert.deepEqual([inside.firstPage(0, 25, false), inside.firstPage(4, 25, false), inside.firstPage(24, 25, false), inside.firstPage(4, 25, true)], [3, 7, 25, 25])
  const list = Array.from({ length: 31 }, (_, k) => k)
  const pages = [1, 2, 3].map((page) => paginate(list, page, 25, 5))
  assert.deepEqual(pages.map(({ items, page, pages: all, from }) => [items[0], items.length, page, all, from]), [[0, 5, 1, 3, 0], [5, 25, 2, 3, 5], [30, 1, 3, 3, 30]])
  assert.deepEqual([paginate([], 1).pages, paginate(list, 9).page, paginate(list.slice(0, 25), 1).pages, paginate(list, 2).from], [1, 2, 1, 25])
})

test('an edition fills its fields, another one takes its place, and a second press gives the old ones back', () => {
  const meta = { title: 'Ledger', authors: ['A'], year: null, publisher: 'Own Press', isbn: '' }
  const first = choice.editionPatch({ year: 1987, publisher: 'Harbour Press', isbn: '9780306406157', proof: [] }, null, true)
  const other = choice.editionPatch({ year: 1991, publisher: null, isbn: null, proof: [] }, null, true)
  assert.deepEqual(other, { year: 1991 })
  const one = choice.chosen(meta, {}, {}, first)
  const taken = { ...meta, ...one.patch }
  assert.equal(choice.isTaken(taken, first), true)
  const two = choice.chosen(taken, one.before, first, other)
  assert.deepEqual({ ...taken, ...two.patch }, { ...meta, year: 1991 })
  assert.deepEqual({ ...taken, ...two.patch, ...choice.chosen({ ...taken, ...two.patch }, two.before, other, null).patch }, meta)
})

test('a field that was typed after the choice keeps its words', () => {
  const first = { year: 1987, publisher: 'Harbour Press' }
  const { patch, before } = choice.chosen({ year: null, publisher: '' }, {}, {}, first)
  const typed = { ...patch, publisher: 'Typed Press' }
  assert.deepEqual(choice.chosen(typed, before, first, null).patch, { year: null })
})

test('an excerpt gets the name of its book, and an article its journal', () => {
  const book = { title: 'The Winter Garden', authors: ['Aiko Tanabe'], kind: 'book', item: null, isNear: false }
  assert.deepEqual(choice.workPatch(book, false), { journalName: 'The Winter Garden' })
  assert.deepEqual(choice.workPatch(book, true), { title: 'The Winter Garden', authors: ['Aiko Tanabe'] })
  const translated = { ...book, subtitle: 'Notes', authors: ['Aiko Tanabe', 'Rowan Ellery'] }
  assert.deepEqual(choice.editionPatch({ year: 1987, publisher: null, isbn: null, authors: ['Tanabe, Aiko'], proof: [] }, translated, true), { title: 'The Winter Garden', subtitle: 'Notes', authors: ['Aiko Tanabe'], year: 1987 })
  const article = { ...book, kind: 'journal', article: { journal_name: 'Tide Studies', year: 1999, volume: '4', issue: null, doi: '10.1/x', authors: [] } }
  assert.deepEqual(choice.workPatch(article, false), { title: 'The Winter Garden', authors: ['Aiko Tanabe'], journalName: 'Tide Studies', year: 1999, volume: '4', doi: '10.1/x' })
  assert.equal(choice.keyOf('The  Winter Garden!', ['Tanabe, A.']), choice.keyOf('the winter garden', ['tanabe a']))
})

test('the command for an agent carries the address and the key, and an app that takes both gets the key alone', () => {
  const [origin, key] = ['https://library.example', 'ba_made-up']
  const command = desk.setupFor('code', origin, key)
  assert.match(command, /^claude mcp add .*--transport http library https:\/\/library\.example\/api\/v2\/mcp --header "Authorization: Bearer ba_made-up"$/)
  assert.deepEqual(['claude', 'other'].map((app) => desk.setupFor(app, origin, key)), [key, key])
  assert.equal(desk.serverAt(origin), 'https://library.example/api/v2/mcp')
  assert.ok(!desk.HIDDEN_KEY.match(/ba_[A-Za-z0-9]/))
})

test('each work on the shelf takes the state of its order, and loses what the order no longer says', () => {
  const row = { title: 'Notes on the Harbour', author: 'Tobias Achterberg', year: '1981' }
  const works = [{ work: 'w_1', reason: 'why', row, state: 'ready' }, { work: 'w_2', reason: 'why', row, state: 'coming', share: 0.4, left: 95, isSlow: true }, { work: 'w_3', reason: 'why', row, state: 'here', item: 'one' }]
  const answers = [{ id: 'a', finds: [{ item: 'two', reason: 'why' }, ...works] }, { id: 'b', finds: [{ row, line: {}, reason: 'why' }] }]
  const next = desk.withOrders(answers, { w_1: { state: 'waits' }, w_2: { state: 'failed', why: 'silent' }, w_9: { state: 'coming' } })
  assert.deepEqual(next[0].finds.slice(1), [{ ...works[0], state: 'waits' }, { work: 'w_2', reason: 'why', row, isSlow: true, state: 'failed', why: 'silent' }, works[2]])
  assert.equal(next[0].finds[0], answers[0].finds[0])
  assert.equal(next[1], answers[1])
  assert.deepEqual(desk.withOrders(next, { w_2: {} })[0].finds[2], { work: 'w_2', reason: 'why', row, isSlow: true, state: 'ready' })
  assert.deepEqual(next[0].finds.slice(1).map(desk.isOnTheWay), [true, false, false])
  assert.deepEqual([...answers[0].finds, ...answers[1].finds].map((find) => [desk.isWork(find), desk.isFar(find)]), [[false, false], [true, false], [true, false], [true, false], [false, true]])
})

test('the time that is left is told in whole minutes, and in hours when it is long', async () => {
  const { SHELF } = await import(new URL('./babel/frontend/src/copy/shelf.ts', import.meta.url))
  assert.deepEqual([4, 95, 1_481, 5_400, 7_300, 20_000].map(SHELF.left), ['1 min left', '2 min left', '25 min left', '90 min left', '2 h left', '6 h left'])
  assert.deepEqual([0.002, 0.08, 1].map(SHELF.share), ['1 %', '8 %', '100 %'])
})

test('a page that could not be kept is a link with the name of its site', () => {
  const link = { link: 'https://www.museum.example/shows?id=2', title: 'Lamps', reason: 'why' }
  const row = { title: 'Notes on the Harbour', author: 'Tobias Achterberg', year: '1981' }
  assert.deepEqual([link, { work: 'w_1', reason: 'why', row, state: 'ready' }, { item: 'one', reason: 'why' }].map(desk.isLink), [true, false, false])
  assert.deepEqual([desk.isWork(link), desk.isFar(link)], [false, false])
  assert.deepEqual([link.link, 'nonsense', ''].map(desk.siteOf), ['museum.example', '', ''])
})

test('an address leads to a page and a line of a book, and nonsense leads to its start', () => {
  const find = { item: 'one', page: 12, line: { before: '', hit: 'a lamp & a boat', after: '', seek: 'a lamp & a boat = 1' }, reason: 'why' }
  const address = new URL(desk.addressOf(find), 'https://library.example')
  assert.equal(address.pathname, '/read/one')
  assert.deepEqual(desk.placeIn(address.searchParams), { line: 'a lamp & a boat = 1', page: 12 })
  assert.equal(desk.addressOf({ ...find, page: undefined, line: { ...find.line, seek: undefined } }), '/read/one')
  assert.deepEqual(desk.placeIn(new URLSearchParams('page=7')), { line: '', page: 7 })
  for (const query of ['', 'page=-3', 'page=two', 'page=1.5', 'line=%20', 'answer=x']) assert.equal(desk.placeIn(new URLSearchParams(query)), null)
  assert.equal(desk.placeIn(new URLSearchParams({ line: 'x'.repeat(900) })).line.length, 400)
})

test('the answer that was asked for opens, else the newest one that nobody saw', () => {
  const answers = [{ id: 'c', isNew: false }, { id: 'b', isNew: true }, { id: 'a', isNew: true }]
  assert.equal(desk.firstOpen(answers, 'a'), 'a')
  assert.equal(desk.firstOpen(answers, 'gone'), 'b')
  assert.equal(desk.firstOpen(answers.map((one) => ({ ...one, isNew: false })), null), null)
})

test('an agent has the name of its app', () => {
  assert.equal(desk.agentName({ name: 'Other', client: 'claude-code' }), 'Claude Code')
  assert.equal(desk.agentName({ name: 'Claude Desktop', client: 'claude-ai (via mcp-remote 0.1.29)' }), 'Claude')
  assert.equal(desk.agentName({ name: 'Other', client: 'Night Desk' }), 'Night Desk')
  assert.equal(desk.agentName({ name: 'Claude Code', client: null }), 'Claude Code')
})

test('words of a book may leave if it is published, and words of a thesis never', () => {
  const paper = sparseBook({ visibility: 'private', extra: {} })
  const withMeta = (meta, more = {}) => ({ ...paper, ...more, meta: { ...paper.meta, isbn: '', doi: '', publisher: '', issn: '', subtitle: '', description: '', ...meta } })
  assert.equal(mayLeave(withMeta({})), false)
  assert.equal(mayLeave(withMeta({ publisher: 'Harbour Press' })), true)
  assert.equal(mayLeave(withMeta({ publisher: 'A University' }, { extra: { thesis_file: 'x' } })), false)
  assert.equal(mayLeave(withMeta({ publisher: 'A University', subtitle: 'PhD thesis' })), false)
  assert.equal(mayLeave(withMeta({}, { visibility: 'public' })), true)
})

import { test, afterEach } from 'node:test'
import assert from 'node:assert/strict'

const from = (name) => import(new URL(`./babel/frontend/src/library/${name}.ts`, import.meta.url))
const { arrivesAs, asksFirst, deedsFor, detailsOfRecord, detailsOfRow, hasFile, isHere, isTaken, keepsFile, kindOf, namesOfRecord, namesOfRow, noticeAtEnd, offersVault, resultOfRow, spotOfJob, spotOfNames, stockOf, zlibWaiting } = await from('found')
const { createLiveAdapter } = await from('live-adapter')
const { createLiveApi } = await from('live-api')
const { languageCode, languageName } = await from('names')
const { addressOfCopy, bylineOf, copiesApi, creditsOf, deedsOfCopy, detailsOfCopy, hasCopy, namesOfCopy, rowOf } = await from('copies')
const { peopleIn } = await from('people')

const MD5 = 'AB'.repeat(16)
const FILE = `md5:${MD5.toLowerCase()}`
const LIVE = 'zlive:9000001:abc123def'
const TAKEN = { book: ['pdf', 'epub', 'mobi', 'azw3', 'fb2', 'djvu', 'txt'], journal: ['pdf', 'epub'] }
const takes = (format, kind) => TAKEN[kind].includes(format)
const withReader = { takes, reads: (format) => ['pdf', 'epub', 'txt'].includes(format) }
const withoutReader = { takes, reads: () => false }

const realFetch = globalThis.fetch
afterEach(() => { globalThis.fetch = realFetch })

const row = (local = {}, overrides = {}) => ({
  id: '9000001:abc123def', title: 'The Harbour Papers', authors: ['Ada One', 'Ben Two'], publisher: 'Placeholder Press', year: 2019, language: 'English', extension: 'EPUB', size_bytes: 2500000, isbns: ['0000000001', '9780000000001'],
  local: { state: 'none', md5: null, source_id: null, job_id: null, ...local }, ...overrides,
})
const file = { id: 'file', kind: 'queue', variant: 'primary', label: 'Download', result: { mode: 'file', md5: MD5, id: '77' } }
const open = { id: 'open', kind: 'queue', variant: 'ghost', label: 'Open-access copy', result: { mode: 'open', doi: 'https://doi.org/10.5555/Made.Up' } }
const alternate = { id: 'alt', kind: 'queue', variant: 'secondary', label: 'Alternate copy', result: { mode: 'scimag', doi: '10.5555/Made.Up', md5: MD5 } }
const record = (overrides = {}) => ({
  key: 'D0:0:1', source: 'D0', title: 'On Tides', authors: ['Cy Three; Dee Four'], year: '1987', language: 'English', format: 'PDF', doi: '10.5555/Made.Up', isbn: '9780000000002', size: 4000, fileMapped: true, actions: [file], links: [], ...overrides,
})
const arrival = (found, state, overrides = {}) => ({ id: `new-${found}`, found, state, jobId: null, itemId: null, ...overrides })
const item = (id, found, overrides = {}) => ({ id, found, deletedAt: null, ...overrides })
const job = (status, overrides = {}) => ({ id: 'job', title: 'The Harbour Papers', status, file_url: status === 'ready' ? '/api/jobs/job/file' : undefined, filename: status === 'ready' ? 'harbour.epub' : undefined, ...overrides })

test('the main button reads what the reader can open, and else adds', () => {
  for (const format of ['PDF', 'epub', '.txt', 'MOBI', 'azw', 'AZW3', 'lit', 'fb2', 'fb2.zip', 'DJVU', '.djv']) assert.deepEqual(deedsFor(format, 'book', withReader), ['read', 'add', 'download'], format)
  for (const unknown of [undefined, null, '']) assert.deepEqual(deedsFor(unknown, 'book', withReader), ['add', 'download'])
})

test('a format that the vault cannot keep can only be downloaded', () => {
  for (const format of ['RTF', 'doc', 'cbr', 'chm', 'zip']) assert.deepEqual(deedsFor(format, 'book', withReader), ['download'], format)
  assert.deepEqual(deedsFor('mobi', 'journal', withReader), ['read', 'add', 'download'])
})

test('without the reader there is no Read', () => {
  assert.deepEqual(deedsFor('epub', 'book', withoutReader), ['add', 'download'])
  assert.deepEqual(deedsFor('djvu', 'book', withoutReader), ['add', 'download'])
  assert.deepEqual(deedsFor('djvu', 'book', withReader), ['read', 'add', 'download'])
  assert.deepEqual(deedsFor('cbr', 'book', withoutReader), ['download'])
})

test('older book formats arrive as EPUB, and scans in DjVu as PDF', () => {
  for (const format of ['mobi', 'AZW', 'azw3', '.lit', 'FB2', 'fb2.zip']) assert.equal(arrivesAs(format), 'epub', format)
  for (const [format, arrives] of [['PDF', 'pdf'], ['.DjVu', 'pdf'], ['djv', 'pdf'], ['txt', 'txt'], [null, ''], ['', '']]) assert.equal(arrivesAs(format), arrives)
})

const allowance = (overrides) => ({ remaining: 6, limit: 10, own_remaining: 6, used: 4, pool_remaining: 40, pool_limit: 50, pool_known: true, pool_limited: true, unlimited: false, reset_at: null, ...overrides })

test('one click is enough until the last download of the day', () => {
  for (const [remaining, asks] of [[6, false], [2, false], [1, true], [0, false]]) assert.equal(asksFirst(false, allowance({ remaining })), asks, String(remaining))
  assert.equal(asksFirst(false, allowance({ remaining: 6, pool_remaining: 1 })), false)
  assert.equal(asksFirst(false, null), false)
  assert.equal(asksFirst(false, undefined), false)
})

test('a book that waits for its download counts as taken', () => {
  for (const [remaining, waiting, asks] of [[2, 0, false], [2, 1, true], [3, 1, false], [3, 2, true], [1, 1, true], [0, 1, false]]) {
    assert.equal(asksFirst(false, allowance({ remaining }), waiting), asks, `${remaining} left, ${waiting} waiting`)
  }
  assert.equal(asksFirst(false, allowance({ unlimited: true, pool_remaining: 2 }), 1), true)
  assert.equal(asksFirst(true, allowance({ remaining: 2 }), 1), false)
})

test('a book that waits in Downloads and for the vault is counted once, and not after it starts', () => {
  const inDownloads = (id, status, mode = 'Source Z live') => ({ id, status, mode })
  const arriving = (found, state, jobId, share = null) => ({ found, state, jobId, share, itemId: null })
  assert.equal(zlibWaiting([inDownloads('a', 'queued'), inDownloads('b', 'preparing'), inDownloads('c', 'downloading'), inDownloads('d', 'queued', 'File')], []), 2)
  assert.equal(zlibWaiting([inDownloads('a', 'queued')], [arriving('zlive:1:abcd', 'coming', 'a'), arriving('zlive:2:abcd', 'coming', null)]), 2)
  assert.equal(zlibWaiting([inDownloads('a', 'downloading')], [arriving('zlive:1:abcd', 'coming', 'a')]), 0)
  assert.equal(zlibWaiting([], [arriving('zlive:1:abcd', 'coming', 'b', 0.2), arriving('md5:x', 'coming', null), arriving('zlive:2:abcd', 'offered', 'c'), arriving('zlive:3:abcd', 'failed', null)]), 0)
})

test('a member without a limit is asked at the last download of the pool', () => {
  const asks = (overrides) => asksFirst(false, allowance({ unlimited: true, remaining: 1, ...overrides }))
  assert.equal(asks({ pool_remaining: 1 }), true)
  assert.equal(asks({ pool_remaining: 2 }), false)
  assert.equal(asks({ pool_remaining: 1, pool_known: false }), false)
  assert.equal(asks({ pool_remaining: null }), false)
})

test('a file that is already there is never a question', () => {
  assert.equal(asksFirst(true, allowance({ remaining: 1 })), false)
  assert.equal(asksFirst(true, allowance({ unlimited: true, pool_remaining: 1 })), false)
})

test('a live row goes by its own name, and also by the file that is known for it', () => {
  assert.deepEqual(namesOfRow(row()), { own: [LIVE], also: [] })
  assert.deepEqual(namesOfRow(row({ state: 'possible', md5: MD5 })), { own: [LIVE], also: [] })
  assert.deepEqual(namesOfRow(row({ state: 'catalogue', md5: MD5 })), { own: [LIVE], also: [FILE] })
  assert.deepEqual(namesOfRow(row({ state: 'verified', md5: MD5, source_id: '77' })), { own: [FILE], also: [LIVE] })
  assert.deepEqual(namesOfRow(row({ state: 'verified', md5: MD5 })), { own: [LIVE], also: [FILE] })
})

test('a file in the library is taken from there and not from the source', () => {
  assert.deepEqual(resultOfRow(row()), { mode: 'zlive', id: '9000001:abc123def' })
  assert.deepEqual(resultOfRow(row({ state: 'catalogue', md5: MD5, source_id: '77' })), { mode: 'zlive', id: '9000001:abc123def' })
  assert.deepEqual(resultOfRow(row({ state: 'verified', md5: MD5, source_id: '77' })), { mode: 'file', md5: MD5, id: '77' })
})

test('a record goes by the names of all its copies', () => {
  assert.deepEqual(namesOfRecord(record({ actions: [file, open, alternate] })), { own: [FILE, 'doi:10.5555/made.up'] })
  assert.deepEqual(namesOfRecord(record({ actions: [{ id: 'page', kind: 'open', variant: 'primary', label: 'Page', href: '/page' }] })), { own: [] })
})

test('an article is an article only in a format that articles have', () => {
  const article = (format, action = file) => kindOf(record({ type: 'Journal article', format }), action)
  assert.equal(article('PDF'), 'journal')
  assert.equal(article('mobi'), 'journal')
  assert.equal(article(undefined), 'journal')
  assert.equal(article('DJVU'), 'journal')
  assert.equal(article('ZIP'), 'book')
  assert.equal(article('DJVU', open), 'journal')
  assert.equal(kindOf(record(), file), 'book')
  assert.equal(kindOf(record(), open), 'journal')
  assert.equal(kindOf(record(), alternate), 'journal')
})

test('the details of a found book go with it', () => {
  assert.deepEqual(detailsOfRow(row()), { title: 'The Harbour Papers', authors: ['Ada One', 'Ben Two'], year: 2019, publisher: 'Placeholder Press', isbn: '0000000001 9780000000001', language: 'en', size: 2500000, kind: 'book' })
  assert.deepEqual(detailsOfRow(row({}, { publisher: null, language: null, year: null, isbns: [], size_bytes: null })), { title: 'The Harbour Papers', authors: ['Ada One', 'Ben Two'], year: null, publisher: '', isbn: '', language: '', size: null, kind: 'book' })
  assert.deepEqual(detailsOfRecord(record(), file), { title: 'On Tides', authors: ['Cy Three', 'Dee Four'], year: 1987, language: 'en', doi: '10.5555/Made.Up', isbn: '9780000000002', size: 4000, kind: 'book' })
  const copy = detailsOfRecord(record({ year: '1987-88' }), open)
  assert.deepEqual([copy.year, copy.size, copy.kind], [null, null, 'journal'])
})

test('a language goes as its code', () => {
  for (const [name, code] of [['English', 'en'], ['Hebrew', 'he'], ['Indonesian', 'id'], ['Traditional Chinese', 'zh-Hant'], ['English, French', 'en'], ['Old Harbour Speech', ''], ['', '']]) assert.equal(languageCode(name), code, name)
  for (const code of ['en', 'ar', 'yi', 'zh', 'zh-Hans']) assert.equal(languageCode(languageName(code)), code)
})

test('trying again needs no new download while the refused file is still there', () => {
  const now = 100 * 3_600_000
  const refused = (error, overrides) => keepsFile({ error, jobId: 'job', createdAt: now - 3_600_000, ...overrides }, now)
  for (const error of ['no_space', 'too_large', 'unreadable']) assert.equal(refused(error), true, error)
  for (const error of ['no_downloads_left', 'not_found', 'off', 'interrupted', 'unavailable', null]) assert.equal(refused(error), false, String(error))
  assert.equal(refused('no_space', { jobId: null }), false)
  assert.equal(refused('no_space', { createdAt: now - 25 * 3_600_000 }), false)
})

const at = (names, items, arrivals) => spotOfNames(names, stockOf(items, arrivals))

test('a book in the vault stands before everything else', () => {
  const own = item('own', [LIVE])
  assert.deepEqual(at({ own: [LIVE] }, [own], [arrival(LIVE, 'coming')]), { at: 'here', item: own })
  assert.equal(at({ own: [LIVE], also: [FILE] }, [item('own', [FILE])], [arrival(LIVE, 'failed')]).at, 'here')
  assert.deepEqual(at({ own: [LIVE] }, [item('own')], []), { at: 'nowhere' })
})

test('a book in the trash can be added again', () => {
  const gone = item('own', [LIVE], { deletedAt: 5 })
  assert.equal(at({ own: [LIVE] }, [gone], []).at, 'nowhere')
  assert.equal(at({ own: [LIVE] }, [gone], [arrival(LIVE, 'ready', { itemId: 'own' })]).at, 'nowhere')
  assert.equal(at({ own: [LIVE] }, [gone], [arrival(LIVE, 'coming')]).at, 'coming')
})

test('a row follows its arrival, also under the name of its file', () => {
  const names = { own: [LIVE], also: [FILE] }
  const way = arrival(FILE, 'coming')
  assert.deepEqual(at(names, [], [way]), { at: 'coming', arrival: way })
  assert.equal(at(names, [], [arrival(LIVE, 'failed'), way]).at, 'coming')
  const own = item('own', [])
  assert.deepEqual(at(names, [own], [arrival(LIVE, 'ready', { itemId: 'own' })]), { at: 'here', item: own })
  assert.equal(at(names, [], [arrival(LIVE, 'ready', { itemId: 'own' })]).at, 'nowhere')
})

test('an error and an offer belong only to the copy that they came from', () => {
  const names = { own: [LIVE], also: [FILE] }
  assert.equal(at(names, [], [arrival(LIVE, 'failed')]).at, 'failed')
  assert.equal(at(names, [], [arrival(LIVE, 'offered')]).at, 'offered')
  assert.equal(at(names, [], [arrival(FILE, 'failed')]).at, 'nowhere')
  assert.equal(at(names, [], [arrival(FILE, 'offered')]).at, 'nowhere')
  const failed = arrival('doi:10.5555/made.up', 'failed')
  assert.deepEqual(at(namesOfRecord(record({ actions: [file, open] })), [], [arrival(FILE, 'offered'), failed]), { at: 'failed', arrival: failed })
})

test('a line in Downloads finds its book by its job', () => {
  const offered = arrival(LIVE, 'offered', { jobId: 'job' })
  const lineAt = (items, arrivals, id = 'job') => spotOfJob(id, stockOf(items, arrivals))
  assert.deepEqual(lineAt([], [offered]), { at: 'offered', arrival: offered })
  assert.equal(lineAt([], [offered], 'another').at, 'nowhere')
  const own = item('own', [LIVE])
  assert.deepEqual(lineAt([own], [offered]), { at: 'here', item: own })
  const ready = arrival(LIVE, 'ready', { jobId: 'job', itemId: 'own' })
  assert.equal(lineAt([item('own', [])], [ready]).at, 'here')
  assert.equal(lineAt([item('own', [LIVE], { deletedAt: 5 })], [ready]).at, 'nowhere')
})

const NOWHERE = { at: 'nowhere', jobId: null }
const OFFERED = { at: 'nowhere', jobId: 'job' }

test('a line offers the vault as long as its file is on its way or there', () => {
  for (const status of ['queued', 'preparing', 'downloading', 'verifying', 'converting', 'ready']) assert.equal(offersVault(job(status), OFFERED, withReader), true, status)
  for (const gone of [job('failed'), job('expired'), job('ready', { file_url: undefined })]) assert.deepEqual([hasFile(gone), offersVault(gone, OFFERED, withReader)], [false, false], gone.status)
  assert.equal(offersVault(job('ready'), NOWHERE, withReader), false)
  assert.equal(offersVault(job('ready', { filename: 'harbour.cbr' }), OFFERED, withReader), false)
  assert.equal(offersVault(job('ready', { filename: 'harbour' }), OFFERED, withReader), true)
})

test('a line keeps Read for a book in the vault after its file is gone', () => {
  const here = (link) => ({ at: 'here', file: '/api/v2/items/own/download', link, open() {} })
  assert.equal(offersVault(job('expired'), here({}), withReader), true)
  assert.equal(offersVault(job('ready'), here(null), withReader), false)
})

test('a line shows why its book did not arrive, and can try again', () => {
  const failed = { at: 'failed', why: 'Your vault is full', found: LIVE, kept: true }
  assert.equal(offersVault(job('ready'), failed, withReader), true)
  assert.equal(offersVault(job('expired'), failed, withReader), false)
  assert.equal(offersVault(job('downloading'), { at: 'coming', share: 0.4 }, withReader), true)
})

test('the notice of a finished download keeps the offer, and is quiet for a book that is in the vault or on its way there', () => {
  const end = (place, more) => noticeAtEnd(job('ready', more), place, withReader)
  assert.equal(end(OFFERED), 'offer')
  assert.equal(end(NOWHERE), 'plain')
  assert.equal(end(OFFERED, { filename: 'harbour.cbr' }), 'plain')
  assert.equal(end({ at: 'failed', why: 'Your vault is full', found: LIVE, kept: true }), 'plain')
  for (const place of [{ at: 'coming', share: null }, { at: 'here', file: '/api/v2/items/own/download', link: null, open() {} }]) assert.deepEqual([isTaken(place), end(place)], [true, 'quiet'], place.at)
  assert.deepEqual([isTaken(OFFERED), isTaken({ at: 'failed' })], [false, false])
})

function service(made) {
  const sent = []
  globalThis.fetch = async (input, init = {}) => {
    sent.push(JSON.parse(init.body))
    return new Response(JSON.stringify(made), { status: 200, headers: { 'Content-Type': 'application/json' } })
  }
  return sent
}

test('a download carries the details only where a vault asks for them', async () => {
  const sent = service({ job: { id: 'job', status: 'queued' } })
  const details = detailsOfRow(row())
  const api = createLiveApi()
  const saved = row({ state: 'verified', md5: MD5, source_id: '77' })
  await api.queueLive(row())
  await api.queueLocal(saved)
  await createLiveAdapter().queue(record(), file)
  assert.ok(sent.every((body) => !('details' in body)))
  await api.queueLive(row(), details)
  await api.queueLocal(saved, details)
  await createLiveAdapter().queue(record(), file, detailsOfRecord(record(), file))
  assert.deepEqual(sent.slice(3).map((body) => [body.mode, body.id, body.details.title]), [['zlive', '9000001:abc123def', 'The Harbour Papers'], ['file', '77', 'The Harbour Papers'], ['file', '77', 'On Tides']])
})

test('a file that is already there comes back with its address', async () => {
  service({ job: { id: 'job', status: 'ready', available: true, file_url: '/api/jobs/job/file' } })
  const there = { job_id: 'job', already: true, file_url: '/api/jobs/job/file' }
  assert.deepEqual(await createLiveApi().queueLive(row()), there)
  assert.deepEqual(await createLiveAdapter().queue(record(), file), there)
  service({ job: { id: 'job', status: 'downloading', file_url: null } })
  assert.deepEqual(await createLiveApi().queueLive(row()), { job_id: 'job', already: false })
})

const copy = (said = {}) => rowOf({ kind: 'book', key: 'libgenrs:nonfiction:77', title: 'On <i>Tides</i>', author: 'Cy Three (auth.); Dee Four', year: '1987', lang: 'en', format: 'mobi', bytes: 2097152, doi: '', ...said })
const article = (author, said = {}) => copy({ kind: 'article', key: 'PMC100', author, year: '', lang: '', format: 'PDF', doi: '10.5555/Made.Up', ...said })

test('an article of Many Copies gives its authors, journal and year, and nothing is invented', () => {
  assert.deepEqual(creditsOf('article', 'One A; Two B · Made-up Journal · 2023 Feb 15'), { authors: ['One A', 'Two B'], credit: 'One A; Two B', journal: 'Made-up Journal', year: '2023' })
  assert.deepEqual(creditsOf('article', 'Made-up J. 2022 Mar 10;22:91. doi: 10.5555/x'), { authors: [], credit: '', journal: 'Made-up J. 2022 Mar 10;22:91.', year: '2022' })
  assert.deepEqual(creditsOf('article', 'Made-up Journal · 2021 May'), { authors: [], credit: '', journal: 'Made-up Journal', year: '2021' })
  assert.deepEqual(creditsOf('article', ''), { authors: [], credit: '', journal: '', year: '' })
  assert.equal(bylineOf(article('A; B; C; D; E · Made-up Journal · 2023'), []), 'A; B; C; et al. · Made-up Journal')
})

test('a copy has one name for the vault, a book is also known by its checksum and an article by its DOI', () => {
  assert.deepEqual(namesOfCopy(copy()), { own: ['manycopies:book:libgenrs:nonfiction:77'], also: [] })
  assert.deepEqual(namesOfCopy(article('')), { own: ['manycopies:article:PMC100'], also: ['doi:10.5555/made.up'] })
  assert.deepEqual(namesOfCopy(copy({ md5: MD5 })).also, [FILE])
  assert.deepEqual(detailsOfCopy(copy()), { title: 'On Tides', authors: ['Cy Three', 'Dee Four'], year: 1987, language: 'en', doi: '', journal: '', size: 2097152, kind: 'book' })
  assert.equal(detailsOfCopy(article('One A · Made-up Journal · 2023')).journal, 'Made-up Journal')
  assert.deepEqual([copy({ title: '' }).title, detailsOfCopy(copy({ title: '' })).title], ['libgenrs:nonfiction:77', ''])
  assert.deepEqual([deedsOfCopy(copy(), withReader), deedsOfCopy(article('', { format: 'djvu' }), withReader), deedsOfCopy(article('', { format: 'zip' }), withReader)], [['read', 'add', 'download'], ['read', 'add', 'download'], ['download']])
})

test('a Gutenberg text has no file and opens at its own address', () => {
  const text = copy({ kind: 'pg', key: '46', bytes: 0, format: '' })
  assert.deepEqual([hasCopy(text), addressOfCopy(text)], [false, 'https://www.gutenberg.org/ebooks/46'])
  assert.deepEqual([hasCopy(copy()), hasCopy(copy({ bytes: 0 })), rowOf({ kind: 'film', key: '1' }), rowOf(null)], [true, false, null, null])
})

test('a refusal of Many Copies keeps its code, and an old page says when it was saved', async () => {
  const answers = [[404, { error: { code: 'not_found' } }], [429, { error: 'Too many' }], [200, { rows: [{ kind: 'pg', key: '1' }], more: true, next_offset: 20, state: 'stale', cached_at: '2026-12-30T10:00:00Z' }]]
  globalThis.fetch = async () => { const [status, body] = answers.shift(); return new Response(JSON.stringify(body), { status }) }
  await assert.rejects(() => copiesApi.queue(copy()), { code: 'not_found' })
  await assert.rejects(() => copiesApi.queue(copy()), { code: 'busy' })
  const page = await copiesApi.search({ q: 'tides', group: 'books', offset: 0 })
  assert.deepEqual([page.rows.length, page.next, page.savedAt], [1, 20, Date.parse('2026-12-30T10:00:00Z')])
})

test('the people of a line are told apart, and a line that is not clear gives nobody', () => {
  const all = (line) => peopleIn(line).all
  assert.deepEqual(all('Gerda Stern, Peter Hollis'), ['Gerda Stern', 'Peter Hollis'])
  assert.deepEqual(all('Smith, John'), ['Smith, John'])
  assert.deepEqual(all('Smith, John; Doe, Jane'), ['Smith, John', 'Doe, Jane'])
  assert.deepEqual(all('Ada One, Ben Two, Jr., ada one'), ['Ada One', 'Ben Two, Jr.'])
  assert.deepEqual(all('Prof. Dr. Uta Muster (auth.)'), ['Uta Muster'])
  assert.deepEqual(all('O\u00a8dön Gru\u00a8n'), ['Ödön Grün'])
  assert.deepEqual(all('Ada One and Ben Two, et al.'), ['Ada One', 'Ben Two'])
  assert.deepEqual(all('Stern, Hollis, Marsh, Quill'), [])
  assert.deepEqual(all(''), [])
})

test('the editors of a collection are its people for the record', () => {
  assert.deepEqual(peopleIn('Ada One, Ben Two (auth.), Cy Three (eds.)'), { all: ['Ada One', 'Ben Two', 'Cy Three'], editors: ['Cy Three'] })
  assert.deepEqual(copy({ author: 'Ada One, Ben Two (auth.), Cy Three (eds.)' }).authors, ['Cy Three'])
})

test('a row says that its file or its title is in the library, and a removed book says nothing', () => {
  const meta = { title: 'On Tides', authors: ['Three, Cy'], year: 1987 }
  const book = { id: 'a', ownerId: 2, deletedAt: null, found: [], file: { ext: 'pdf', md5: MD5 }, meta }
  const said = (item, row = copy({ md5: MD5 }), viewer = 1) => isHere(namesOfCopy(row), detailsOfCopy(row), stockOf([item], [], viewer))
  assert.equal(said(book), 'file')
  assert.equal(said(book, copy({ md5: 'CD'.repeat(16) })), 'title')
  assert.equal(said(book, copy({ year: '1990' })), null)
  assert.equal(said({ ...book, deletedAt: 5 }), null)
  assert.equal(spotOfNames(namesOfCopy(copy({ md5: MD5 })), stockOf([book], [], 1)).at, 'nowhere')
  assert.equal(spotOfNames(namesOfCopy(copy({ md5: MD5 })), stockOf([book], [], 2)).at, 'here')
})

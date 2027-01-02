import { test, afterEach } from 'node:test'
import assert from 'node:assert/strict'

const { placeOfOrder, proQuestApi, rowOf } = await import(new URL('./babel/frontend/src/library/proquest.ts', import.meta.url))
const realFetch = globalThis.fetch
afterEach(() => { globalThis.fetch = realFetch })

const raw = {
  source: 'proquest',
  doc_id: '6234902',
  title: '  A Synthetic Book  ',
  authors: ['Ada Example', 'Ben Fixture'],
  author: 'Example, Ada; Fixture, Ben',
  publisher: 'Example Press',
  year: 2024,
  language: 'eng',
  size: 21314451,
  access: 'download',
  isbns: ['9780000000001'],
  format: 'pdf',
  detail_url: 'https://ebookcentral.proquest.com/lib/test/detail.action?docID=6234902',
  reader_url: 'https://ebookcentral.proquest.com/lib/test/reader.action?docID=6234902',
}

test('a ProQuest row keeps its doc id, byline and links', () => {
  const row = rowOf(raw)
  assert.equal(row.doc_id, '6234902')
  assert.equal(row.title, 'A Synthetic Book')
  assert.equal(row.author, 'Example, Ada; Fixture, Ben')
  assert.equal(row.language, 'English')
  assert.equal(row.size, '20.3\u00a0MB')
  assert.equal(row.canDownload, true)
  assert.equal(row.canScrape, false)
  for (const access of ['read', 'none', undefined]) assert.equal(rowOf({ ...raw, access }).canDownload, false)
  assert.equal(rowOf({ ...raw, access: 'read' }).canScrape, true)
  for (const access of ['download', 'none', undefined]) assert.equal(rowOf({ ...raw, access }).canScrape, false)
  assert.equal(row.year, '2024')
  assert.equal(row.format, 'PDF')
  assert.equal(row.isbns[0], '9780000000001')
  assert.equal(rowOf({ doc_id: '../bad' }), null)
})

test('ProQuest search and queue use their JSON endpoints', async () => {
  const calls = []
  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), init })
    if (String(url).includes('/search?')) {
      return new Response(JSON.stringify({ state: 'fresh', cached_at: '2027-01-01T00:00:00Z', has_more: true, next_page: 2, page_size: 10, rows: [raw] }), { status: 200, headers: { 'Content-Type': 'application/json' } })
    }
    return new Response(JSON.stringify({ job: { id: 'a'.repeat(32), status: 'queued' } }), { status: 202, headers: { 'Content-Type': 'application/json' } })
  }
  const page = await proQuestApi.search({ q: 'synthetic', group: 'all', page: 1 })
  assert.equal(page.page, 1)
  assert.equal(page.next, 2)
  assert.equal(page.size, 10)
  assert.equal(page.rows[0].doc_id, '6234902')
  assert.match(calls[0].url, /\/api\/live\/proquest\/search\?q=synthetic&page=1$/)
  assert.equal((await proQuestApi.search({ q: 'synthetic', group: 'downloadable', page: 1 })).group, 'downloadable')
  assert.match(calls[1].url, /q=synthetic&page=1&downloadable=1$/)
  const made = await proQuestApi.queue(page.rows[0])
  assert.equal(made.job_id, 'a'.repeat(32))
  assert.equal(JSON.parse(calls[2].init.body).mode, 'proquest')
  assert.equal(JSON.parse(calls[2].init.body).confirm, true)
})

test('a row shows how far its order is', () => {
  const stopped = []
  const at = (job) => placeOfOrder(job && { id: 'a1', title: 'A book', mode: 'ProQuest', total: 0, loaded: 0, ...job }, 'No answer', (id) => stopped.push(id))
  assert.equal(at(undefined).at, 'nowhere')
  for (const status of ['queued', 'preparing', 'downloading', 'verifying']) assert.equal(at({ status }).at, 'coming')
  assert.equal(at({ status: 'downloading' }).share, null)
  assert.equal(at({ status: 'downloading', total: 200, loaded: 90 }).share, 0.45)
  assert.equal(at({ status: 'verifying', total: 200, loaded: 210 }).share, 1)
  at({ status: 'downloading' }).stop()
  assert.deepEqual(stopped, ['a1'])
  const here = at({ status: 'ready', file_url: '/api/jobs/a1/file' })
  assert.deepEqual([here.at, here.file, here.link], ['here', '/api/jobs/a1/file', null])
  assert.equal(at({ status: 'ready' }).at, 'nowhere')
  assert.equal(at({ status: 'expired' }).at, 'nowhere')
  assert.equal(at({ status: 'failed', error: 'The file is not complete.' }).why, 'The file is not complete.')
  assert.equal(at({ status: 'failed' }).why, 'No answer')
  assert.equal(at({ status: 'failed', error: 'Cancelled' }).at, 'nowhere')
})

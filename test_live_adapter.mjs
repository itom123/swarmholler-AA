import { test, afterEach } from 'node:test'
import assert from 'node:assert/strict'

const { createLiveAdapter } = await import(new URL('./live-ui/src/library/live-adapter.ts', import.meta.url))
const { createLiveApi } = await import(new URL('./live-ui/src/library/live-api.ts', import.meta.url))

const realFetch = globalThis.fetch
afterEach(() => {
  globalThis.fetch = realFetch
})

const ACTIVE = new Set(['queued', 'preparing', 'resolving', 'downloading', 'verifying', 'converting'])

function rawJob(id, status, updated_at, extra = {}) {
  return {
    id, title: `Title ${id}`, mode: 'file', status,
    bytes_total: 1000, bytes_downloaded: status === 'downloading' ? 500 : 1000,
    speed_bps: status === 'downloading' ? 100 : 0, eta_seconds: null, message: null, error: null,
    filename: status === 'ready' ? `${id}.pdf` : null,
    file_url: status === 'ready' ? `/api/jobs/${id}/file` : null,
    available: status === 'ready', expires_at: null, delivery_count: 0,
    intermediate_bytes: 0, intermediate_cleared: false, updated_at, ...extra,
  }
}

function json(body) {
  return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
}

function fakeService(list) {
  const requests = []
  const handler = async (input, init = {}) => {
    const url = new URL(String(input), 'http://127.0.0.1')
    const method = init.method ?? 'GET'
    requests.push({ method, url, path: url.pathname, since: url.searchParams.get('since'), ids: url.searchParams.get('ids'), init })
    if (method === 'GET' && url.pathname === '/api/jobs') {
      const sinceRaw = url.searchParams.get('since')
      const since = sinceRaw == null ? null : Number(sinceRaw)
      const limit = Number(url.searchParams.get('limit') ?? 25)
      const changed = since == null ? list : list.filter((j) => j.updated_at > since)
      const sorted = [...changed]
        .sort((a, b) => (ACTIVE.has(a.status) ? 0 : 1) - (ACTIVE.has(b.status) ? 0 : 1) || b.updated_at - a.updated_at)
        .slice(0, limit)
      const cursor = Math.max(since ?? 0, ...sorted.map((j) => j.updated_at))
      return json({ jobs: sorted, cursor })
    }
    if (method === 'DELETE' && url.pathname === '/api/jobs') {
      const wanted = new Set((url.searchParams.get('ids') ?? '').split(',').filter(Boolean))
      const cleared = list.filter((j) => wanted.has(j.id) && !ACTIVE.has(j.status)).length
      for (const id of wanted) {
        const i = list.findIndex((j) => j.id === id)
        if (i >= 0) list.splice(i, 1)
      }
      return json({ cleared, remaining: list.length, files_removed: cleared })
    }
    if (method === 'DELETE' && url.pathname.startsWith('/api/jobs/')) {
      return json({ job: list.find((j) => `/api/jobs/${j.id}` === url.pathname) ?? null })
    }
    return new Response('{}', { status: 404 })
  }
  return { handler, requests }
}

const ids = (res) => res.jobs.map((j) => j.id)
const A = 'a'.repeat(32)
const B = 'b'.repeat(32)
const C = 'c'.repeat(32)
const D = 'd'.repeat(32)

test('first poll is full; incremental polls send since and merge changed jobs by id', async () => {
  const list = [rawJob(A, 'downloading', 10), rawJob(B, 'ready', 9), rawJob(C, 'failed', 8)]
  const svc = fakeService(list)
  globalThis.fetch = svc.handler
  const adapter = createLiveAdapter()

  const first = await adapter.jobs()
  assert.deepEqual(ids(first), [A, B, C])
  assert.equal(svc.requests[0].since, null)
  assert.equal(svc.requests[0].url.searchParams.get('limit'), '14')
  assert.ok(svc.requests[0].init.signal instanceof AbortSignal, 'every poll carries an abort signal')

  list[0] = rawJob(A, 'downloading', 12, { bytes_downloaded: 800 })
  list.push(rawJob(D, 'queued', 11))
  const second = await adapter.jobs()
  assert.equal(svc.requests[1].since, '10')
  assert.deepEqual(ids(second), [A, D, B, C], 'changed jobs merged, unchanged kept, active before terminal')
  assert.equal(second.jobs[0].loaded, 800)
  assert.equal(second.jobs[1].status, 'queued')

  list[1] = rawJob(B, 'expired', 13)
  const third = await adapter.jobs()
  assert.equal(svc.requests[2].since, '12')
  assert.deepEqual(ids(third), [A, D, B, C])
  assert.equal(third.jobs[2].status, 'expired')

  const fourth = await adapter.jobs()
  assert.equal(svc.requests[3].since, '13')
  assert.deepEqual(ids(fourth), [A, D, B, C])
})

test('deletions are reconciled by a full listing (no since)', async () => {
  const list = [rawJob(A, 'downloading', 10), rawJob(B, 'ready', 9), rawJob(C, 'failed', 8)]
  const svc = fakeService(list)
  globalThis.fetch = svc.handler
  const adapter = createLiveAdapter()
  await adapter.jobs()

  list.splice(2, 1)
  const incremental = await adapter.jobs()
  assert.equal(svc.requests[1].since, '10')
  assert.deepEqual(ids(incremental), [A, B, C], 'a cursor cannot report deletions')

  const full = await adapter.jobs({ full: true })
  assert.equal(svc.requests[2].since, null)
  assert.deepEqual(ids(full), [A, B], 'full listing replaces the merge')
})

test('an incremental page at the limit triggers an authoritative full re-read', async () => {
  const list = []
  for (let i = 0; i < 20; i++) list.push(rawJob(i.toString(16).padStart(32, '0'), 'downloading', 100 + i))
  const svc = fakeService(list)
  globalThis.fetch = svc.handler
  const adapter = createLiveAdapter()
  const first = await adapter.jobs()
  assert.equal(first.jobs.length, 14)

  for (const job of list) job.updated_at += 1000
  list[0] = rawJob(list[0].id, 'downloading', 2500, { bytes_downloaded: 900 })
  const before = svc.requests.length
  const res = await adapter.jobs()
  const issued = svc.requests.slice(before)
  assert.equal(issued.length, 2, 'incremental page at the limit is followed by a full listing')
  assert.ok(issued[0].since !== null)
  assert.equal(issued[1].since, null)
  assert.equal(res.jobs.length, 14)
  assert.equal(res.jobs[0].id, list[0].id)
  assert.equal(res.jobs[0].loaded, 900, 'the newest change is present after the full re-read')
})

test('clearJobs sends the ids on screen, returns the service counts, and forces a full next poll', async () => {
  const list = [rawJob(A, 'downloading', 10), rawJob(B, 'ready', 9), rawJob(C, 'failed', 8)]
  const svc = fakeService(list)
  globalThis.fetch = svc.handler
  const adapter = createLiveAdapter()
  await adapter.jobs()

  const result = await adapter.clearJobs([B, C])
  const del = svc.requests.find((r) => r.method === 'DELETE')
  assert.equal(del.path, '/api/jobs')
  assert.equal(del.ids, `${B},${C}`)
  assert.match(del.url.searchParams.get('client') ?? '', /^[0-9a-f]{32}$/)
  assert.deepEqual(result, { cleared: 2, remaining: 1, files_removed: 2 })

  const after = await adapter.jobs()
  assert.equal(svc.requests.at(-1).since, null, 'poll after clear is a full listing')
  assert.deepEqual(ids(after), [A])
})

test('clearJobs passes through the server counts when the server clears fewer', async () => {
  const list = [rawJob(A, 'downloading', 10), rawJob(B, 'ready', 9)]
  const svc = fakeService(list)
  globalThis.fetch = svc.handler
  const original = svc.handler
  globalThis.fetch = async (input, init = {}) => {
    const url = new URL(String(input), 'http://127.0.0.1')
    if ((init.method ?? 'GET') === 'DELETE' && url.pathname === '/api/jobs') {
      return json({ cleared: 0, remaining: 2, files_removed: 0 })
    }
    return original(input, init)
  }
  const adapter = createLiveAdapter()
  await adapter.jobs()
  assert.deepEqual(await adapter.clearJobs([B]), { cleared: 0, remaining: 2, files_removed: 0 })
})

test('cancelJob calls DELETE /api/jobs/<id>?client=… and surfaces the server error message', async () => {
  const svc = fakeService([rawJob(A, 'downloading', 10)])
  globalThis.fetch = svc.handler
  const adapter = createLiveAdapter()
  await adapter.cancelJob(A)
  const del = svc.requests[0]
  assert.equal(del.method, 'DELETE')
  assert.equal(del.path, `/api/jobs/${A}`)
  assert.match(del.url.searchParams.get('client') ?? '', /^[0-9a-f]{32}$/)
  assert.equal(del.init.headers['X-Swarmholler-Client'], del.url.searchParams.get('client'))

  globalThis.fetch = async () => new Response(JSON.stringify({ error: 'This job belongs to another client' }), { status: 403, headers: { 'Content-Type': 'application/json' } })
  await assert.rejects(() => adapter.cancelJob(A), /This job belongs to another client/)
  await assert.rejects(() => adapter.cancelJob('not-a-job-id'), /cannot be cancelled/)
})

test('a JSON error from a search carries the HTTP status for the view', async () => {
  globalThis.fetch = async () => new Response(JSON.stringify({ error: 'Try narrower search terms' }), { status: 400, headers: { 'Content-Type': 'application/json' } })
  const adapter = createLiveAdapter()
  await assert.rejects(
    () => adapter.search({ source: 'D0', q: 'x', title: '', author: '', deep: false, page: 1 }),
    (err) => err.code === 'SEARCH_FAILED' && err.status === 400 && err.message === 'Try narrower search terms',
  )
})

test('live status, search normalisation, book detail and zlive queue use the binding API', async () => {
  const row = {
    id: '9000001:abc123def', title: 'Sample record 01 — placeholder', authors: 'Contributor A', publisher: 'Placeholder press', year: '2024', language: 'English', extension: 'epub', size: '2097152', isbns: ['9780000000001'],
    local: { state: 'none', md5: null, source_id: null, job_id: null },
  }
  const calls = []
  globalThis.fetch = async (input, init = {}) => {
    const url = new URL(String(input), 'http://127.0.0.1')
    calls.push({ url, init })
    if (url.pathname === '/api/live/status') return json({ search_enabled: true, downloads_enabled: true, available: 'ready', quota: 'unknown', admin: true })
    if (url.pathname === '/api/live/search') return json({ state: 'fresh', cached_at: null, page: 1, total_pages: 1, rows: [row], notice: null })
    if (url.pathname === '/api/live/book') return json(row)
    if (url.pathname === '/api/jobs' && init.method === 'POST') return json({ job: { id: A, status: 'queued' } })
    return new Response('{}', { status: 404 })
  }
  const api = createLiveApi({ host: true })
  const status = await api.status()
  assert.deepEqual([status.search_enabled, status.downloads_enabled, status.available, status.quota, status.admin], [true, true, 'ready', 'unknown', true])
  assert.equal(calls[0].init.headers['X-Swarmholler-Admin'], '1')
  const search = await api.search({ q: 'sample record', page: 1 })
  assert.equal(search.rows[0].authors[0], 'Contributor A')
  assert.equal(search.rows[0].extension, 'EPUB')
  assert.equal(search.rows[0].size_bytes, 2097152)
  const detail = await api.book(row.id)
  assert.equal(detail.id, row.id)
  const queued = await api.queueLive(detail)
  assert.deepEqual(queued, { job_id: A, already: false })
  assert.equal(calls[1].url.searchParams.get('q'), 'sample record')
  const sent = calls.at(-1).init
  assert.deepEqual(JSON.parse(sent.body), { mode: 'zlive', id: row.id, confirm: true, title: row.title, client: sent.headers['X-Swarmholler-Client'] })
})

test('members never ask for or see the host settings', async () => {
  const asked = []
  globalThis.fetch = async (input, init = {}) => { asked.push(init.headers); return json({ search_enabled: true, downloads_enabled: true, available: 'ready', quota: 'unknown', admin: true }) }
  assert.equal((await createLiveApi().status()).admin, false)
  assert.equal(asked[0]['X-Swarmholler-Admin'], undefined)
})

test('a search brings the start of the next page with it', async () => {
  globalThis.fetch = async () => json(Array.from({ length: 41 }, (_, i) => ({ title: `Record ${i}`, md5: String(i).padStart(32, '0') })))
  const result = await createLiveAdapter().search({ source: 'D0', q: 'x', title: '', author: '', deep: false, page: 1 })
  assert.deepEqual([result.items.length, result.ahead.length, result.has_more], [25, 16, true])
  assert.equal(result.ahead[0].title, 'Record 25')
})

const local = (from, count) => Array.from({ length: count }, (_, i) => ({ title: `Record ${from + i}`, md5: String(from + i).padStart(32, '0') }))
const found = (count) => Array.from({ length: count }, (_, i) => ({ title: `New ${i}`, md5: String(900 + i).padStart(32, '0') }))

function deepService({ rows = 200, deep = json(found(12)) } = {}) {
  const calls = []
  globalThis.fetch = async (input, init = {}) => {
    const url = new URL(String(input), 'http://127.0.0.1')
    calls.push({ path: url.pathname, offset: Number(url.searchParams.get('offset')), body: init.body && JSON.parse(init.body) })
    if (url.pathname === '/archive') return typeof deep === 'function' ? deep() : deep.clone()
    const from = Number(url.searchParams.get('offset'))
    return json(local(from, Math.max(0, Math.min(41, rows - from))))
  }
  return { calls, asked: () => calls.filter(({ path }) => path === '/archive') }
}
const asks = (page, more = {}) => ({ source: 'D0', q: 'glass towns', title: '', author: '', deep: true, page, ...more })

test('the page knows if it can search deeper, and the Deep Index is no source of its own', async () => {
  for (const [list, can] of [[['all', 'books', 'archive'], true], [['all', 'books'], false]]) {
    globalThis.fetch = async () => json(list)
    const { sources, can_deepen } = await createLiveAdapter().sources()
    assert.equal(can_deepen, can)
    assert.deepEqual(sources.map(({ code }) => code), ['D0', 'D2'])
  }
})

test('a usual search never asks the Deep Index', async () => {
  const service = deepService()
  const result = await createLiveAdapter().search(asks(1, { deep: false }))
  assert.equal(service.asked().length, 0)
  assert.ok(result.items.every(({ deep }) => !deep))
})

test('new finds come first, and the pages lose and repeat no record', async () => {
  const service = deepService({ rows: 60 })
  const adapter = createLiveAdapter()
  const pages = []
  for (let page = 1; page <= 3; page += 1) pages.push(await adapter.search(asks(page)))
  const titles = pages.flatMap(({ items }) => items.map(({ title }) => title))
  assert.deepEqual(titles, [...found(12), ...local(0, 60)].map(({ title }) => title))
  assert.deepEqual(pages.map(({ has_more }) => has_more), [true, true, false])
  assert.equal(pages[0].ahead[0].title, pages[1].items[0].title)
  assert.deepEqual(pages[0].items.slice(11, 13).map(({ deep, source }) => [deep, source]), [[true, 'D6'], [undefined, 'D1']])
  assert.equal(new Set(pages.flatMap(({ items }) => items.map(({ key }) => key))).size, 72)
  assert.deepEqual(service.asked().map(({ body }) => body), [{ q: 'glass towns', title: '', author: '' }], 'one question is paid for once')
})

test('only a find of the Deep Index credits Scry, and each record keeps its size', async () => {
  const size = { filesize: 5_242_880 }
  globalThis.fetch = async (input) => json((String(input).includes('/archive') ? found(1) : local(0, 1)).map((row) => ({ ...row, ...size })))
  const { items } = await createLiveAdapter().search(asks(1))
  assert.deepEqual(items.map(({ links }) => links.some(({ href }) => href === 'https://scry.io')), [true, false])
  assert.deepEqual(items.map((item) => item.size), [5_242_880, 5_242_880])
})

test('a find by its words shows them, with a little of what stands around', async () => {
  const line = { before: `${'long before '.repeat(12)}she says: `, hit: 'the lantern is what we carry', after: `, and then ${'much later '.repeat(20)}`, share: 1 }
  globalThis.fetch = async (input) => json((String(input).includes('/archive') ? found(3) : local(0, 1)).map((row, k) => ({ ...row, line: [line, { hit: ' ' }, 'text'][k] })))
  const { items } = await createLiveAdapter().search(asks(1))
  assert.deepEqual(items.map((item) => item.line?.hit), ['the lantern is what we carry', undefined, undefined, undefined])
  assert.match(items[0].line.before, /^…(?:long |before )+she says: $/)
  assert.match(items[0].line.after, /^, and then (?:much |later )+(?:much|later)…$/)
  assert.ok(items[0].line.before.length < 80 && items[0].line.after.length < 120)
})

test('more new finds than one page holds', async () => {
  deepService({ rows: 10, deep: json(found(60)) })
  const adapter = createLiveAdapter()
  const pages = []
  for (let page = 1; page <= 3; page += 1) pages.push(await adapter.search(asks(page)))
  assert.deepEqual(pages.flatMap(({ items }) => items.map(({ title }) => title)), [...found(60), ...local(0, 10)].map(({ title }) => title))
})

test('the usual results stay if the Deep Index refuses or is silent', async () => {
  const refusal = (status, error) => new Response(JSON.stringify({ error }), { status, headers: { 'Content-Type': 'application/json' } })
  for (const [deep, text, closed] of [
    [refusal(402, { code: 'deep_budget', message: 'Your budget is used up.' }), 'Your budget is used up.', true],
    [refusal(403, { code: 'deep_off', message: 'The Deep Index is off.' }), 'The Deep Index is off.', true],
    [refusal(502, 'Try again in a moment.'), 'Try again in a moment.', false],
    [() => { throw new TypeError('no line') }, 'The Deep Index did not answer.', false],
  ]) {
    const service = deepService({ deep })
    const adapter = createLiveAdapter()
    const result = await adapter.search(asks(1))
    assert.deepEqual(result.notice, { text, closed })
    assert.equal(result.items.length, 25)
    await adapter.search(asks(1))
    assert.equal(service.asked().length, 2, 'a refusal is not kept')
  }
})

test('a search that stops also stops the Deep Index', async () => {
  const stop = new AbortController()
  deepService({ deep: () => { stop.abort(); throw stop.signal.reason } })
  await assert.rejects(() => createLiveAdapter().search(asks(1, { signal: stop.signal })), { name: 'AbortError' })
})

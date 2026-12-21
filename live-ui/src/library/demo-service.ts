/**
 * PROTOTYPE ONLY · a simulated local service with synthetic placeholders.
 * Everything here is obviously fake: `Sample record NN`, `Contributor A/B/C`, `20XX`, `Format A–G`,
 * `Type 1–3`, `Batch A–C`, `checksum-00NN`. Never put real names, titles, authors, identifiers, counts or
 * addresses in this file. The live build never imports it (see main.tsx).
 *
 * Handy queries: sample record (two pages) · placeholder topic · demo query · sample* (prefix) ·
 * checksum-0007 (one file) · no match (nothing). D6 answers once, after a pause, up to 60 rows.
 */
import type { Action, Adapter, Job, JobMode, JobStatus, LibraryError, LibraryRecord, LiveAdmin, LiveRow, LiveSearchResult, LiveStatus, QueueResult, RemoteOptions, SearchRequest, SearchResult, Source } from './types'

const LIVE_ROWS: LiveRow[] = Array.from({ length: 6 }, (_, i) => ({
  id: `${9000001 + i}:abc123def${i}`,
  title: `Sample record 0${i + 1} — placeholder`,
  authors: [`Contributor ${String.fromCharCode(65 + (i % 3))}`],
  publisher: 'Placeholder press', year: 2024 - (i % 3), language: 'English', extension: i % 2 ? 'PDF' : 'EPUB', size_bytes: (i + 2) * 1048576, size_text: `${i + 2}.0 MB`, rating: 4 + (i % 2) / 10, isbns: [`97800000000${i}`],
  first_seen: new Date(Date.now() - i * 86400000).toISOString(), last_seen: new Date(Date.now() - i * 3600000).toISOString(), local: { state: i === 0 ? 'verified' : i === 1 ? 'catalogue' : i === 2 ? 'possible' : 'none', md5: i === 0 ? `placeholdermd5${i}` : null, source_id: i === 0 ? `placeholder-source-${i}` : null, job_id: null },
}))

export const SOURCES: Source[] = [
  {
    code: 'D0', label: 'All local', kind: 'aggregate', queryLabel: 'Title, author or identifier', placeholder: 'Title, author or identifier',
    description: 'Runs one query across every enabled local index and groups identical records.',
    examples: ['sample record', 'placeholder topic', 'demo query'],
  },
  ...['D1', 'D2', 'D3', 'D4', 'D5'].map(
    (code, i): Source => ({
      code, label: code, kind: 'local', queryLabel: 'Title, author or identifier', placeholder: `Search ${code}`,
      description: `Searches local index ${code} only.`,
      examples: i % 2 ? ['sample record', 'placeholder topic'] : ['sample record', 'demo query'],
    }),
  ),
  {
    code: 'D6', label: 'D6 · Remote', kind: 'remote', queryLabel: 'Title, author or identifier', placeholder: 'Search remote lookup',
    description: 'Runs a remote lookup only when you press Search. Query terms leave this PC and may use account credits.',
    examples: [],
  },
  {
    code: 'D7', label: 'D7', kind: 'local', optional: true, queryLabel: 'Title, author or identifier', placeholder: 'Search D7',
    description: 'Searches optional local index D7 only.', examples: ['sample record', 'demo query'],
  },
]

export const REMOTE_OPTIONS: RemoteOptions = {
  collection: ['All collections', 'Collection A', 'Collection B', 'Collection C'],
  format: ['All formats', 'Format A', 'Format B', 'Format C', 'Format D', 'Format E', 'Format F', 'Format G'],
}

/* ------------------------------------------------------------------------------ the records */

const AUTHORS = ['Contributor A', 'Contributor B', 'Contributor C']
const LANGS = ['EN', 'DE', 'FR']
const VARIANTS = [
  'short title',
  'a deliberately longer placeholder title used to verify two-line wrapping inside the result card and the Downloads card',
  '',
  'alternate copy only',
  'placeholder topic',
  'no file mapped',
  'demo query',
  'with a record note',
]

const pad = (n: number, w = 2) => String(n).padStart(w, '0')
const MB = 1048576
const NOTE = 'Alternate copy available in another local record.'
const DOWNLOAD: Action = { id: 'file', kind: 'queue', variant: 'primary', label: 'Download item', mode: 'File' }
const ALTERNATE = (variant: Action['variant']): Action => ({ id: 'alt', kind: 'queue', variant, label: 'Alternate copy', mode: 'Alternate' })
const OPEN_COPY: Action = { id: 'open', kind: 'queue', variant: 'ghost', label: 'Open copy', mode: 'Open file' }
const LINK_FILE = { label: 'Open local file', href: '#local-file', external: false }
const LINK_RECORD = { label: 'View record', href: '#record', external: true }

export const RECORDS: LibraryRecord[] = []

for (let n = 1; n <= 64; n++) {
  const v = (n - 1) % VARIANTS.length
  const source = `D${((n - 1) % 5) + 1}`
  const fileMapped = v !== 5
  const variant = VARIANTS[v]
  const actions: Action[] =
    v === 3 ? [ALTERNATE('secondary')] : v === 5 ? [ALTERNATE('ghost')] : v === 6 ? [DOWNLOAD, OPEN_COPY] : v === 7 ? [DOWNLOAD, ALTERNATE('secondary')] : [DOWNLOAD]
  const rec: LibraryRecord = {
    key: `${source}:${n}`,
    source,
    title: `Sample record ${pad(n)}${variant ? ' — ' + variant : ''}`,
    authors: v === 2 ? [] : [AUTHORS[n % 3]],
    year: '20XX',
    language: LANGS[n % 3],
    format: `Format ${'ABCD'[n % 4]}`,
    type: `Type ${(n % 3) + 1}`,
    batch: `Batch ${'ABC'[n % 3]}`,
    fileMapped,
    checksum: `checksum-${pad(n, 4)}`,
    note: v === 5 || v === 7 ? NOTE : undefined,
    actions,
    links: fileMapped && n % 2 ? [LINK_FILE, LINK_RECORD] : [LINK_RECORD],
    demoQueueError: n === 11,
    demoJobFails: n === 13,
  }
  RECORDS.push(rec)
  // The same file in a second index: D0 groups the two into one card.
  if (n % 6 === 0) RECORDS.push({ ...rec, key: `D3:${n}`, source: rec.source === 'D3' ? 'D4' : 'D3' })
}
for (let n = 1; n <= 9; n++)
  RECORDS.push({
    key: `D7:${n}`, source: 'D7', title: `Sample record ${pad(70 + n)} — optional index`, authors: [AUTHORS[n % 3]], year: '20XX', language: 'EN',
    format: 'Format E', type: 'Type 1', batch: 'Batch C', fileMapped: true, checksum: `checksum-${pad(70 + n, 4)}`, actions: [DOWNLOAD], links: [LINK_RECORD],
  })

/* ------------------------------------------------------------------------------------ search */

const norm = (q: string) => q.replace(/\s+/g, ' ').trim().toLowerCase()
const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
const hayOf = (r: LibraryRecord) =>
  [r.title, r.authors.join(' '), r.year, r.language, r.format, r.type, r.batch, r.fileMapped ? 'file mapped' : 'no file mapped', r.checksum].join(' ').toLowerCase()

/** All words must match; a word ending in * is a prefix; `checksum-NNNN` finds one file. */
function matches(r: LibraryRecord, words: string[], hay: string) {
  return words.every((w) => {
    if (/^checksum-\d{4}$/.test(w)) return r.checksum === w
    if (w.length > 1 && w.endsWith('*')) return new RegExp('(^|[^\\p{L}\\p{N}])' + escape(w.slice(0, -1)), 'u').test(hay)
    return hay.includes(w)
  })
}

const has = (text: string, part: string) => !norm(part) || norm(text).includes(norm(part))
const PAGE = 40

function localSearch(req: SearchRequest, enabled: string[]): SearchResult {
  const words = norm(req.q).split(' ').filter(Boolean)
  const pool = RECORDS.filter((r) => (req.source === 'D0' ? enabled.includes(r.source) : r.source === req.source))
  let hits = pool.filter((r) => matches(r, words, hayOf(r)) && has(r.title, req.title) && has(r.authors.join(' '), req.author))
  if (req.source === 'D0') {
    const byFile = new Map<string, LibraryRecord>()
    const grouped: LibraryRecord[] = []
    for (const r of hits) {
      const id = r.checksum ?? r.key
      const g = byFile.get(id)
      if (g) {
        if (!g.sources!.includes(r.source)) g.sources!.push(r.source)
        continue
      }
      const copy = { ...r, key: `D0:${id}`, sources: [r.source] }
      byFile.set(id, copy)
      grouped.push(copy)
    }
    hits = grouped
  }
  const page = Math.max(1, req.page)
  return { page, page_size: PAGE, has_more: hits.length > page * PAGE, remote: false, took_ms: 0, items: hits.slice((page - 1) * PAGE, page * PAGE) }
}

function remoteSearch(req: SearchRequest): SearchResult {
  const q = norm(req.q)
  const count = q.includes('no match') ? 0 : Math.min(60, 14 + (q.length * 7) % 47)
  const items: LibraryRecord[] = Array.from({ length: count }, (_, i) => ({
    key: `D6:${i + 1}`, source: 'D6', title: `Remote record ${pad(i + 1)} — sample result`, authors: [AUTHORS[i % 3]], year: '20XX', language: LANGS[i % 3],
    format: `Format ${'ABCDEFG'[i % 7]}`, type: `Type ${(i % 3) + 1}`, fileMapped: i % 5 !== 0, checksum: `checksum-${pad(200 + i, 4)}`,
    actions: [ALTERNATE('secondary')], links: [LINK_RECORD],
  }))
  return { page: 1, page_size: 60, has_more: false, remote: true, took_ms: 0, items }
}

/* -------------------------------------------------------------------------------- transfers */

function fail(code: LibraryError['code'], message: string): LibraryError {
  const e = new Error(message) as LibraryError
  e.code = code
  return e
}

function later<T>(ms: number, signal: AbortSignal | undefined, fn: () => T): Promise<T> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(new DOMException('Aborted', 'AbortError'))
    const t = setTimeout(() => {
      try {
        resolve(fn())
      } catch (e) {
        reject(e)
      }
    }, ms)
    signal?.addEventListener('abort', () => {
      clearTimeout(t)
      reject(new DOMException('Aborted', 'AbortError'))
    })
  })
}

const PLAN: Record<JobMode, JobStatus[]> = {
  File: ['queued', 'preparing', 'downloading', 'verifying'],
  Alternate: ['queued', 'preparing', 'preparing', 'downloading', 'verifying'],
  'Open file': ['queued', 'downloading', 'verifying', 'converting'],
  'Z-Library live': ['queued', 'preparing', 'downloading', 'verifying', 'converting'],
}
const STAGE_MS: Partial<Record<JobStatus, number>> = { queued: 900, preparing: 1300, verifying: 900, converting: 1500 }
const MESSAGE: Partial<Record<JobStatus, string>> = {
  queued: 'Queued on this PC',
  preparing: 'Preparing the transfer',
  verifying: 'Verifying the file',
  converting: 'Converting for the device',
}

type SimJob = { id: string; title: string; mode: JobMode; checksum: string; created: number; total: number; download_ms: number; fails: boolean; stage?: string }

export type DemoOptions = {
  latency?: number
  remoteLatency?: number
  offline?: boolean
  remoteDown?: boolean
  failSearch?: boolean
  /** Never answer (holds the Searching state). */
  hang?: boolean
  withD7?: boolean
  /** Hours a ready file is kept; 0 keeps it until removed. */
  retentionHours?: number
  /** Live lookup demo state. */
  live?: Partial<LiveStatus>
  liveRows?: LiveRow[]
  liveState?: 'fresh' | 'cached' | 'stale'
  liveNotice?: LiveSearchResult['notice']
  /** Jobs shown exactly as given (for still previews). */
  fixedJobs?: Job[]

  /** Live jobs started part-way through, as [title, mode, ms already elapsed, stage line]. */
  seedJobs?: [string, JobMode, number, string?][]
}

export function createDemoService(opts: DemoOptions = {}): Adapter {
  const latency = opts.latency ?? 360
  const remoteLatency = opts.remoteLatency ?? 1400
  const retention = opts.retentionHours ?? 24
  const demoRows = opts.liveRows ?? LIVE_ROWS
  const enabled = SOURCES.filter((s) => s.kind !== 'remote' && s.code !== 'D0' && (!s.optional || opts.withD7)).map((s) => s.code)
  let jobs: SimJob[] = []
  let fixed = opts.fixedJobs
  let seq = 0

  const sizeOf = (title: string) => (2 + (title.length % 9) * 3.7) * MB
  const downloadMs = (total: number) => Math.round(2600 + 900 * Math.log10(1 + total / 1e5))

  for (const [title, mode, elapsed, stage] of opts.seedJobs ?? []) {
    const total = sizeOf(title)
    jobs.push({ id: 'S' + ++seq, title, mode, checksum: 'seed-' + seq, created: Date.now() - elapsed, total, download_ms: downloadMs(total) * 2, fails: false, stage })
  }

  function look(job: SimJob, now: number): Job {
    const out: Job = { id: job.id, title: job.title, mode: job.mode, status: 'queued', total: job.total, loaded: 0 }
    let t = now - job.created
    for (const stage of PLAN[job.mode]) {
      const ms = stage === 'downloading' ? job.download_ms : STAGE_MS[stage]!
      if (t < ms) {
        out.status = stage
        out.message = MESSAGE[stage]
        if (stage === 'preparing') out.stage = job.stage
        if (stage === 'downloading') {
          const share = t / ms
          if (job.fails && share >= 0.62)
            return { ...out, status: 'failed', loaded: Math.round(job.total * 0.62), error: 'Transfer failed — demo error text', stage: 'Retry from the result card when ready.' }
          out.loaded = Math.round(job.total * share)
          out.speed = Math.round(job.total / (ms / 1000))
          out.eta_s = Math.max(1, Math.ceil((ms - t) / 1000))
        }
        return out
      }
      t -= ms
    }
    if (job.fails) return { ...out, status: 'failed', loaded: Math.round(job.total * 0.62), error: 'Transfer failed — demo error text' }
    const readyAt = now - t
    return { ...out, status: 'ready', loaded: job.total, clears_at: retention ? readyAt + retention * 3600_000 : null, file_url: '#file' }
  }

  const active = (j: Job) => j.status !== 'ready' && j.status !== 'failed' && j.status !== 'expired'

  return {
    demo: true,
    sources: () => later(80, undefined, () => ({ sources: SOURCES.filter((s) => !s.optional || opts.withD7), remote_options: REMOTE_OPTIONS, retention_hours: retention })),
    search: (req) => {
      const remote = req.source === 'D6'
      const answer = later(remote ? remoteLatency : latency, req.signal, () => {
        if (opts.offline) throw fail('OFFLINE', 'The local service is offline.')
        if (remote && opts.remoteDown) throw fail('REMOTE_DOWN', 'The remote lookup did not answer.')
        if (opts.failSearch) throw fail('SEARCH_FAILED', 'The local search did not answer.')
        const res = remote ? remoteSearch(req) : localSearch(req, enabled)
        return { ...res, took_ms: remote ? 1380 : 60 + ((res.items.length * 13) % 240) }
      })
      return opts.hang ? answer.then(() => new Promise<SearchResult>(() => {})) : answer
    },
    queue: (rec, action) =>
      later(420, undefined, () => {
        if (opts.offline) throw fail('OFFLINE', 'The local service is offline.')
        if (rec.demoQueueError) throw fail('QUEUE_FAILED', 'Queue is full — demo error text. Try again in a minute.')
        const now = Date.now()
        for (const j of jobs) {
          const v = look(j, now)
          if (j.checksum === rec.checksum && j.mode === action.mode && v.status !== 'failed') return { job_id: j.id, already: v.status === 'ready' }
        }
        const total = sizeOf(rec.title)
        const job: SimJob = { id: 'J' + ++seq, title: rec.title, mode: action.mode ?? 'File', checksum: rec.checksum ?? rec.key, created: now, total, download_ms: downloadMs(total), fails: !!rec.demoJobFails }
        jobs.push(job)
        fixed = undefined
        return { job_id: job.id, already: false }
      }),
    liveStatus: async () => later(30, undefined, () => ({
      search_enabled: opts.live?.search_enabled ?? true,
      downloads_enabled: opts.live?.downloads_enabled ?? true,
      available: opts.live?.available ?? 'ready',
      quota: opts.live?.quota ?? 'available',
      admin: opts.live?.admin ?? false,
    })),
    liveSearch: async (req) => later(120, req.signal, () => ({
      state: opts.liveState ?? 'fresh',
      cached_at: new Date(Date.now() - (opts.liveState === 'cached' ? 2 : 0) * 3600000).toISOString(),
      page: req.page,
      total_pages: 1,
      rows: demoRows.filter((row) => req.q.toLowerCase().split(/\s+/).every((word) => row.title.toLowerCase().includes(word) || row.authors.join(' ').toLowerCase().includes(word))),
      notice: opts.liveNotice ?? null,
    })),
    adminLive: async () => ({
      search_enabled: opts.live?.search_enabled ?? true, downloads_enabled: opts.live?.downloads_enabled ?? true, auto_fallback: false, per_client_daily_downloads: 5,
      version: '0.0.17', binary_found: true, signed_in: opts.live?.available !== 'signed_out', last_doctor: { working_domains: 1, checked_at: new Date().toISOString() },
      quota: { known: true, remaining: 7, limit: 10 }, cache: { books: demoRows.length, queries: 1, size_bytes: 1024, oldest: null, newest: new Date().toISOString() }, circuit: { open: false, until: null }, events: [],
    }),
    updateLiveSettings: async (settings) => ({
      search_enabled: settings.search_enabled ?? opts.live?.search_enabled ?? true, downloads_enabled: settings.downloads_enabled ?? opts.live?.downloads_enabled ?? true, auto_fallback: settings.auto_fallback ?? false, per_client_daily_downloads: settings.per_client_daily_downloads ?? 5,
      version: '0.0.17', binary_found: true, signed_in: true, last_doctor: null, quota: { known: true, remaining: 7, limit: 10 }, cache: { books: demoRows.length, queries: 1, size_bytes: 1024, oldest: null, newest: null }, circuit: { open: false, until: null }, events: [],
    }),
    checkLive: async () => (await (async () => {
      const next = await (createDemoService(opts).adminLive?.() as Promise<LiveAdmin>)
      return next
    })()),
    clearLiveCache: async () => ({
      search_enabled: opts.live?.search_enabled ?? true, downloads_enabled: opts.live?.downloads_enabled ?? true, auto_fallback: false, per_client_daily_downloads: 5,
      version: '0.0.17', binary_found: true, signed_in: true, last_doctor: null, quota: { known: true, remaining: 7, limit: 10 }, cache: { books: 0, queries: 0, size_bytes: 0, oldest: null, newest: null }, circuit: { open: false, until: null }, events: [],
    }),
    liveBook: async (id) => {
      const row = demoRows.find((item) => item.id === id)
      if (!row) throw fail('SEARCH_FAILED', 'The live record is unavailable.')
      return row
    },
    queueLive: async (row) => later(120, undefined, () => {
      const existing = jobs.find((job) => job.checksum === row.id)
      if (existing) return { job_id: existing.id, already: false }
      const now = Date.now()
      const job: SimJob = { id: 'J' + ++seq, title: row.title, mode: 'Z-Library live', checksum: row.id, created: now, total: sizeOf(row.title), download_ms: 3200, fails: false }
      jobs.push(job)
      fixed = undefined
      return { job_id: job.id, already: false }
    }),
    jobs: () =>
      later(60, undefined, () => {
        if (opts.offline) throw fail('OFFLINE', 'The local service is offline.')
        if (fixed) return { retention_hours: retention, jobs: fixed }
        const now = Date.now()
        const all = jobs.map((j) => look(j, now)).reverse()
        return { retention_hours: retention, jobs: [...all.filter(active), ...all.filter((j) => !active(j))].slice(0, 14) }
      }),
    clearJobs: () => {
      jobs = []
      fixed = undefined
    },
  }
}

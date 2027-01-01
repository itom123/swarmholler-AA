import { CLIENT_ID } from './client-id.ts'
import { csrfHeader } from './csrf.ts'
import { arrivesAs, isConverted } from './found.ts'
import { languageName, plainTitle, typeName } from './names.ts'
import { createPageCache } from './page-cache.ts'
import { SECTION_PAGE_SIZE } from './page-size.ts'
import type {
  FoundLine,
  Action,
  Adapter,
  ClearResult,
  FailCode,
  Job,
  JobMode,
  JobStatus,
  LibraryError,
  LibraryRecord,
  Notice,
  QueueResult,
  RecordLink,
  SearchRequest,
  SearchResult,
  Source,
} from './types'

const PAGE_SIZE = SECTION_PAGE_SIZE
const DEEP_WAIT_MS = 15_000
const DEEP_KEPT = 40
const REQUEST_TIMEOUT_MS = 8000
const DEEP_CODE = 'D6'
const DEEP_CATALOG = 'archive'
const SCRY_CREDIT = 'Data via Scry'
const DEEP_SILENT = 'The Deep Index did not answer.'
const DEEP_CLOSED = [402, 403]

type RawRow = Record<string, unknown>
type RawJob = Record<string, unknown>
type SourceDef = Omit<Source, 'optional'> & { optional?: boolean }

const SOURCE_DEFS: Record<string, SourceDef> = {
  all: {
    code: 'D0',
    label: 'All local',
    queryLabel: 'Title, author or identifier',
    placeholder: 'Title, author, DOI, ISBN or MD5',
    description: 'Runs one query across every enabled local index and groups identical records.',
    examples: ['Ursula Le Guin', 'Elliptic curves', 'Zero knowledge'],
  },
  native: {
    code: 'D1',
    label: 'D1',
    queryLabel: 'Title, author, DOI, ISBN or MD5',
    description: 'Searches local index D1 only.',
    examples: ['Cryptography', 'Quantum optics'],
  },
  books: {
    code: 'D2',
    label: 'D2',
    queryLabel: 'Title, author or MD5',
    description: 'Searches local index D2 only.',
    examples: ['Ursula Le Guin', 'Elliptic curves', 'Invisible cities'],
  },
  libgen: {
    code: 'D3',
    label: 'D3',
    queryLabel: 'Title, author or MD5',
    description: 'Searches local index D3 only.',
    examples: ['Linear algebra', 'Dostoevsky'],
  },
  zlib3: {
    code: 'D4',
    label: 'D4',
    queryLabel: 'Title, author or MD5',
    description: 'Searches local index D4 only.',
    examples: ['Topology', 'Ursula Le Guin'],
  },
  arxiv: {
    code: 'D5',
    label: 'D5',
    queryLabel: 'Title, author or ID',
    description: 'Searches local index D5 only.',
    examples: ['Attention is all you need', 'Quantum gravity', 'Graph isomorphism'],
  },
  iacr: {
    code: 'D7',
    label: 'D7',
    optional: true,
    queryLabel: 'Title, author or ID',
    description: 'Searches optional local index D7 only.',
    examples: ['Zero knowledge', 'Pairings', 'Recursive SNARK'],
  },
}

const CODE_TO_CATALOG: Record<string, string> = {
  D0: 'all',
  D1: 'native',
  D2: 'books',
  D3: 'libgen',
  D4: 'zlib3',
  D5: 'arxiv',
  D7: 'iacr',
}

const text = (value: unknown): string => (value == null ? '' : String(value).trim())

const finite = (value: unknown, fallback = 0): number => {
  const n = Number(value)
  return Number.isFinite(n) ? n : fallback
}

function fail(code: FailCode, message: string): LibraryError {
  const err = new Error(message) as LibraryError
  err.code = code
  return err
}

function isAbort(err: unknown): boolean {
  return err instanceof DOMException && err.name === 'AbortError'
}

function timed(ms = REQUEST_TIMEOUT_MS): { signal: AbortSignal; done: () => void } {
  if (typeof AbortSignal !== 'undefined' && typeof AbortSignal.timeout === 'function') {
    return { signal: AbortSignal.timeout(ms), done: () => {} }
  }
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), ms)
  return { signal: controller.signal, done: () => clearTimeout(timer) }
}

function originCode(row: RawRow): string {
  const sid = row.source_id
  if (typeof sid === 'number') return 'D2'
  if (typeof sid === 'string') {
    if (sid.startsWith('libgenrs:') || sid.startsWith('libgen:')) return 'D3'
    if (sid.startsWith('zlib3:')) return 'D4'
    if (sid.startsWith('arxiv:')) return 'D5'
    if (sid.startsWith('iacr:')) return 'D7'
    if (/^\d+$/.test(sid)) return 'D2'
    if (sid.startsWith('md5:') || sid.startsWith('doi:') || sid.startsWith('scimag:') || sid.startsWith('scihub:')) return 'D1'
    return 'D1'
  }
  return 'D1'
}

function addLink(links: RecordLink[], label: string, hrefRaw: unknown, external: boolean): void {
  const href = text(hrefRaw)
  if (!href || !/^(https:\/\/|\/iacr\/)/.test(href)) return
  links.push({ label, href, external })
}

const BEFORE_LINE = 70
const AFTER_LINE = 110

const fromWord = (words: string) => words.slice(words.indexOf(' ') + 1)
const toWord = (words: string) => words.slice(0, words.lastIndexOf(' ') < 0 ? undefined : words.lastIndexOf(' '))

function lineOf(found: unknown): FoundLine | undefined {
  if (!found || typeof found !== 'object') return undefined
  const [before, hit, after] = ['before', 'hit', 'after'].map((name) => { const part = (found as Record<string, unknown>)[name]; return typeof part === 'string' ? part : '' })
  if (!hit.trim()) return undefined
  return {
    before: before.length > BEFORE_LINE ? `…${fromWord(before.slice(-BEFORE_LINE))}` : before,
    hit,
    after: after.length > AFTER_LINE ? `${toWord(after.slice(0, AFTER_LINE)).replace(/[\s,;:，；：]+$/, '')}…` : after,
  }
}

function mapRecord(row: RawRow, selectedCode: string, position: number): LibraryRecord {
  const origin = selectedCode === 'D0' ? originCode(row) : selectedCode
  const rawId = text(row.record_id) || text(row.md5) || text(row.source_id) || String(position)
  const key = `${selectedCode}:${position}:${rawId}`.replace(/\s+/g, '').slice(0, 190)
  const actions: Action[] = []

  const author = text(row.author)
  const doi = text(row.doi)
  const digest = text(row.md5)
  const btih = text(row.btih)
  const downloadId = text(row.download_id) || text(row.source_id)
  const name = text(row.name)
  const formatRaw = text(row.format)

  let hasDownload = false
  const hasFileAction = Boolean(name && digest && (btih || downloadId))
  if (hasFileAction) {
    actions.push({
      id: 'file',
      kind: 'queue',
      variant: 'primary',
      label: isConverted(formatRaw) ? `Download as ${arrivesAs(formatRaw).toUpperCase()}` : 'Download',
      mode: 'File',
      result: { mode: 'file', md5: digest, id: downloadId },
    })
    hasDownload = true
  }

  if (doi) {
    actions.push({
      id: 'open',
      kind: 'queue',
      variant: hasDownload ? 'ghost' : 'primary',
      label: 'Open-access copy',
      mode: 'Open file',
      result: { mode: 'open', doi },
    })
    hasDownload = true
  }

  if (doi && digest && row.scimag_match === true) {
    actions.push({
      id: 'alt',
      kind: 'queue',
      variant: 'secondary',
      label: 'Alternate copy',
      mode: 'Alternate',
      result: { mode: 'scimag', doi, md5: digest },
    })
  }

  const links: RecordLink[] = []
  const localUrl = text(row.local_url)
  if (localUrl) addLink(links, 'Open local file', localUrl, !localUrl.startsWith('/iacr/'))
  addLink(links, 'View record', row.url, true)
  addLink(links, 'Open file', row.pdf_url, true)
  if (typeof row.source_id === 'number' && row.source_id < 0) {
    links.push({ label: 'External copy', href: `https://www.gutenberg.org/ebooks/${-row.source_id}`, external: true })
  }

  const deep = selectedCode === DEEP_CODE
  if (deep) links.push({ label: SCRY_CREDIT, href: 'https://scry.io', external: true })

  let note: string | undefined
  if (Array.isArray(row.scimag) && row.scimag.length > 0) {
    note = row.scimag_match === true ? 'Alternate copy matched to this record.' : 'Alternate record available.'
  } else if (row.aa_scihub === true) {
    note = 'An alternate copy is listed in a linked index.'
  }

  const year = text(row.year)
  const language = languageName(text(row.lang) || text(row.language))
  const type = typeName(text(row.content_type))
  const batch = text(row.snapshot)
  const fileMapped = Boolean(row.has_file === true || hasFileAction || localUrl)
  const seederValue = Number(row.seeders)
  const seeders = Number.isFinite(seederValue) && seederValue >= 0 ? Math.floor(seederValue) : undefined

  return {
    key,
    source: origin,
    ...(deep && { deep: true as const, line: lineOf(row.line) }),
    sources: selectedCode === 'D0' ? [origin] : undefined,
    title: plainTitle(text(row.title)) || 'Untitled',
    authors: author ? [author] : [],
    year: year && year !== '0' ? year : undefined,
    language: language || undefined,
    format: formatRaw ? formatRaw.toUpperCase() : undefined,
    type: type || undefined,
    doi: doi || undefined,
    isbn: Array.isArray(row.isbns) ? row.isbns.map(text).join(' ') || undefined : undefined,
    size: finite(row.filesize ?? row.filesize_reported) || undefined,
    batch: batch || undefined,
    fileMapped,
    checksum: digest || undefined,
    seeders,
    note,
    actions,
    links,
  }
}

export const recordOfDeep = (row: RawRow) => mapRecord(row, DEEP_CODE, 0)
export const recordOfLocal = (row: RawRow) => mapRecord(row, 'D0', 0)

const PRIVATE_WORDING: Array<[RegExp, string]> = [
  [/\bSG[-\s]?0?1\b/gi, 'Remote'],
  [/\bSG\b/gi, 'Remote'],
  [/\bUK[-\s]?0?3\b/gi, 'library host'],
  [/\bUK\b/gi, 'library host'],
  [/\bswarmholler-worker\b/gi, 'remote worker'],
  [/\bsg_worker(?:\.py)?\b/gi, 'worker'],
  [/\bthis PC\b/gi, 'the library host'],
  [/\b(?:\d{1,3}\.){3}\d{1,3}\b/g, 'an address'],
]

export function publicWording(value: string): string {
  let text = value
  for (const [pattern, replacement] of PRIVATE_WORDING) text = text.replace(pattern, replacement)
  return text
}

const JOB_STATUSES = new Set<JobStatus>(['queued', 'preparing', 'downloading', 'verifying', 'converting', 'ready', 'failed', 'expired'])

function jobMode(value: unknown): JobMode {
  const mode = text(value).toLowerCase()
  if (mode === 'scimag') return 'Alternate'
  if (mode === 'open') return 'Open file'
  if (mode === 'zlive') return 'Source Z live'
  if (mode === 'manycopies') return 'Many Copies'
  if (mode === 'proquest') return 'ProQuest'
  return 'File'
}

function jobStatus(value: unknown): JobStatus {
  const raw = text(value).toLowerCase()
  const mapped = raw === 'resolving' ? 'preparing' : raw
  return JOB_STATUSES.has(mapped as JobStatus) ? (mapped as JobStatus) : 'failed'
}

function mapJob(raw: RawJob): Job {
  const status = jobStatus(raw.status)
  const total = Math.max(0, finite(raw.bytes_total))
  const loaded = Math.max(0, finite(raw.bytes_downloaded))
  const speedRaw = finite(raw.speed_bps)
  const etaRaw = raw.eta_seconds
  const expiresRaw = raw.expires_at
  const job: Job = {
    id: text(raw.id),
    title: text(raw.title) || 'Untitled record',
    mode: jobMode(raw.mode),
    status,
    total,
    loaded,
    speed: speedRaw > 0 ? speedRaw : undefined,
    eta_s: etaRaw == null ? undefined : Math.max(0, finite(etaRaw)),
    message: publicWording(text(raw.message)) || undefined,
    error: publicWording(text(raw.error)) || undefined,
    clears_at: expiresRaw == null || !Number.isFinite(Number(expiresRaw)) ? null : Math.round(Number(expiresRaw) * 1000),
    file_url: text(raw.file_url) || undefined,
    filename: text(raw.filename) || undefined,
    delivery_count: Math.max(0, finite(raw.delivery_count)),
  }
  return job
}

async function readJson(res: Response): Promise<unknown> {
  try {
    return await res.json()
  } catch {
    return null
  }
}

function errorMessage(data: unknown, fallback: string): string {
  const told = data && typeof data === 'object' ? (data as { error?: unknown }).error : undefined
  const words = told && typeof told === 'object' ? (told as { message?: unknown }).message : told
  return typeof words === 'string' ? publicWording(words) : fallback
}

type Deep = { rows: RawRow[]; notice?: Notice }

export function createLiveAdapter(): Adapter {
  const deepFound = createPageCache<RawRow[]>(DEEP_KEPT)
  const JOB_LIMIT = 14
  let jobCursor: number | null = null
  let entries = new Map<string, { job: Job; updatedAt: number }>()
  const jobActive = (job: Job) => job.status !== 'ready' && job.status !== 'failed' && job.status !== 'expired'

  async function fetchJobPage(since: number | null): Promise<{ raw: RawJob[]; cursor: number }> {
    const params = new URLSearchParams({ client: CLIENT_ID, limit: String(JOB_LIMIT) })
    if (since !== null) params.set('since', String(since))
    const t = timed()
    let res: Response
    let data: unknown
    try {
      res = await fetch('/api/jobs?' + params.toString(), {
        cache: 'no-store',
        credentials: 'same-origin',
        signal: t.signal,
        headers: { Accept: 'application/json', 'X-Swarmholler-Client': CLIENT_ID },
      })
      data = await readJson(res)
    } catch {
      throw fail('OFFLINE', 'The library service is offline.')
    } finally {
      t.done()
    }
    if (!res.ok) throw fail('OFFLINE', `Jobs unavailable (${res.status})`)
    const body = data && typeof data === 'object' ? (data as { jobs?: unknown; cursor?: unknown }) : {}
    const raw = Array.isArray(body.jobs) ? (body.jobs as RawJob[]) : []
    const highest = raw.reduce((m, job) => Math.max(m, finite(job.updated_at)), since ?? 0)
    return { raw, cursor: Math.max(highest, finite(body.cursor, since ?? 0)) }
  }

  function remember(raw: RawJob): void {
    const job = mapJob(raw)
    if (!job.id) return
    entries.set(job.id, { job, updatedAt: finite(raw.updated_at) })
  }

  function orderedJobs(): Job[] {
    return [...entries.values()]
      .sort((a, b) => (jobActive(a.job) ? 0 : 1) - (jobActive(b.job) ? 0 : 1) || b.updatedAt - a.updatedAt)
      .slice(0, JOB_LIMIT)
      .map((entry) => entry.job)
  }

  async function deeper({ q, title, author, signal }: SearchRequest): Promise<Deep> {
    const key = [q, title, author].join('\u0001').toLowerCase()
    const known = deepFound.get(key)
    if (known) return { rows: known }
    const limit = AbortSignal.timeout(DEEP_WAIT_MS)
    try {
      const res = await fetch('/archive', {
        method: 'POST',
        cache: 'no-store',
        credentials: 'same-origin',
        signal: signal ? AbortSignal.any([signal, limit]) : limit,
        headers: { 'Content-Type': 'application/json', Accept: 'application/json', ...csrfHeader() },
        body: JSON.stringify({ q, title, author }),
      })
      const data = await readJson(res)
      if (!res.ok || !Array.isArray(data)) return { rows: [], notice: { text: errorMessage(data, DEEP_SILENT), closed: DEEP_CLOSED.includes(res.status) } }
      deepFound.set(key, data as RawRow[])
      return { rows: data as RawRow[] }
    } catch (err) {
      if (signal?.aborted) throw err
      return { rows: [], notice: { text: DEEP_SILENT, closed: false } }
    }
  }

  return {
    async sources(): Promise<{ sources: Source[]; can_deepen: boolean }> {
      const t = timed()
      let keys: unknown
      try {
        const res = await fetch('/catalogs', { cache: 'no-store', credentials: 'same-origin', signal: t.signal, headers: { Accept: 'application/json' } })
        if (!res.ok) throw fail('OFFLINE', `Could not load sources (${res.status}).`)
        keys = await readJson(res)
      } catch (err) {
        if ((err as LibraryError)?.code === 'OFFLINE') throw err
        throw fail('OFFLINE', 'The library service is offline.')
      } finally {
        t.done()
      }
      if (!Array.isArray(keys)) throw fail('OFFLINE', 'The library service returned no source list.')

      const seen = new Set<string>()
      const sources: Source[] = []
      for (const key of keys) {
        if (typeof key !== 'string') continue
        const def = SOURCE_DEFS[key]
        if (!def || seen.has(def.code)) continue
        seen.add(def.code)
        const { optional, ...rest } = def
        sources.push({ ...rest, ...(optional && { optional }) })
      }
      if (!sources.length) throw fail('OFFLINE', 'No source is enabled.')
      return { sources, can_deepen: keys.includes(DEEP_CATALOG) }
    },

    async suggest(req) {
      const params = new URLSearchParams({ catalog: CODE_TO_CATALOG[req.source] ?? 'all', q: req.q, title: req.title, author: req.author })
      try {
        const res = await fetch('/api/suggest?' + params.toString(), { cache: 'no-store', credentials: 'same-origin', signal: req.signal, headers: { Accept: 'application/json' } })
        if (!res.ok) return null
        const data = (await res.json()) as { suggestion?: Record<string, unknown> | null }
        const s = data?.suggestion
        if (!s || typeof s.text !== 'string' || !s.text.trim()) return null
        return { q: String(s.q ?? ''), title: String(s.title ?? ''), author: String(s.author ?? ''), text: s.text.trim() }
      } catch {
        return null
      }
    },

    async search(req: SearchRequest): Promise<SearchResult> {
      const started = performance.now()
      const catalog = CODE_TO_CATALOG[req.source] ?? 'all'
      const page = Math.max(1, Math.floor(req.page || 1))
      const start = (page - 1) * PAGE_SIZE
      const found = page === 1 || !req.deep ? null : await deeper(req)
      const offset = Math.max(0, start - (found?.rows.length ?? 0))
      const asked = found ?? (req.deep ? deeper(req) : { rows: [] })
      const params = new URLSearchParams({
        catalog,
        offset: String(offset),
        q: req.q,
        title: req.title,
        author: req.author,
      })
      let res: Response
      try {
        res = await fetch('/search?' + params.toString(), {
          cache: 'no-store',
          credentials: 'same-origin',
          signal: req.signal,
          headers: { Accept: 'application/json' },
        })
      } catch (err) {
        if (isAbort(err)) throw err
        throw fail('OFFLINE', 'The library service is offline.')
      }
      if (!res.ok) {
        const data = await readJson(res)
        const err = fail('SEARCH_FAILED', errorMessage(data, `Search failed (${res.status})`))
        err.status = res.status
        throw err
      }
      const data = await res.json() as unknown
      const rows = Array.isArray(data) ? (data as RawRow[]) : []
      const { rows: extra, notice }: Deep = await asked
      const shown = [
        ...extra.slice(start).map((row, i) => mapRecord(row, DEEP_CODE, start + i)),
        ...rows.map((row, i) => mapRecord(row, req.source, offset + i)),
      ]
      return {
        page,
        page_size: PAGE_SIZE,
        has_more: shown.length > PAGE_SIZE,
        ...(notice && { notice }),
        took_ms: Math.round(performance.now() - started),
        items: shown.slice(0, PAGE_SIZE),
        ahead: shown.slice(PAGE_SIZE, PAGE_SIZE * 2),
      }
    },

    async queue(record: LibraryRecord, action: Action, details): Promise<QueueResult> {
      if (!action.result) {
        throw fail('QUEUE_FAILED', 'This action is no longer available. Run the search again.')
      }
      const body: Record<string, unknown> = {
        ...action.result,
        title: record.title,
        authors: record.authors.join('; '),
        client: CLIENT_ID,
        ...(details && { details }),
      }
      let res: Response
      try {
        res = await fetch('/api/jobs', {
          method: 'POST',
          cache: 'no-store',
          credentials: 'same-origin',
          headers: {
            'Content-Type': 'application/json',
            Accept: 'application/json',
            'X-Swarmholler-Client': CLIENT_ID,
            ...csrfHeader(),
          },
          body: JSON.stringify(body),
        })
      } catch {
        throw fail('OFFLINE', 'The library service is offline.')
      }
      const data = await readJson(res)
      if (!res.ok) {
        throw fail('QUEUE_FAILED', errorMessage(data, `Could not queue the download (${res.status})`))
      }
      const job = data && typeof data === 'object' ? (data as { job?: RawJob }).job : undefined
      if (!job || typeof job.id !== 'string') {
        throw fail('QUEUE_FAILED', 'The library service did not return a job.')
      }
      const already = job.status === 'ready' && job.available !== false
      const file = already ? text(job.file_url) : ''
      return { job_id: job.id, already, ...(file && { file_url: file }) }
    },

    async jobs(options?: { full?: boolean }): Promise<{ jobs: Job[] }> {
      const full = options?.full === true || jobCursor === null
      const page = await fetchJobPage(full ? null : jobCursor)
      let cursor = page.cursor
      if (full) {
        entries = new Map()
        for (const raw of page.raw) remember(raw)
      } else {
        for (const raw of page.raw) remember(raw)
        if (page.raw.length >= JOB_LIMIT) {
          const all = await fetchJobPage(null)
          entries = new Map()
          for (const raw of all.raw) remember(raw)
          cursor = all.cursor
        }
      }
      jobCursor = cursor
      if (entries.size > 200) {
        const keep = [...entries.entries()]
          .sort((a, b) => (jobActive(a[1].job) ? 0 : 1) - (jobActive(b[1].job) ? 0 : 1) || b[1].updatedAt - a[1].updatedAt)
          .slice(0, 200)
        entries = new Map(keep)
      }
      return { jobs: orderedJobs() }
    },

    async clearJobs(ids: string[]): Promise<ClearResult> {
      const params = new URLSearchParams({ client: CLIENT_ID, ids: ids.join(',') })
      const t = timed()
      let res: Response
      let data: unknown
      try {
        res = await fetch('/api/jobs?' + params.toString(), {
          method: 'DELETE',
          cache: 'no-store',
          credentials: 'same-origin',
          signal: t.signal,
          headers: { Accept: 'application/json', 'X-Swarmholler-Client': CLIENT_ID, ...csrfHeader() },
        })
        data = await readJson(res)
      } catch {
        throw fail('OFFLINE', 'The library service is offline.')
      } finally {
        t.done()
      }
      if (!res.ok) throw fail('QUEUE_FAILED', errorMessage(data, `Could not clear Downloads (${res.status})`))
      for (const id of ids) entries.delete(id)
      jobCursor = null
      const out = data && typeof data === 'object' ? (data as Record<string, unknown>) : {}
      return { cleared: finite(out.cleared), remaining: finite(out.remaining), files_removed: finite(out.files_removed) }
    },

    async cancelJob(id: string): Promise<void> {
      if (!/^[0-9a-f]{32}$/.test(id)) throw fail('QUEUE_FAILED', 'This transfer cannot be cancelled.')
      const t = timed()
      let res: Response
      let data: unknown
      try {
        res = await fetch(`/api/jobs/${id}?client=${encodeURIComponent(CLIENT_ID)}`, {
          method: 'DELETE',
          cache: 'no-store',
          credentials: 'same-origin',
          signal: t.signal,
          headers: { Accept: 'application/json', 'X-Swarmholler-Client': CLIENT_ID, ...csrfHeader() },
        })
        data = await readJson(res)
      } catch {
        throw fail('OFFLINE', 'The library service is offline.')
      } finally {
        t.done()
      }
      if (!res.ok) throw fail('QUEUE_FAILED', errorMessage(data, `Could not cancel the transfer (${res.status})`))
      jobCursor = null
    },
  }
}

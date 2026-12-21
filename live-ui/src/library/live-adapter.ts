/**
 * Live adapter — private build only.
 *
 * Wires the finished Liquid Glass screen to the existing Swarmholler service:
 *   sources() → GET /catalogs + GET /api/info
 *   search()  → GET /search (local) or POST /archive (remote)
 *   queue()   → POST /api/jobs
 *   jobs()    → GET /api/jobs?client=…&limit=14[&since=<cursor>] (8 s timeout; retention comes from
 *               sources()). Changed jobs are merged by id; a full listing (no since) replaces the
 *               merge when asked, after Clear, on tab return, and periodically.
 *   clearJobs(ids) → DELETE /api/jobs?client=…&ids=a,b,c
 *   cancelJob(id)  → DELETE /api/jobs/<id>?client=…
 *
 * Public labels stay anonymous (All local, D1–D7); anything the underlying
 * rows carry is mapped into the neutral LibraryRecord shape before rendering.
 */
import { T } from './copy.ts'
import type {
  Action,
  Adapter,
  ClearResult,
  FailCode,
  Job,
  JobMode,
  JobStatus,
  LibraryError,
  LibraryRecord,
  LiveAdmin,
  LiveBook,
  LiveError,
  LiveErrorCode,
  LiveNotice,
  LiveRow,
  LiveSearchResult,
  LiveStatus,
  QueueResult,
  RecordLink,
  RemoteOptions,
  SearchRequest,
  SearchResult,
  Source,
} from './types'

const PAGE_SIZE = 40
const REMOTE_LIMIT = 60
const REQUEST_TIMEOUT_MS = 8000
const CLIENT_KEY = 'swarmholler.client'
const LEGACY_FORMATS = new Set(['lit', 'mobi', 'azw', 'azw3', 'fb2', 'fb2.zip'])
const ZLIB_ID = /^[0-9]+:[A-Za-z0-9]+$/
const LIVE_TIMEOUT_MS = 30000
const LIVE_ADMIN_TIMEOUT_MS = 12000

type RawRow = Record<string, unknown>
type RawJob = Record<string, unknown>
type QueuePayload =
  | { mode: 'file'; md5: string; id: string }
  | { mode: 'open'; doi: string }
  | { mode: 'scimag'; doi: string; md5: string }

/* ------------------------------------------------------------------ sources */

type SourceDef = Omit<Source, 'optional'> & { optional?: boolean }

const SOURCE_DEFS: Record<string, SourceDef> = {
  all: {
    code: 'D0',
    label: 'All local',
    kind: 'aggregate',
    queryLabel: 'Title, author or identifier',
    placeholder: 'Title, author, DOI, ISBN or MD5',
    description: 'Runs one query across every enabled local index and groups identical records.',
    examples: ['Ursula Le Guin', 'Elliptic curves', 'Zero knowledge'],
  },
  native: {
    code: 'D1',
    label: 'D1',
    kind: 'local',
    queryLabel: 'Title, author, DOI, ISBN or MD5',
    description: 'Searches local index D1 only.',
    examples: ['Cryptography', 'Quantum optics'],
  },
  books: {
    code: 'D2',
    label: 'D2',
    kind: 'local',
    queryLabel: 'Title, author or MD5',
    description: 'Searches local index D2 only.',
    examples: ['Ursula Le Guin', 'Elliptic curves', 'Invisible cities'],
  },
  libgen: {
    code: 'D3',
    label: 'D3',
    kind: 'local',
    queryLabel: 'Title, author or MD5',
    description: 'Searches local index D3 only.',
    examples: ['Linear algebra', 'Dostoevsky'],
  },
  zlib3: {
    code: 'D4',
    label: 'D4',
    kind: 'local',
    queryLabel: 'Title, author or MD5',
    description: 'Searches local index D4 only.',
    examples: ['Topology', 'Ursula Le Guin'],
  },
  arxiv: {
    code: 'D5',
    label: 'D5',
    kind: 'local',
    queryLabel: 'Title, author or ID',
    description: 'Searches local index D5 only.',
    examples: ['Attention is all you need', 'Quantum gravity', 'Graph isomorphism'],
  },
  archive: {
    code: 'D6',
    label: 'D6 · Remote',
    kind: 'remote',
    queryLabel: 'Title, author, DOI, ISBN or MD5',
    placeholder: 'Search remote lookup',
    description: 'Runs a remote lookup only when you press Search. Query terms leave the library host and may use account credits.',
    examples: [],
  },
  iacr: {
    code: 'D7',
    label: 'D7',
    kind: 'local',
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

const COLLECTION_OPTIONS = [
  { label: 'All collections', value: 'all' },
  { label: 'Files', value: 'files' },
  { label: 'Journal articles', value: 'journals' },
  { label: 'Bibliographic records', value: 'metadata' },
] as const

const FORMAT_OPTIONS = [
  { label: 'All formats', value: '' },
  { label: 'Nonfiction', value: 'book_nonfiction' },
  { label: 'Fiction', value: 'book_fiction' },
  { label: 'Magazines', value: 'magazine' },
  { label: 'Standards', value: 'standards_document' },
  { label: 'Comics', value: 'book_comic' },
  { label: 'Musical scores', value: 'musical_score' },
  { label: 'Journal articles', value: 'journal_article' },
] as const

const COLLECTION_VALUES = new Map<string, string>(COLLECTION_OPTIONS.map((o) => [o.label, o.value]))
const FORMAT_VALUES = new Map<string, string>(FORMAT_OPTIONS.map((o) => [o.label, o.value]))

const REMOTE_OPTIONS: RemoteOptions = {
  collection: COLLECTION_OPTIONS.map((o) => o.label),
  format: FORMAT_OPTIONS.map((o) => o.label),
}

/* --------------------------------------------------------------- text helpers */

const text = (value: unknown): string => (value == null ? '' : String(value).trim())

const finite = (value: unknown, fallback = 0): number => {
  const n = Number(value)
  return Number.isFinite(n) ? n : fallback
}

function compactTitle(raw: unknown): string {
  return (
    String(raw ?? 'Untitled')
      .replace(/<br\s*\/?>/gi, ' ')
      .replace(/<\/?(?:sub|sup|i|b|em|strong|italic)\s*\/?>/gi, '')
      .replace(/\s+/g, ' ')
      .trim() || 'Untitled'
  )
}

function fail(code: FailCode, message: string): LibraryError {
  const err = new Error(message) as LibraryError
  err.code = code
  return err
}

function isAbort(err: unknown): boolean {
  return err instanceof DOMException && err.name === 'AbortError'
}

/** A per-request timeout signal; `done()` releases the fallback timer once the body has been read. */
function timed(ms = REQUEST_TIMEOUT_MS): { signal: AbortSignal; done: () => void } {
  if (typeof AbortSignal !== 'undefined' && typeof AbortSignal.timeout === 'function') {
    return { signal: AbortSignal.timeout(ms), done: () => {} }
  }
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), ms)
  return { signal: controller.signal, done: () => clearTimeout(timer) }
}

/* ------------------------------------------------------------------- client id */

let memoryClientId: string | null = null

function newClientId(): string {
  const bytes = new Uint8Array(16)
  if (typeof crypto !== 'undefined' && typeof crypto.getRandomValues === 'function') {
    crypto.getRandomValues(bytes)
  } else {
    for (let i = 0; i < bytes.length; i++) bytes[i] = Math.floor(Math.random() * 256)
  }
  return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')
}

function getClientId(): string {
  try {
    let id = localStorage.getItem(CLIENT_KEY)
    if (!id || !/^[a-f0-9]{32}$/.test(id)) {
      id = newClientId()
      localStorage.setItem(CLIENT_KEY, id)
    }
    return id
  } catch {
    if (!memoryClientId) memoryClientId = newClientId()
    return memoryClientId
  }
}

const CLIENT_ID = getClientId()

/* ------------------------------------------------------------ record mapping */

const actionPayloads = new Map<string, QueuePayload>()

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

function mapRecord(row: RawRow, selectedCode: string, position: number, remote: boolean): LibraryRecord {
  const origin = remote ? 'D6' : selectedCode === 'D0' ? originCode(row) : selectedCode
  const rawId = text(row.record_id) || text(row.md5) || text(row.source_id) || String(position)
  const key = `${selectedCode}:${position}:${rawId}`.replace(/\s+/g, '').slice(0, 190)
  const actions: Action[] = []
  const register = (action: Action, payload: QueuePayload): void => {
    actionPayloads.set(`${key}|${action.id}`, payload)
    actions.push(action)
  }

  const author = text(row.author)
  const doi = text(row.doi)
  const digest = text(row.md5)
  const btih = text(row.btih)
  const downloadId = text(row.download_id) || text(row.source_id)
  const name = text(row.name)
  const formatRaw = text(row.format)
  const legacy = LEGACY_FORMATS.has(formatRaw.toLowerCase())

  let hasDownload = false
  const hasFileAction = Boolean(name && digest && (btih || downloadId))
  if (hasFileAction) {
    register(
      {
        id: 'file',
        kind: 'queue',
        variant: 'primary',
        label: legacy ? 'Download as EPUB' : 'Download item',
        mode: 'File',
      },
      { mode: 'file', md5: digest, id: downloadId },
    )
    hasDownload = true
  }

  if (doi) {
    register(
      {
        id: 'open',
        kind: 'queue',
        variant: hasDownload ? 'ghost' : 'primary',
        label: 'Open-access copy',
        mode: 'Open file',
      },
      { mode: 'open', doi },
    )
    hasDownload = true
  }

  if (doi && digest && row.scimag_match === true) {
    register(
      {
        id: 'alt',
        kind: 'queue',
        variant: 'secondary',
        label: 'Alternate copy',
        mode: 'Alternate',
      },
      { mode: 'scimag', doi, md5: digest },
    )
  }

  const links: RecordLink[] = []
  const localUrl = text(row.local_url)
  if (localUrl) addLink(links, 'Open local file', localUrl, !localUrl.startsWith('/iacr/'))
  addLink(links, 'View record', row.url, true)
  addLink(links, 'Open file', row.pdf_url, true)
  if (typeof row.source_id === 'number' && row.source_id < 0) {
    links.push({ label: 'External copy', href: `https://www.gutenberg.org/ebooks/${-row.source_id}`, external: true })
  }

  let note: string | undefined
  if (Array.isArray(row.scimag) && row.scimag.length > 0) {
    note = row.scimag_match === true ? 'Alternate copy matched to this record.' : 'Alternate record available.'
  } else if (row.aa_scihub === true) {
    note = 'An alternate copy is listed in a linked index.'
  }

  const year = text(row.year)
  const language = text(row.lang) || text(row.language)
  const type = text(row.content_type).replace(/_/g, ' ')
  const batch = text(row.snapshot)
  const fileMapped = Boolean(row.has_file === true || hasFileAction || localUrl)
  const seederValue = Number(row.seeders)
  const seeders = Number.isFinite(seederValue) && seederValue >= 0 ? Math.floor(seederValue) : undefined

  return {
    key,
    source: origin,
    sources: selectedCode === 'D0' ? [origin] : undefined,
    title: compactTitle(row.title),
    authors: author ? [author] : [],
    year: year && year !== '0' ? year : undefined,
    language: language || undefined,
    format: formatRaw ? formatRaw.toUpperCase() : undefined,
    type: type || undefined,
    batch: batch || undefined,
    fileMapped,
    seeders,
    checksum: digest || undefined,
    note,
    actions,
    links,
  }
}

/* ------------------------------------------------------------- job mapping */

/**
 * The service and its download worker sometimes put endpoint, region or infrastructure names into
 * job text. Readers see none of that: those words are replaced with neutral descriptions before
 * anything reaches the page. Order matters: the specific codes are replaced before bare SG / UK.
 */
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

/** Neutral, location-free wording for text that originated outside the page. */
export function publicWording(value: string): string {
  let text = value
  for (const [pattern, replacement] of PRIVATE_WORDING) text = text.replace(pattern, replacement)
  return text
}

const JOB_STATUSES = new Set<JobStatus>(['queued', 'preparing', 'downloading', 'verifying', 'converting', 'ready', 'failed', 'expired'])

function jobMode(value: unknown): JobMode {
  const mode = text(value).toLowerCase()
  if (mode === 'scimag') return 'Alternate'
  if (mode === 'zlive' || mode === 'z-library live' || mode === 'z-library') return 'Z-Library live'
  if (mode === 'open') return 'Open file'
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
    intermediate_bytes: Math.max(0, finite(raw.intermediate_bytes)),
    intermediate_cleared: raw.intermediate_cleared === true,
  }
  return job
}

/* ---------------------------------------------------------------- fetch helpers */

async function readJson(res: Response): Promise<unknown> {
  try {
    return await res.json()
  } catch {
    return null
  }
}

function errorMessage(data: unknown, fallback: string): string {
  if (data && typeof data === 'object' && typeof (data as { error?: unknown }).error === 'string') {
    return publicWording((data as { error: string }).error)
  }
  return fallback
}

function liveError(code: LiveErrorCode, status: number | undefined, retryAfter: number | undefined): LiveError {
  const err = new Error(liveMemberMessage(code)) as LiveError
  err.liveCode = code
  err.status = status
  err.retryAfter = retryAfter
  return err
}

function liveMemberMessage(code: LiveErrorCode): string {
  switch (code) {
    case 'disabled': return T.live.off
    case 'signed_out': return T.live.signedOut
    case 'not_installed': return T.live.unavailable
    case 'network': return T.live.network
    case 'rate_limited': return T.live.rateLimited
    case 'circuit_open': return T.live.circuit
    case 'timeout': return T.live.timeout
    case 'busy': return T.live.busy
    case 'quota_exhausted': return T.live.quotaOut
    default: return T.live.unavailable
  }
}

function liveCodeFrom(value: unknown, status: number): LiveErrorCode {
  const code = value && typeof value === 'object' && typeof (value as { error?: unknown }).error === 'object'
    ? (value as { error: { code?: unknown } }).error.code
    : value && typeof value === 'object' ? (value as { code?: unknown }).code : undefined
  const candidate = typeof code === 'string' ? code as LiveErrorCode : null
  if (candidate) return candidate
  if (status === 403) return 'disabled'
  if (status === 429) return 'rate_limited'
  if (status === 503) return 'unavailable' as LiveErrorCode
  return 'upstream'
}

function numberOrNull(value: unknown): number | null {
  const n = Number(value)
  return Number.isFinite(n) ? n : null
}

function normaliseLiveBook(value: unknown): LiveBook | null {
  if (!value || typeof value !== 'object') return null
  const raw = value as RawRow
  const id = text(raw.id)
  const title = compactTitle(raw.title)
  if (!ZLIB_ID.test(id) || !title) return null
  const authorsRaw = raw.authors
  const authors = Array.isArray(authorsRaw) ? authorsRaw.map(text).filter(Boolean) : text(authorsRaw) ? [text(authorsRaw)] : []
  const yearNum = numberOrNull(raw.year)
  const size = numberOrNull(raw.size_bytes ?? raw.size)
  const isbns = Array.isArray(raw.isbns) ? raw.isbns.map(text).filter(Boolean) : text(raw.isbn) ? [text(raw.isbn)] : []
  return {
    id,
    title,
    authors,
    publisher: text(raw.publisher) || null,
    year: yearNum == null ? null : Math.trunc(yearNum),
    language: text(raw.language ?? raw.lang) || null,
    extension: text(raw.extension ?? raw.ext ?? raw.format).replace(/^\\./, '').toUpperCase() || null,
    size_bytes: size,
    size_text: text(raw.size_text) || (size == null ? null : `${(size / 1048576).toFixed(1)} MB`),
    rating: numberOrNull(raw.rating),
    isbns,
    first_seen: text(raw.first_seen) || undefined,
    last_seen: text(raw.last_seen) || undefined,
  }
}

function normaliseLiveRow(value: unknown): LiveRow | null {
  if (!value || typeof value !== 'object') return null
  const raw = value as RawRow
  const book = normaliseLiveBook(raw)
  if (!book) return null
  const localRaw = raw.local && typeof raw.local === 'object' ? raw.local as RawRow : {}
  const localState = ['verified', 'catalogue', 'possible', 'none'].includes(text(localRaw.state)) ? text(localRaw.state) as LiveRow['local']['state'] : 'none'
  return { ...book, local: { state: localState, md5: text(localRaw.md5) || null, source_id: text(localRaw.source_id) || null, job_id: text(localRaw.job_id) || null } }
}

export function mapLiveRow(row: LiveRow): LibraryRecord {
  const format = row.extension || undefined
  const localAction = row.local.state === 'verified' && row.local.source_id && row.local.md5
    ? { id: 'local', kind: 'queue' as const, variant: 'secondary' as const, label: T.live.openLocal, mode: 'File' as const }
    : undefined
  if (localAction) {
    actionPayloads.set(`live:${row.id}|${localAction.id}`, { mode: 'file', md5: row.local.md5!, id: row.local.source_id! })
  }
  return {
    key: `live:${row.id}`,
    source: 'LIVE',
    title: row.title,
    authors: row.authors,
    year: row.year == null ? undefined : String(row.year),
    language: row.language || undefined,
    format,
    fileMapped: row.local.state === 'verified',
    checksum: row.local.md5 || undefined,
    actions: localAction ? [localAction] : [],
    links: [],
    live: row,
  }
}

function liveFetchOptions(signal?: AbortSignal): RequestInit {
  return { cache: 'no-store', credentials: 'same-origin', signal, headers: { Accept: 'application/json', 'X-Swarmholler-Client': CLIENT_ID } }
}

async function liveJson(path: string, init?: RequestInit, timeout = LIVE_TIMEOUT_MS): Promise<{ response: Response; data: unknown }> {
  const t = timed(timeout)
  const signal = init?.signal ?? t.signal
  try {
    const base = liveFetchOptions(signal)
    // Settings calls (and the status call that decides whether to show the settings link) carry
    // X-Swarmholler-Admin. The service honours it only from a browser on the library host itself,
    // and the Library of Babel server's forwarder does not pass it on, so forwarded members never get admin.
    const adminHeader: Record<string, string> = path.startsWith('/api/admin/live') || path.startsWith('/api/live/status') ? { 'X-Swarmholler-Admin': '1' } : {}
    const response = await fetch(path, { ...base, ...init, signal, headers: { ...(base.headers as Record<string, string>), ...adminHeader, ...((init?.headers as Record<string, string> | undefined) ?? {}) } })
    const data = await readJson(response)
    return { response, data }
  } catch (err) {
    if (isAbort(err)) throw liveError('timeout', undefined, undefined)
    throw liveError('network', undefined, undefined)
  } finally {
    t.done()
  }
}

async function liveRequest(path: string, init?: RequestInit, timeout = LIVE_TIMEOUT_MS): Promise<unknown> {
  const { response, data } = await liveJson(path, init, timeout)
  if (!response.ok) {
    const retryAfter = Number(response.headers.get('Retry-After'))
    throw liveError(liveCodeFrom(data, response.status), response.status, Number.isFinite(retryAfter) ? retryAfter : undefined)
  }
  return data
}

function liveSearchBody(data: unknown, requestedPage: number): LiveSearchResult {
  const body = data && typeof data === 'object' ? data as RawRow : {}
  const rowsRaw = Array.isArray(body.rows) ? body.rows : []
  const rows = rowsRaw.map(normaliseLiveRow).filter((v): v is LiveRow => v !== null)
  const state = ['fresh', 'cached', 'stale'].includes(text(body.state)) ? text(body.state) as LiveSearchResult['state'] : 'fresh'
  return { state, cached_at: text(body.cached_at) || null, page: Math.max(1, Math.trunc(numberOrNull(body.page) ?? requestedPage)), total_pages: Math.max(1, Math.trunc(numberOrNull(body.total_pages) ?? 1)), rows, notice: (text(body.notice) || null) as LiveNotice }
}
function normaliseLiveAdmin(value: unknown): LiveAdmin {
  const raw = value && typeof value === 'object' ? value as RawRow : {}
  const quota = raw.quota && typeof raw.quota === 'object' ? raw.quota as RawRow : {}
  const cache = raw.cache && typeof raw.cache === 'object' ? raw.cache as RawRow : {}
  const doctor = raw.last_doctor && typeof raw.last_doctor === 'object' ? raw.last_doctor as RawRow : null
  const circuit = raw.circuit && typeof raw.circuit === 'object' ? raw.circuit as RawRow : {}
  const events = Array.isArray(raw.events) ? raw.events.filter((event): event is RawRow => Boolean(event && typeof event === 'object')).map((event) => ({ at: text(event.at), operation: text(event.operation), outcome: text(event.outcome), duration_ms: numberOrNull(event.duration_ms) ?? undefined, result_count: numberOrNull(event.result_count) ?? undefined })) : []
  return {
    search_enabled: raw.search_enabled === true,
    downloads_enabled: raw.downloads_enabled === true,
    auto_fallback: raw.auto_fallback === true,
    per_client_daily_downloads: Math.max(0, Math.trunc(numberOrNull(raw.per_client_daily_downloads) ?? 5)),
    version: text(raw.version) || null,
    binary_found: raw.binary_found === true,
    signed_in: raw.signed_in === true,
    last_doctor: doctor ? { working_domains: numberOrNull(doctor.working_domains), checked_at: text(doctor.checked_at) || null } : null,
    quota: { known: quota.known === true, remaining: numberOrNull(quota.remaining), limit: numberOrNull(quota.limit) },
    cache: { books: Math.max(0, Math.trunc(numberOrNull(cache.books) ?? 0)), queries: Math.max(0, Math.trunc(numberOrNull(cache.queries) ?? 0)), size_bytes: Math.max(0, Math.trunc(numberOrNull(cache.size_bytes) ?? 0)), oldest: text(cache.oldest) || null, newest: text(cache.newest) || null },
    circuit: { open: circuit.open === true, until: text(circuit.until) || null },
    events,
  }
}

export function createLiveAdapter(): Adapter {
  let retentionHours = 24
  let liveRows = new Map<string, LiveRow>()
  let lastLiveStatus: LiveStatus | null = null
  // No per-id workaround for jobs deduplicated to another browser's entry: JobManager.submit
  // subscribes this client to the existing job (job_clients), so GET /api/jobs lists it.
  //
  // Incremental polling: GET /api/jobs?…&since=<cursor> answers {jobs, cursor} with only the jobs
  // whose updated_at is newer than <cursor>. Changed jobs are merged into `entries` by id; the list
  // is rebuilt from the merge in the service's own order (active first, then newest updated_at).
  // A cursor only ever tells us what changed, not what was deleted, so a full listing (no `since`)
  // replaces the merge whenever the caller asks for one, when a page comes back at the limit, and
  // after Clear.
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

  return {
    async liveStatus(): Promise<LiveStatus> {
      const data = await liveRequest('/api/live/status', undefined, LIVE_ADMIN_TIMEOUT_MS)
      const raw = data && typeof data === 'object' ? data as RawRow : {}
      const status: LiveStatus = {
        search_enabled: raw.search_enabled === true,
        downloads_enabled: raw.downloads_enabled === true,
        available: ['ready', 'off', 'signed_out', 'unavailable', 'busy'].includes(text(raw.available)) ? text(raw.available) as LiveStatus['available'] : 'unavailable',
        quota: ['available', 'exhausted', 'unknown'].includes(text(raw.quota)) ? text(raw.quota) as LiveStatus['quota'] : 'unknown',
        admin: raw.admin === true,
      }
      lastLiveStatus = status
      return status
    },

    async liveSearch(req: { q: string; page: number; refresh?: boolean; signal?: AbortSignal }): Promise<LiveSearchResult> {
      const params = new URLSearchParams({ q: req.q, page: String(Math.max(1, req.page)) })
      if (req.refresh) params.set('refresh', '1')
      const data = await liveRequest('/api/live/search?' + params.toString(), { signal: req.signal }, LIVE_TIMEOUT_MS)
      const result = liveSearchBody(data, req.page)
      for (const row of result.rows) liveRows.set(row.id, row)
      return result
    },

    async liveBook(id: string): Promise<LiveRow> {
      if (!ZLIB_ID.test(id)) throw liveError('upstream', 400, undefined)
      const cached = liveRows.get(id)
      if (cached) return cached
      const data = await liveRequest('/api/live/book?id=' + encodeURIComponent(id), undefined, LIVE_ADMIN_TIMEOUT_MS)
      const row = normaliseLiveRow(data)
      if (!row) throw liveError('bad_output', 200, undefined)
      liveRows.set(row.id, row)
      return row
    },

    async queueLive(row: LiveRow): Promise<QueueResult> {
      if (!ZLIB_ID.test(row.id)) throw liveError('upstream', 400, undefined)
      const body = { mode: 'zlive', id: row.id, confirm: true, client: CLIENT_ID }
      const { response, data } = await liveJson('/api/jobs', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Accept: 'application/json', 'X-Swarmholler-Client': CLIENT_ID },
        body: JSON.stringify(body),
      }, LIVE_TIMEOUT_MS)
      if (!response.ok) {
        const retryAfter = Number(response.headers.get('Retry-After'))
        throw liveError(liveCodeFrom(data, response.status), response.status, Number.isFinite(retryAfter) ? retryAfter : undefined)
      }
      const raw = data && typeof data === 'object' ? data as RawRow : {}
      const job = raw.job && typeof raw.job === 'object' ? raw.job as RawRow : raw
      if (!text(job.id)) throw liveError('bad_output', response.status, undefined)
      return { job_id: text(job.id), already: raw.reused === true || (text(job.status) === 'ready' && job.available !== false) }
    },

    async queueLocal(row: LiveRow): Promise<QueueResult> {
      if (!row.local.source_id || !row.local.md5) throw fail('QUEUE_FAILED', 'This local copy is no longer available. Run the search again.')
      const key = `live:${row.id}`
      return this.queue({ ...mapLiveRow(row), key }, { id: 'local', kind: 'queue', variant: 'secondary', label: T.live.openLocal, mode: 'File' })
    },

    async adminLive(): Promise<LiveAdmin> {
      const data = await liveRequest('/api/admin/live', undefined, LIVE_ADMIN_TIMEOUT_MS)
      return normaliseLiveAdmin(data)
    },

    async updateLiveSettings(settings): Promise<LiveAdmin> {
      const data = await liveRequest('/api/admin/live', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(settings) }, LIVE_ADMIN_TIMEOUT_MS)
      return normaliseLiveAdmin(data)
    },

    async checkLive(): Promise<LiveAdmin> {
      const data = await liveRequest('/api/admin/live/check', { method: 'POST' }, LIVE_ADMIN_TIMEOUT_MS)
      return normaliseLiveAdmin(data)
    },

    async clearLiveCache(): Promise<LiveAdmin> {
      const data = await liveRequest('/api/admin/live/clear-cache', { method: 'POST' }, LIVE_ADMIN_TIMEOUT_MS)
      return normaliseLiveAdmin(data)
    },

    async sources(): Promise<{ sources: Source[]; remote_options: RemoteOptions; retention_hours: number }> {
      // /api/info is read here once at load; jobs() does not refetch it on every poll.
      const t = timed()
      let catalogRes: Response
      let infoRes: Response | null = null
      let keys: unknown
      try {
        ;[catalogRes, infoRes] = await Promise.all([
          fetch('/catalogs', { cache: 'no-store', credentials: 'same-origin', signal: t.signal, headers: { Accept: 'application/json' } }),
          fetch('/api/info', { cache: 'no-store', credentials: 'same-origin', signal: t.signal, headers: { Accept: 'application/json' } }).catch(() => null),
        ])
        if (!catalogRes.ok) throw fail('OFFLINE', `Could not load sources (${catalogRes.status}).`)
        keys = await readJson(catalogRes)
        if (infoRes && infoRes.ok) {
          const info = await readJson(infoRes)
          if (info && typeof info === 'object' && typeof (info as { keep_hours?: unknown }).keep_hours === 'number') {
            retentionHours = (info as { keep_hours: number }).keep_hours
          }
        }
      } catch (err) {
        if (err && typeof err === 'object' && (err as LibraryError).code === 'OFFLINE') throw err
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
        sources.push(optional ? { ...rest, optional: true } : rest)
      }
      if (!sources.length) throw fail('OFFLINE', 'No source is enabled.')
      return { sources, remote_options: REMOTE_OPTIONS, retention_hours: retentionHours }
    },

    async search(req: SearchRequest): Promise<SearchResult> {
      const started = performance.now()
      const remote = req.source === 'D6'

      if (remote) {
        let res: Response
        try {
          res = await fetch('/archive', {
            method: 'POST',
            cache: 'no-store',
            credentials: 'same-origin',
            signal: req.signal,
            headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
            body: JSON.stringify({
              q: req.q,
              title: req.title,
              author: req.author,
              family: COLLECTION_VALUES.get(req.collection) ?? req.collection ?? 'all',
              type: FORMAT_VALUES.get(req.format) ?? req.format ?? '',
            }),
          })
        } catch (err) {
          if (isAbort(err)) throw err
          throw fail('OFFLINE', 'The library service is offline.')
        }
        if (!res.ok) {
          const data = await readJson(res)
          const err = fail('REMOTE_DOWN', errorMessage(data, `Remote lookup unavailable (${res.status})`))
          err.status = res.status
          throw err
        }
        const data = await res.json() as unknown
        const rows = Array.isArray(data) ? (data as RawRow[]) : []
        const items = rows.slice(0, REMOTE_LIMIT).map((row, i) => mapRecord(row, 'D6', i, true))
        return {
          page: 1,
          page_size: REMOTE_LIMIT,
          has_more: false,
          remote: true,
          took_ms: Math.round(performance.now() - started),
          items,
        }
      }

      const catalog = CODE_TO_CATALOG[req.source] ?? 'all'
      const page = Math.max(1, Math.floor(req.page || 1))
      const offset = (page - 1) * PAGE_SIZE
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
      const hasMore = rows.length > PAGE_SIZE
      const items = rows.slice(0, PAGE_SIZE).map((row, i) => mapRecord(row, req.source, offset + i, false))
      return {
        page,
        page_size: PAGE_SIZE,
        has_more: hasMore,
        remote: false,
        took_ms: Math.round(performance.now() - started),
        items,
      }
    },

    async queue(record: LibraryRecord, action: Action): Promise<QueueResult> {
      const payload = actionPayloads.get(record.key + '|' + action.id)
      if (!payload) {
        throw fail('QUEUE_FAILED', 'This action is no longer available. Run the search again.')
      }
      const body: Record<string, unknown> = {
        ...payload,
        title: record.title,
        authors: record.authors.join('; '),
        client: CLIENT_ID,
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
      return { job_id: job.id, already: job.status === 'ready' && job.available !== false }
    },

    async jobs(options?: { full?: boolean }): Promise<{ retention_hours: number; jobs: Job[] }> {
      const full = options?.full === true || jobCursor === null
      const page = await fetchJobPage(full ? null : jobCursor)
      let cursor = page.cursor
      if (full) {
        // Authoritative listing: entries the service no longer lists (cleared elsewhere) drop out.
        entries = new Map()
        for (const raw of page.raw) remember(raw)
      } else {
        for (const raw of page.raw) remember(raw)
        if (page.raw.length >= JOB_LIMIT) {
          // A full incremental page may have been cut at the limit; re-read the whole list so
          // nothing older than the newest changes is skipped and the cursor stays trustworthy.
          const all = await fetchJobPage(null)
          entries = new Map()
          for (const raw of all.raw) remember(raw)
          cursor = all.cursor
        }
      }
      jobCursor = cursor
      // Bound memory: entries beyond the newest 200 by the same ordering can never be displayed
      // before a full listing brings them back.
      if (entries.size > 200) {
        const keep = [...entries.entries()]
          .sort((a, b) => (jobActive(a[1].job) ? 0 : 1) - (jobActive(b[1].job) ? 0 : 1) || b[1].updatedAt - a[1].updatedAt)
          .slice(0, 200)
        entries = new Map(keep)
      }
      return { retention_hours: retentionHours, jobs: orderedJobs() }
    },

    async clearJobs(ids: string[]): Promise<ClearResult> {
      // Only the finished entries the person saw are sent; the service decides what it
      // actually cleared and its counts are returned unchanged to the screen.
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
          headers: { Accept: 'application/json', 'X-Swarmholler-Client': CLIENT_ID },
        })
        data = await readJson(res)
      } catch {
        throw fail('OFFLINE', 'The library service is offline.')
      } finally {
        t.done()
      }
      if (!res.ok) {
        throw fail('QUEUE_FAILED', errorMessage(data, `Could not clear Downloads (${res.status})`))
      }
      // Drop the cleared entries now; the next poll is a full listing so anything cleared from
      // another tab is noticed too.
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
          headers: { Accept: 'application/json', 'X-Swarmholler-Client': CLIENT_ID },
        })
        data = await readJson(res)
      } catch {
        throw fail('OFFLINE', 'The library service is offline.')
      } finally {
        t.done()
      }
      if (!res.ok) {
        throw fail('QUEUE_FAILED', errorMessage(data, `Could not cancel the transfer (${res.status})`))
      }
    },
  }
}

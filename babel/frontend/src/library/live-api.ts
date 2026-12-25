import { CLIENT_ID } from './client-id.ts'
import { csrfHeader } from './csrf.ts'
import { languageName, plainTitle } from './names.ts'
import type { LiveApi, LiveBook, LiveError, LiveErrorCode, LiveNotice, LiveRow, LiveSearchResult, LiveStatus } from './live-types'

const ZLIVE_ID = /^[0-9]{1,12}:[0-9a-f]{4,64}$/
const text = (v: unknown): string => (typeof v === 'string' ? v.trim() : typeof v === 'number' ? String(v) : '')
const num = (v: unknown): number | null => {
  const n = typeof v === 'number' ? v : Number(text(v))
  return Number.isFinite(n) ? n : null
}
const compact = (v: unknown): string => text(v).replace(/\s+/g, ' ')

function liveError(code: LiveErrorCode, status?: number, retryAfter?: number): LiveError {
  const err = new Error(code) as LiveError
  err.liveCode = code
  err.status = status
  err.retryAfter = retryAfter
  return err
}

function codeFrom(data: unknown, status: number): LiveErrorCode {
  const raw = data && typeof data === 'object' ? (data as Record<string, unknown>).error : undefined
  const code = raw && typeof raw === 'object' ? text((raw as Record<string, unknown>).code) : ''
  const allowed: LiveErrorCode[] = ['disabled', 'not_installed', 'usage', 'signed_out', 'network', 'upstream', 'timeout', 'bad_output', 'rate_limited', 'circuit_open', 'quota_exhausted', 'client_cap', 'busy', 'unknown_book', 'invalid_id', 'confirm_required', 'unavailable']
  if (allowed.includes(code as LiveErrorCode)) return code as LiveErrorCode
  if (status === 429) return 'rate_limited'
  if (status === 403) return 'disabled'
  if (status === 503) return 'unavailable'
  return 'upstream'
}

async function readJson(res: Response): Promise<unknown> {
  try { return await res.json() } catch { return null }
}

async function request(path: string, init?: RequestInit, timeoutMs = 35000): Promise<unknown> {
  const timer = new AbortController()
  const to = setTimeout(() => timer.abort(), Math.max(1000, timeoutMs))
  const signal = init?.signal ?? timer.signal
  try {
    let res: Response
    try {
      res = await fetch(path, { cache: 'no-store', credentials: 'same-origin', ...init, signal, headers: { Accept: 'application/json', 'X-Swarmholler-Client': CLIENT_ID, ...(init?.method && init.method !== 'GET' ? csrfHeader() : {}), ...((init?.headers as Record<string, string> | undefined) ?? {}) } })
    } catch {
      throw liveError(init?.signal?.aborted ? 'offline' : 'timeout')
    }
    const data = await readJson(res)
    if (!res.ok) {
      const raw = data && typeof data === 'object' ? data as Record<string, unknown> : {}
      const errObj = raw.error && typeof raw.error === 'object' ? raw.error as Record<string, unknown> : {}
      const retry = num(errObj.retry_after ?? raw.retry_after)
      throw liveError(codeFrom(data, res.status), res.status, retry == null ? undefined : retry)
    }
    return data
  } finally { clearTimeout(to) }
}

function bookFrom(raw: unknown): LiveBook | null {
  if (!raw || typeof raw !== 'object') return null
  const r = raw as Record<string, unknown>
  const id = text(r.id); const title = plainTitle(text(r.title))
  if (!ZLIVE_ID.test(id) || !title) return null
  const authors = Array.isArray(r.authors) ? r.authors.map(text).filter(Boolean) : text(r.authors) ? [text(r.authors)] : []
  const size = num(r.size_bytes ?? r.size)
  const year = num(r.year)
  return {
    id, title, authors,
    publisher: text(r.publisher) || null,
    year: year == null ? null : Math.trunc(year),
    language: languageName(text(r.language ?? r.lang)) || null,
    extension: text(r.extension ?? r.ext ?? r.format).replace(/^\./, '').toUpperCase() || null,
    size_bytes: size,
    size_text: text(r.size_text) || (size == null ? null : `${(size / 1048576).toFixed(1)} MB`),
    rating: num(r.rating),
    isbns: Array.isArray(r.isbns) ? r.isbns.map(text).filter(Boolean) : [],
    first_seen: text(r.first_seen) || undefined,
    last_seen: text(r.last_seen) || undefined,
  }
}

function rowFrom(raw: unknown): LiveRow | null {
  const book = bookFrom(raw)
  if (!book || !raw || typeof raw !== 'object') return null
  const lr = (raw as Record<string, unknown>).local
  const l = lr && typeof lr === 'object' ? lr as Record<string, unknown> : {}
  const state = ['verified', 'catalogue', 'possible', 'none'].includes(text(l.state)) ? text(l.state) as LiveRow['local']['state'] : 'none'
  return { ...book, local: { state, md5: text(l.md5) || null, source_id: text(l.source_id) || null, job_id: text(l.job_id) || null } }
}

export function createLiveApi({ host = false } = {}): LiveApi {
  return {
    async status(): Promise<LiveStatus> {
      const data = await request('/api/live/status', host ? { headers: { 'X-Swarmholler-Admin': '1' } } : undefined, 30000) as Record<string, unknown>
      return {
        search_enabled: data.search_enabled === true,
        downloads_enabled: data.downloads_enabled === true,
        available: (['ready', 'off', 'signed_out', 'unavailable', 'busy'].includes(text(data.available)) ? text(data.available) : 'unavailable') as LiveStatus['available'],
        quota: (['available', 'exhausted', 'unknown'].includes(text(data.quota)) ? text(data.quota) : 'unknown') as LiveStatus['quota'],
        download_active: data.download_active === true || text(data.available) === 'busy',
        download_waiting: Math.max(0, Math.floor(num(data.download_waiting) ?? 0)),
        allowance: (() => {
          const a = data.allowance as Record<string, unknown> | undefined
          const remaining = num(a?.remaining)
          const limit = num(a?.limit)
          if (remaining == null || limit == null) return null
          const own = num(a?.own_remaining)
          const used = num(a?.used)
          const poolRemaining = num(a?.pool_remaining)
          const poolLimit = num(a?.pool_limit)
          const unlimited = a?.unlimited === true || limit < 0
          const resetAt = num(a?.reset_at)
          return {
            remaining: unlimited && remaining < 0 ? -1 : Math.max(0, Math.floor(remaining)),
            limit: unlimited ? -1 : Math.max(0, Math.floor(limit)),
            own_remaining: unlimited ? -1 : Math.max(0, Math.floor(own ?? remaining)),
            used: Math.max(0, Math.floor(used ?? 0)),
            pool_remaining: poolRemaining == null ? null : Math.max(0, Math.floor(poolRemaining)),
            pool_limit: poolLimit == null ? null : Math.max(0, Math.floor(poolLimit)),
            pool_known: a?.pool_known === true,
            pool_limited: a?.pool_limited === true,
            unlimited,
            reset_at: resetAt,
          }
        })(),
        admin: host && data.admin === true,
      }
    },
    async search({ q, page, refresh, signal }): Promise<LiveSearchResult> {
      const params = new URLSearchParams({ q, page: String(Math.max(1, page)) })
      if (refresh) params.set('refresh', '1')
      const data = await request('/api/live/search?' + params.toString(), { signal }, 35000) as Record<string, unknown>
      const rowsRaw = Array.isArray(data.rows) ? data.rows : []
      const rows = rowsRaw.map(rowFrom).filter((v): v is LiveRow => v !== null)
      const state = ['fresh', 'cached', 'stale'].includes(text(data.state)) ? text(data.state) as LiveSearchResult['state'] : 'fresh'
      return {
        state, cached_at: text(data.cached_at) || null,
        page: Math.max(1, Math.trunc(num(data.page) ?? page)),
        total_pages: Math.max(1, Math.trunc(num(data.total_pages) ?? 1)),
        rows, notice: (text(data.notice) || null) as LiveNotice,
      }
    },
    async book(id: string): Promise<LiveRow> {
      if (!ZLIVE_ID.test(id)) throw liveError('invalid_id', 400)
      const data = await request('/api/live/book?id=' + encodeURIComponent(id), undefined, 30000)
      const row = rowFrom(data)
      if (!row) throw liveError('bad_output', 200)
      return row
    },
    async queueLive(row: LiveRow): Promise<{ job_id: string; already?: boolean }> {
      if (!ZLIVE_ID.test(row.id)) throw liveError('invalid_id', 400)
      const data = await request('/api/jobs', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ mode: 'zlive', id: row.id, confirm: true, title: row.title, client: CLIENT_ID }) }, 30000) as Record<string, unknown>
      const job = data.job && typeof data.job === 'object' ? data.job as Record<string, unknown> : {}
      const id = text(job.id)
      if (!id) throw liveError('bad_output', 200)
      return { job_id: id, already: data.reused === true || (text(job.status) === 'ready' && job.available !== false) }
    },
    async queueLocal(row: LiveRow): Promise<{ job_id: string; already?: boolean }> {
      if (row.local.source_id && row.local.md5) {
        const data = await request('/api/jobs', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ mode: 'file', md5: row.local.md5, id: row.local.source_id, title: row.title, client: CLIENT_ID }) }, 30000) as Record<string, unknown>
        const job = data.job && typeof data.job === 'object' ? data.job as Record<string, unknown> : {}
        const id = text(job.id)
        if (!id) throw liveError('bad_output', 200)
        return { job_id: id, already: text(job.status) === 'ready' && job.available !== false }
      }
      return this.queueLive(row)
    },
    async openSaved(row: LiveRow): Promise<boolean> {
      if (!row.local.job_id) return false
      const data = await request('/api/jobs/' + encodeURIComponent(row.local.job_id), undefined, 15000) as Record<string, unknown>
      const job = data.job && typeof data.job === 'object' ? data.job as Record<string, unknown> : {}
      const url = text(job.file_url)
      if (text(job.status) === 'ready' && job.available !== false && url.startsWith('/')) {
        window.location.assign(url)
        return true
      }
      return false
    },
  }
}

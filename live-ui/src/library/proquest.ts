import { CLIENT_ID } from './client-id.ts'
import { csrfHeader } from './csrf.ts'
import type { Place } from './found.ts'
import { languageName, plainTitle } from './names.ts'
import { formatSize } from './size.ts'
import type { Job, QueueResult } from './types.ts'

export type ProQuestGroup = 'all' | 'downloadable'
export type ProQuestStatus = { search: boolean; downloads: boolean }
export type ProQuestRow = {
  doc_id: string
  title: string
  authors: string[]
  author: string
  publisher: string
  year: string
  language: string
  isbns: string[]
  abstract: string
  format: string
  size: string
  canDownload: boolean
  canScrape: boolean
  detail_url: string
  reader_url: string
}
export type ProQuestPage = { group: ProQuestGroup; page: number; size: number; next: number | null; rows: ProQuestRow[]; savedAt: number | null }
export type ProQuestError = Error & { code: string }
export type ProQuestApi = {
  status(): Promise<ProQuestStatus>
  search(req: { q: string; group: ProQuestGroup; page: number; refresh?: boolean; signal?: AbortSignal }): Promise<ProQuestPage>
  queue(row: ProQuestRow): Promise<QueueResult>
}

const PATH = '/api/live/proquest'
const WAIT_MS = 240_000
const STOPPED = 'Cancelled'
const text = (value: unknown) => (typeof value === 'string' || typeof value === 'number' ? String(value).replace(/\s+/g, ' ').trim() : '')

function failure(code: string): ProQuestError {
  return Object.assign(new Error(code), { code })
}

export function rowOf(raw: unknown): ProQuestRow | null {
  const said = (raw && typeof raw === 'object' ? raw : {}) as Record<string, unknown>
  const docId = text(said.doc_id) || text(said.id)
  if (!/^[0-9]{1,12}$/.test(docId)) return null
  const authors = Array.isArray(said.authors) ? said.authors.map(text).filter(Boolean) : []
  const isbns = Array.isArray(said.isbns) ? said.isbns.map(text).filter(Boolean) : []
  return {
    doc_id: docId,
    title: plainTitle(text(said.title)) || docId,
    authors,
    author: text(said.author) || authors.join('; '),
    publisher: text(said.publisher),
    year: text(said.year),
    language: languageName(text(said.language)),
    isbns,
    abstract: text(said.abstract),
    format: text(said.format).toUpperCase() || 'PDF',
    size: Number(said.size) > 0 ? formatSize(Number(said.size)) : '',
    canDownload: said.access === 'download',
    canScrape: said.access === 'read',
    detail_url: text(said.detail_url),
    reader_url: text(said.reader_url),
  }
}

export function placeOfOrder(job: Job | undefined, silent: string, stop: (jobId: string) => void): Place {
  if (!job || job.status === 'expired' || (job.status === 'failed' && job.error === STOPPED)) return { at: 'nowhere', jobId: null }
  const { id, status, error, file_url: file, total, loaded } = job
  if (status === 'failed') return { at: 'failed', why: error ?? silent, found: null, kept: false, again: 'add' }
  if (status !== 'ready') return { at: 'coming', share: total ? Math.min(1, loaded / total) : null, stop: () => stop(id) }
  return file ? { at: 'here', file, link: null, open: () => window.location.assign(file) } : { at: 'nowhere', jobId: id }
}

async function ask(path: string, init: RequestInit = {}): Promise<Record<string, unknown>> {
  const over = AbortSignal.timeout(WAIT_MS)
  let response: Response
  try {
    response = await fetch(path, {
      cache: 'no-store', credentials: 'same-origin', ...init,
      signal: init.signal ? AbortSignal.any([init.signal, over]) : over,
      headers: { Accept: 'application/json', 'X-Swarmholler-Client': CLIENT_ID, ...(init.method === 'POST' && { 'Content-Type': 'application/json', ...csrfHeader() }) },
    })
  } catch {
    throw failure('network')
  }
  const answer = await response.json().catch(() => null) as Record<string, unknown> | null
  if (response.ok && answer) return answer
  const said = answer?.error
  throw failure(text((said as { code?: unknown } | undefined)?.code) || (response.status === 429 ? 'rate_limited' : 'upstream'))
}

export const proQuestApi: ProQuestApi = {
  async status() {
    const said = await ask(`${PATH}/status`)
    return { search: said.enabled === true, downloads: said.downloads_enabled === true }
  },
  async search({ q, group, page, refresh, signal }) {
    const query = new URLSearchParams({ q, page: String(page), ...(group === 'downloadable' && { downloadable: '1' }), ...(refresh && { refresh: '1' }) })
    const said = await ask(`${PATH}/search?${query}`, { signal })
    const nextPage = said.has_more === true ? Number(said.next_page) : NaN
    const at = Date.parse(text(said.cached_at))
    return {
      group,
      page,
      size: Number(said.page_size) || 10,
      next: Number.isFinite(nextPage) && nextPage > page ? nextPage : null,
      rows: (Array.isArray(said.rows) ? said.rows : []).map(rowOf).filter((row) => row !== null),
      savedAt: said.state === 'stale' && Number.isFinite(at) ? at : null,
    }
  },
  async queue(row) {
    const said = await ask('/api/jobs', { method: 'POST', body: JSON.stringify({ mode: 'proquest', id: row.doc_id, title: row.title, confirm: true, client: CLIENT_ID }) })
    const job = said.job as { id?: unknown; status?: unknown; available?: unknown; file_url?: unknown } | undefined
    if (!text(job?.id)) throw failure('bad_output')
    const already = job!.status === 'ready' && job!.available !== false
    const file = already ? text(job!.file_url) : ''
    return { job_id: text(job!.id), already, ...(file && { file_url: file }) }
  },
}

import { CLIENT_ID } from './client-id.ts'
import { csrfHeader } from './csrf.ts'
import { deedsFor, type Deed, type Names, type Vault } from './found.ts'
import { foundAs, type FoundDetails, type FoundResult } from './found-name.ts'
import { languageCode, languageName, plainTitle, shortAuthors } from './names.ts'
import { joinedAccents, peopleIn } from './people.ts'
import type { QueueResult } from './types'

export type CopiesGroup = 'books' | 'gutenberg' | 'articles'
export type CopiesStatus = { search: boolean; downloads: boolean }

export type CopiesRow = {
  id: string
  kind: 'book' | 'pg' | 'article'
  key: string
  title: string
  authors: string[]
  credit: string
  journal: string
  md5: string
  year: string
  language: string
  format: string
  bytes: number
  doi: string
  isListed: boolean
}

export type CopiesPage = { group: CopiesGroup; offset: number; next: number | null; rows: CopiesRow[]; savedAt: number | null }
export type CopiesError = Error & { code: string }

export type CopiesApi = {
  status(): Promise<CopiesStatus>
  search(req: { q: string; group: CopiesGroup; offset: number; refresh?: boolean; signal?: AbortSignal }): Promise<CopiesPage>
  queue(row: CopiesRow, details?: FoundDetails): Promise<QueueResult>
}

export const COPIES_PAGE_SIZE = 20
const PATH = '/api/live/manycopies'
const SITE = 'https://manycopies.org/'
const KINDS = new Set(['book', 'pg', 'article'])
const DATE = /^(?:1[5-9]|20)\d{2}\b/
const YEAR = /\b(?:1[5-9]|20)\d{2}\b/
const WAIT_MS = 35_000

const text = (value: unknown) => (typeof value === 'string' || typeof value === 'number' ? String(value).replace(/\s+/g, ' ').trim() : '')

export function creditsOf(kind: CopiesRow['kind'], said: string): Pick<CopiesRow, 'authors' | 'credit' | 'journal' | 'year'> {
  const line = joinedAccents(said)
  if (kind !== 'article') {
    const { all, editors } = peopleIn(line)
    return { authors: editors.length ? editors : all, credit: all.join('; ') || line, journal: '', year: '' }
  }
  const parts = line.replace(/\s*\bdoi:\s*\S+\s*$/i, '').split(' · ').map((part) => part.trim()).filter(Boolean)
  const date = parts.length > 1 && DATE.test(parts[parts.length - 1]) ? parts.pop()! : ''
  const credit = parts.length > 1 ? parts.shift()! : ''
  const authors = peopleIn(credit).all
  const journal = parts.join(' · ')
  return { authors, credit, journal, year: YEAR.exec(date || (authors.length ? '' : journal))?.[0] ?? '' }
}

export function rowOf(raw: unknown): CopiesRow | null {
  const said = (raw && typeof raw === 'object' ? raw : {}) as Record<string, unknown>
  const kind = text(said.kind) as CopiesRow['kind']
  const key = text(said.key)
  if (!KINDS.has(kind) || !key) return null
  const { authors, credit, journal, year } = creditsOf(kind, text(said.author))
  const local = said.local as { state?: unknown } | undefined
  return {
    id: `${kind}:${key}`, kind, key, authors, credit, journal,
    title: plainTitle(text(said.title)) || key,
    year: text(said.year) || year,
    language: languageName(text(said.lang)),
    format: text(said.format).toUpperCase(),
    bytes: Math.max(0, Number(said.bytes) || 0),
    doi: text(said.doi),
    md5: text(said.md5),
    isListed: local?.state === 'catalogue',
  }
}

export const bylineOf = ({ credit, journal }: CopiesRow, words: readonly string[]) => [shortAuthors(credit, words), journal].filter(Boolean).join(' · ')

export const sizeOf = ({ bytes }: CopiesRow) => (!bytes ? '' : bytes >= 1048576 ? `${(bytes / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`)

export const hasCopy = ({ kind, bytes }: CopiesRow) => kind !== 'pg' && bytes > 0

export const addressOfCopy = ({ kind, key, title }: CopiesRow) => (kind === 'pg' ? `https://www.gutenberg.org/ebooks/${encodeURIComponent(key)}` : `${SITE}?q=${encodeURIComponent(title)}`)

export const resultOfCopy = ({ kind, key }: CopiesRow): FoundResult => ({ mode: 'manycopies', kind: kind === 'article' ? 'article' : 'book', key })

export function namesOfCopy(row: CopiesRow): Names {
  return {
    own: [foundAs(resultOfCopy(row))],
    also: [...(row.md5 ? [foundAs({ mode: 'file', md5: row.md5, id: '' })] : []), ...(row.doi ? [foundAs({ mode: 'open', doi: row.doi })] : [])],
  }
}

const vaultKind = ({ kind }: CopiesRow) => (kind === 'article' ? 'journal' : 'book')

export function detailsOfCopy(row: CopiesRow): FoundDetails {
  const { key, title, authors, journal, year, language, doi, bytes } = row
  return { title: title === key ? '' : title, authors, year: /^\d{4}$/.test(year) ? Number(year) : null, language: languageCode(language), doi, journal, size: bytes || null, kind: vaultKind(row) }
}

export const deedsOfCopy = (row: CopiesRow, vault: Pick<Vault, 'reads' | 'takes'>): Deed[] => deedsFor(row.format, vaultKind(row), vault)

function failure(code: string): CopiesError {
  return Object.assign(new Error(code), { code })
}

async function ask(path: string, init: RequestInit = {}): Promise<Record<string, unknown>> {
  const over = AbortSignal.timeout(WAIT_MS)
  let response: Response
  try {
    response = await fetch(path, {
      cache: 'no-store', credentials: 'same-origin', ...init, signal: init.signal ? AbortSignal.any([init.signal, over]) : over,
      headers: { Accept: 'application/json', 'X-Swarmholler-Client': CLIENT_ID, ...(init.method === 'POST' && { 'Content-Type': 'application/json', ...csrfHeader() }) },
    })
  } catch {
    throw failure('network')
  }
  const answer = await response.json().catch(() => null) as Record<string, unknown> | null
  if (response.ok && answer) return answer
  const said = answer?.error
  throw failure(text((said as { code?: unknown } | undefined)?.code) || (response.status === 429 ? 'busy' : 'upstream'))
}

export const copiesApi: CopiesApi = {
  async status() {
    const said = await ask(`${PATH}/status`)
    return { search: said.enabled === true, downloads: said.downloads_enabled === true }
  },
  async search({ q, group, offset, refresh, signal }) {
    const query = new URLSearchParams({ q, group, offset: String(offset), ...(refresh && { refresh: '1' }) })
    const said = await ask(`${PATH}/search?${query}`, { signal })
    const next = said.more === true ? Number(said.next_offset) : NaN
    const at = Date.parse(text(said.cached_at))
    return {
      group, offset,
      next: next > offset ? next : null,
      rows: (Array.isArray(said.rows) ? said.rows : []).map(rowOf).filter((row) => row !== null),
      savedAt: said.state === 'stale' && Number.isFinite(at) ? at : null,
    }
  },
  async queue(row, details) {
    const said = await ask('/api/jobs', { method: 'POST', body: JSON.stringify({ ...resultOfCopy(row), title: row.title, confirm: true, client: CLIENT_ID, ...(details && { details }) }) })
    const job = said.job as { id?: unknown; status?: unknown; available?: unknown; file_url?: unknown } | undefined
    if (!text(job?.id)) throw failure('bad_output')
    const already = job!.status === 'ready' && job!.available !== false
    const file = already ? text(job!.file_url) : ''
    return { job_id: text(job!.id), already, ...(file && { file_url: file }) }
  },
}

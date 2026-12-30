import type { FoundDetails } from './found-name'
import type { QueueResult } from './types'

export type LiveLocalMatchState = 'verified' | 'catalogue' | 'possible' | 'none'

export type LiveLocalMatch = {
  state: LiveLocalMatchState
  md5?: string | null
  source_id?: string | null
  job_id?: string | null
}

export type LiveBook = {
  id: string
  title: string
  authors: string[]
  publisher?: string | null
  year?: number | null
  language?: string | null
  extension?: string | null
  size_bytes?: number | null
  size_text?: string | null
  rating?: number | null
  isbns: string[]
  first_seen?: string
  last_seen?: string
}

export type LiveRow = LiveBook & { local: LiveLocalMatch }

export type LiveStatus = {
  search_enabled: boolean
  downloads_enabled: boolean
  available: 'ready' | 'off' | 'signed_out' | 'unavailable' | 'busy'
  quota: 'available' | 'exhausted' | 'unknown'
  download_active?: boolean
  download_waiting?: number
  allowance?: LiveAllowance | null
  admin?: boolean
}

export type LiveAllowance = {
  remaining: number
  limit: number
  own_remaining: number
  used: number
  pool_remaining: number | null
  pool_limit: number | null
  pool_known: boolean
  pool_limited: boolean
  unlimited: boolean
  reset_at: number | null
}

export type LiveSearchState = 'fresh' | 'cached' | 'stale'
export type LiveNotice = 'network' | 'signed_out' | 'unavailable' | 'busy' | 'rate_limited' | 'circuit_open' | 'timeout' | 'bad_output' | 'client_cap' | null

export type LiveSearchResult = {
  state: LiveSearchState
  cached_at: string | null
  page: number
  total_pages: number
  rows: LiveRow[]
  notice: LiveNotice
}

export type LiveErrorCode = 'disabled' | 'not_installed' | 'usage' | 'signed_out' | 'network' | 'upstream' | 'timeout' | 'bad_output' | 'rate_limited' | 'circuit_open' | 'quota_exhausted' | 'client_cap' | 'busy' | 'unknown_book' | 'invalid_id' | 'confirm_required' | 'unavailable' | 'offline'

export type LiveError = Error & { liveCode?: LiveErrorCode; status?: number; retryAfter?: number }

export type LiveApi = {
  status(): Promise<LiveStatus>
  search(req: { q: string; page: number; refresh?: boolean; signal?: AbortSignal }): Promise<LiveSearchResult>
  book(id: string): Promise<LiveRow>
  queueLive(row: LiveRow, details?: FoundDetails): Promise<QueueResult>
  queueLocal(row: LiveRow, details?: FoundDetails): Promise<QueueResult>
  openSaved(row: LiveRow): Promise<boolean>
}

export type LiveFlags = { search_enabled: boolean; downloads_enabled: boolean; per_client_daily_downloads: number }

export type CopiesFlags = { search_enabled: boolean; downloads_enabled: boolean }
export type CopiesHost = {
  flags: CopiesFlags
  cache?: { books?: number; queries?: number; size_bytes?: number }
  circuit?: { state?: string }
  health?: { checked_at?: number | null; error?: string | null }
  events?: { at: number; op?: string; rows?: number | null; duration_ms?: number | null; exit_class?: string }[]
}

export type LiveHost = {
  flags: LiveFlags
  version?: string | null
  binary_found?: boolean
  last_doctor?: { checked_at?: number | null; error?: string | null }
  cache?: { books?: number; queries?: number; size_bytes?: number }
  circuit?: { state?: string; open_until?: number | null }
  events?: { ts: number; operation?: string; exit_class?: string; outcome?: string; result_count?: number | null; duration_ms?: number | null }[]
}

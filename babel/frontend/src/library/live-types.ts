/** Source Z live lookup types for the member-facing lane. Wire shapes follow docs/ZLIB_LIVE.md. */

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
  /** `busy` is only sent by older library hosts; it never blocks downloads (they queue). */
  available: 'ready' | 'off' | 'signed_out' | 'unavailable' | 'busy'
  quota: 'available' | 'exhausted' | 'unknown'
  /** A live download is running right now; a new one waits its turn. */
  download_active?: boolean
  /** Live downloads queued behind the running one. */
  download_waiting?: number
  /** What this member can start now, split into personal cap and shared pooled supply. */
  allowance?: LiveAllowance | null
  admin?: boolean
}

export type LiveAllowance = {
  /** Actually usable now: min(personal remaining, pooled remaining when known). */
  remaining: number
  /** The member's per-client daily cap. */
  limit: number
  /** Personal cap remaining before applying the pooled constraint. */
  own_remaining: number
  used: number
  /** Usable downloads across all ready accounts; null when unknown. */
  pool_remaining: number | null
  pool_limit: number | null
  pool_known: boolean
  /** True when the shared pool, not the personal cap, is the binding limit. */
  pool_limited: boolean
  /** Librarian accounts have no personal cap; limit/own_remaining use -1 as the sentinel. */
  unlimited: boolean
  /** Epoch seconds when the rolling window refreshes (24h after first active download), or null. */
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
  queueLive(row: LiveRow): Promise<{ job_id: string; already?: boolean }>
  queueLocal(row: LiveRow): Promise<{ job_id: string; already?: boolean }>
  openSaved(row: LiveRow): Promise<boolean>
}

export type LiveAdmin = {
  search_enabled: boolean
  downloads_enabled: boolean
  auto_fallback: boolean
  per_client_daily_downloads: number
  version: string | null
  binary_found: boolean
  signed_in: boolean | null
  last_doctor: { working: number | null; checked_at: string | null; error?: string | null } | null
  quota: { known: boolean; remaining: number | null; limit: number | null }
  cache: { books: number; queries: number; fetches: number; size_bytes: number }
  circuit: { state: 'open' | 'closed'; open_until: number | null; consecutive_failures: number }
  events: Array<{ ts: number; operation: string; outcome?: string; exit_class?: string; duration_ms?: number | null; result_count?: number | null }>
}

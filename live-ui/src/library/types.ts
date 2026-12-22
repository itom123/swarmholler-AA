export type SourceKind = 'aggregate' | 'local' | 'remote'

export type Source = {
  code: string
  label: string
  kind: SourceKind
  optional?: boolean
  queryLabel: string
  placeholder?: string
  description: string
  examples: string[]
}

export type JobMode = 'File' | 'Alternate' | 'Open file' | 'Z-Library live'

export type Action = {
  id: string
  kind: 'queue' | 'open'
  variant: 'primary' | 'secondary' | 'ghost'
  label: string
  mode?: JobMode
  href?: string
}

export type RecordLink = { label: string; href: string; external: boolean }

export type LocalMatchState = 'verified' | 'catalogue' | 'possible' | 'none'

export type LiveLocalMatch = {
  state: LocalMatchState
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
  admin: boolean
}

export type LiveSearchState = 'fresh' | 'cached' | 'stale'
export type LiveNotice = 'network' | 'signed_out' | 'unavailable' | 'busy' | 'rate_limited' | 'circuit_open' | 'timeout' | 'bad_output' | null

export type LiveSearchResult = {
  state: LiveSearchState
  cached_at: string | null
  page: number
  total_pages: number
  rows: LiveRow[]
  notice: LiveNotice
}

export type LiveErrorCode = 'disabled' | 'not_installed' | 'usage' | 'signed_out' | 'network' | 'upstream' | 'timeout' | 'bad_output' | 'rate_limited' | 'circuit_open' | 'quota_exhausted' | 'busy' | 'unavailable'

export type LiveError = Error & { liveCode?: LiveErrorCode; status?: number; retryAfter?: number }

export type LiveAdmin = {
  search_enabled: boolean
  downloads_enabled: boolean
  auto_fallback: boolean
  per_client_daily_downloads: number
  version: string | null
  binary_found: boolean
  signed_in: boolean
  last_doctor: { working_domains: number | null; checked_at: string | null } | null
  quota: { known: boolean; remaining: number | null; limit: number | null }
  cache: { books: number; queries: number; size_bytes: number; oldest: string | null; newest: string | null }
  circuit: { open: boolean; until: string | null }
  events: Array<{ at: string; operation: string; outcome: string; duration_ms?: number; result_count?: number }>
}

export type LibraryRecord = {
  key: string
  source: string
  sources?: string[]
  title: string
  authors: string[]
  year?: string
  language?: string
  format?: string
  type?: string
  batch?: string
  fileMapped: boolean
  seeders?: number
  checksum?: string
  note?: string
  actions: Action[]
  links: RecordLink[]
  demoQueueError?: boolean
  demoJobFails?: boolean
  live?: LiveRow
}

export type JobStatus = 'queued' | 'preparing' | 'downloading' | 'verifying' | 'converting' | 'ready' | 'failed' | 'expired'

export type Job = {
  id: string
  title: string
  mode: JobMode
  status: JobStatus
  total: number
  loaded: number
  speed?: number
  eta_s?: number
  message?: string
  stage?: string
  error?: string
  clears_at?: number | null
  file_url?: string
  filename?: string
  delivery_count?: number
  intermediate_bytes?: number
  intermediate_cleared?: boolean
}

export type SearchRequest = {
  source: string
  q: string
  title: string
  author: string
  collection: string
  format: string
  page: number
  signal?: AbortSignal
}

export type SearchResult = {
  page: number
  page_size: number
  has_more: boolean
  remote: boolean
  took_ms: number
  items: LibraryRecord[]
}

export type QueueResult = { job_id: string; already?: boolean }

export type ClearResult = { cleared: number; remaining: number; files_removed?: number }

export type RemoteOptions = { collection: string[]; format: string[] }

export type FailCode = 'OFFLINE' | 'REMOTE_DOWN' | 'SEARCH_FAILED' | 'QUEUE_FAILED'

export type LibraryError = Error & { code?: FailCode; status?: number }

export type Adapter = {
  demo?: boolean
  sources(): Promise<{ sources: Source[]; remote_options: RemoteOptions; retention_hours: number }>
  search(req: SearchRequest): Promise<SearchResult>
  queue(record: LibraryRecord, action: Action): Promise<QueueResult>
  jobs(options?: { full?: boolean }): Promise<{ retention_hours: number; jobs: Job[] }>
  clearJobs?(ids: string[]): Promise<ClearResult | void> | ClearResult | void
  cancelJob?(id: string): Promise<void>
  liveStatus?(): Promise<LiveStatus>
  liveSearch?(req: { q: string; page: number; refresh?: boolean; signal?: AbortSignal }): Promise<LiveSearchResult>
  liveBook?(id: string): Promise<LiveRow>
  queueLive?(row: LiveRow): Promise<QueueResult>
  queueLocal?(row: LiveRow): Promise<QueueResult>
  adminLive?(): Promise<LiveAdmin>
  updateLiveSettings?(settings: Partial<Pick<LiveAdmin, 'search_enabled' | 'downloads_enabled' | 'auto_fallback' | 'per_client_daily_downloads'>>): Promise<LiveAdmin>
  checkLive?(): Promise<LiveAdmin>
  clearLiveCache?(): Promise<LiveAdmin>
}

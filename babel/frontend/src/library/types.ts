/**
 * The fields the screen reads (brief B0–B11). Everything that reaches the screen goes through these
 * shapes; `live-adapter.ts` maps the existing service's responses onto them. Labels stay anonymous in the
 * pack (D0–D7); real labels, if the owner wants them, come from the service at runtime only.
 */

export type SourceKind = 'aggregate' | 'local' | 'remote'

export type Source = {
  /** D0–D7. */
  code: string
  /** Pill text: `All local`, `D1`…`D5`, `D6 · Remote`, `D7`. */
  label: string
  kind: SourceKind
  /** D7: present only when the service enables it. */
  optional?: boolean
  /** Shown but not selectable yet (under construction). */
  unavailable?: boolean
  /** Micro-label above the query field. */
  queryLabel: string
  /** Query placeholder; defaults to `Search {label}`. */
  placeholder?: string
  /** First-load empty-state sentence (B7a). */
  description: string
  /** Up to three example terms (Try chips); empty for the remote source. */
  examples: string[]
}

export type JobMode = 'File' | 'Alternate' | 'Open file' | 'Source Z live'

export type Action = {
  id: string
  /** `queue` sends a job to the library host; `open` is a link that leaves the page. */
  kind: 'queue' | 'open'
  /** primary = filled ink; secondary = soft fill; ghost = quiet outline (B8a). */
  variant: 'primary' | 'secondary' | 'ghost'
  label: string
  mode?: JobMode
  href?: string
}

export type RecordLink = { label: string; href: string; external: boolean }

export type LibraryRecord = {
  /** Unique per rendered card. */
  key: string
  /** D1–D7 (D6 for remote rows). */
  source: string
  /** D0 only: every local index holding the same file (same checksum). */
  sources?: string[]
  title: string
  authors: string[]
  year?: string
  language?: string
  format?: string
  /** Content type chip (`Type 1`…). */
  type?: string
  /** Snapshot or batch chip (`Batch A`…). */
  batch?: string
  /** File mapped (true) or not (false). */
  fileMapped: boolean
  checksum?: string
  note?: string
  actions: Action[]
  links: RecordLink[]
  /** Prototype only: the queue request fails, to show that state. */
  demoQueueError?: boolean
  /** Prototype only: the transfer fails at 62%. */
  demoJobFails?: boolean
}

/** Status codes as the service sends them; `expired` reads "Cleared". */
export type JobStatus = 'queued' | 'preparing' | 'downloading' | 'verifying' | 'converting' | 'ready' | 'failed' | 'expired'

export type Job = {
  id: string
  title: string
  mode: JobMode
  status: JobStatus
  /** Bytes. */
  total: number
  loaded: number
  /** Bytes per second while downloading. */
  speed?: number
  eta_s?: number
  /** Detail line override (the service's own message). */
  message?: string
  /** Optional stage line under the detail. */
  stage?: string
  /** Error text when failed. */
  error?: string
  /** When a ready file is cleared (ms since epoch); null keeps it. */
  clears_at?: number | null
  /** Present when the file can be saved. */
  file_url?: string
  /** Completed hand-overs to a device; 0 means a ready file was never saved anywhere. */
  delivery_count?: number
}

/** What the service reports after clearing finished jobs. */
export type ClearResult = { cleared: number; remaining: number; files_removed?: number }

export type SearchRequest = {
  source: string
  q: string
  title: string
  author: string
  /** D6 only. */
  collection: string
  /** D6 only. */
  format: string
  /** 1-based. Local pages hold 40; D6 answers once, up to 60. */
  page: number
  signal?: AbortSignal
}

export type SearchResult = {
  page: number
  page_size: number
  /** Another page exists (Next is enabled). Totals are not assumed. */
  has_more: boolean
  remote: boolean
  took_ms: number
  items: LibraryRecord[]
}

export type QueueResult = { job_id: string; already?: boolean }

export type RemoteOptions = { collection: string[]; format: string[] }

/** Failures the screen tells apart (B7b, B10). */
export type FailCode = 'OFFLINE' | 'REMOTE_DOWN' | 'SEARCH_FAILED' | 'QUEUE_FAILED'

export type LibraryError = Error & { code?: FailCode }

/**
 * What the screen needs from the service. `live-adapter.ts` implements it against the existing endpoints;
 * the prototype's simulated service (`demo-service.ts`) implements it with synthetic data.
 * A rejected `jobs()` means the local service is not answering: the connection mark turns to offline.
 */
/** "Did you mean …?": a better spelling of a local search, from the library's own index vocabulary. */
export type SpellSuggestion = { q: string; title: string; author: string; text: string }

export type Adapter = {
  /** True only for the prototype: shows the Prototype controls and makes sample links inert. */
  demo?: boolean
  sources(): Promise<{ sources: Source[]; remote_options: RemoteOptions; retention_hours: number }>
  search(req: SearchRequest): Promise<SearchResult>
  queue(record: LibraryRecord, action: Action): Promise<QueueResult>
  jobs(): Promise<{ retention_hours: number; jobs: Job[] }>
  /** Prototype only: empties the job list ("Clear jobs"). */
  /** Removes only the given finished jobs (the ones on screen) for this member. */
  clearJobs?(ids: string[]): Promise<ClearResult | void> | ClearResult | void
  /** Stops one queued or active job that belongs to this member. */
  cancelJob?(id: string): Promise<void>
  /** A better spelling of this local search, or null (never throws). */
  suggest?(req: { source: string; q: string; title: string; author: string; signal?: AbortSignal }): Promise<SpellSuggestion | null>
}

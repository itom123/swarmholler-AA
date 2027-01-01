import type { FoundDetails, FoundResult } from './found-name'

export type Source = {
  code: string
  label: string
  optional?: boolean
  queryLabel: string
  placeholder?: string
  description: string
  examples: string[]
}

export type JobMode = 'File' | 'Alternate' | 'Open file' | 'Source Z live' | 'Many Copies' | 'ProQuest'

export type Action = {
  id: string
  kind: 'queue' | 'open'
  variant: 'primary' | 'secondary' | 'ghost'
  label: string
  mode?: JobMode
  href?: string
  result?: FoundResult
}

export type RecordLink = { label: string; href: string; external: boolean }

export type FoundLine = { before: string; hit: string; after: string; marks?: readonly (readonly [number, number])[] }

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
  doi?: string
  isbn?: string
  size?: number
  batch?: string
  seeders?: number
  deep?: true
  line?: FoundLine
  fileMapped: boolean
  checksum?: string
  note?: string
  actions: Action[]
  links: RecordLink[]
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
}

export type ClearResult = { cleared: number; remaining: number; files_removed?: number }

export type SearchRequest = {
  source: string
  q: string
  title: string
  author: string
  deep: boolean
  page: number
  signal?: AbortSignal
}

export type SearchResult = {
  page: number
  page_size: number
  has_more: boolean
  notice?: Notice
  took_ms: number
  items: LibraryRecord[]
  ahead: LibraryRecord[]
}

export type QueueResult = { job_id: string; already?: boolean; file_url?: string }

export type Notice = { text: string; closed: boolean }

export type FailCode = 'OFFLINE' | 'SEARCH_FAILED' | 'QUEUE_FAILED'

export type LibraryError = Error & { code?: FailCode; status?: number }

export type SpellSuggestion = { q: string; title: string; author: string; text: string }

export type Adapter = {
  sources(): Promise<{ sources: Source[]; can_deepen: boolean }>
  search(req: SearchRequest): Promise<SearchResult>
  queue(record: LibraryRecord, action: Action, details?: FoundDetails): Promise<QueueResult>
  jobs(options?: { full?: boolean }): Promise<{ jobs: Job[] }>
  clearJobs(ids: string[]): Promise<ClearResult>
  cancelJob(id: string): Promise<void>
  suggest(req: { source: string; q: string; title: string; author: string; signal?: AbortSignal }): Promise<SpellSuggestion | null>
}

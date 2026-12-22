/** Typed client for the live admin database studio endpoints. */
import { csrfHeader } from './csrf'

const BASE = '/api/v2/admin/database'

export type StudioApiErrorCode = string

export class StudioApiError extends Error {
  readonly code: StudioApiErrorCode
  readonly status: number

  constructor(code: StudioApiErrorCode, message: string, status: number) {
    super(message)
    this.name = 'StudioApiError'
    this.code = code
    this.status = status
  }
}

export type SchemaColumn = {
  cid: number
  name: string
  type: string
  notnull: boolean | number
  default: unknown
  pk: boolean | number
}

export type SchemaForeignKey = {
  from: string
  table: string
  to: string
  on_update: string
  on_delete: string
}

export type SchemaIndex = {
  name: string
  unique: boolean | number
  columns: string[]
}

export type SchemaObject = {
  type: string
  name: string
  table?: string | null
  sql: string | null
  rows?: number | null
  virtual?: boolean
  columns?: SchemaColumn[]
  foreign_keys?: SchemaForeignKey[]
  indexes?: SchemaIndex[]
}

export type SchemaFile = {
  size_bytes: number
  modified_at: string
  journal_mode: string
}

export type SchemaResponse = {
  objects: SchemaObject[]
  file: SchemaFile
  generated_at: string
}

export type RowFilterOperator = 'eq' | 'ne' | 'contains' | 'starts' | 'gt' | 'lt' | 'is_null' | 'not_null'

export type RowsRequest = {
  page: number
  pageSize: number
  sort?: string | null
  direction?: 'asc' | 'desc'
  filter?: { column: string; operator: RowFilterOperator; value?: string } | null
  reveal?: boolean
}

export type RowsResponse = {
  table: string
  columns: string[]
  rows: unknown[][]
  page: number
  page_size: number
  total: number
  has_next: boolean
  masked: string[]
}

export type QueryRequest = {
  sql: string
  mode: 'read' | 'write'
  confirm_write: boolean
  max_rows?: number
  reveal?: boolean
}

export type QueryResponse = {
  mode: 'read' | 'write'
  columns?: string[]
  rows?: unknown[][]
  row_count?: number
  truncated?: boolean
  elapsed_ms: number
  changes?: number
  last_insert_rowid?: number | null
  backup?: Backup | null
  masked?: string[]
}

export type ExportRequest =
  | { format: 'csv' | 'json'; table: string; reveal?: boolean }
  | { format: 'csv' | 'json'; sql: string; reveal?: boolean }

export type DownloadedExport = {
  blob: Blob
  filename: string
}

export type Backup = {
  id: string
  name: string
  size: number
  trigger: 'manual' | 'before_write'
  at: number
}

export type BackupsResponse = { backups: Backup[] }

function errorParts(data: unknown, status: number): { code: string; message: string } {
  const root = data && typeof data === 'object' ? data as Record<string, unknown> : {}
  const value = root.error && typeof root.error === 'object' ? root.error as Record<string, unknown> : {}
  const code = typeof value.code === 'string' && value.code ? value.code : `http_${status}`
  const message = typeof value.message === 'string' && value.message ? value.message : `The request failed (${status}).`
  return { code, message }
}

async function errorFromResponse(response: Response): Promise<StudioApiError> {
  let data: unknown = null
  try { data = await response.json() } catch { /* The server may return an empty error body. */ }
  const { code, message } = errorParts(data, response.status)
  return new StudioApiError(code, message, response.status)
}

function requestHeaders(init?: RequestInit, json = false): Headers {
  const headers = new Headers(init?.headers)
  headers.set('Accept', 'application/json')
  if (json) headers.set('Content-Type', 'application/json')
  if (init?.method && init.method.toUpperCase() !== 'GET') {
    for (const [name, value] of Object.entries(csrfHeader())) headers.set(name, value)
  }
  return headers
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${BASE}${path}`, {
    cache: 'no-store',
    credentials: 'same-origin',
    ...init,
    headers: requestHeaders(init, init?.body !== undefined),
  })
  if (!response.ok) throw await errorFromResponse(response)
  return await response.json() as T
}

function filenameFromDisposition(value: string | null, fallback: string): string {
  if (!value) return fallback
  const extended = /filename\*=UTF-8''([^;]+)/i.exec(value)
  if (extended?.[1]) {
    try { return decodeURIComponent(extended[1]) } catch { return extended[1] }
  }
  const plain = /filename\s*=\s*(?:"([^"]+)"|([^;\s]+))/i.exec(value)
  return plain?.[1] ?? plain?.[2] ?? fallback
}

async function requestBlob(path: string, init: RequestInit, fallbackFilename: string): Promise<DownloadedExport> {
  const response = await fetch(`${BASE}${path}`, {
    cache: 'no-store',
    credentials: 'same-origin',
    ...init,
    headers: requestHeaders(init, true),
  })
  if (!response.ok) throw await errorFromResponse(response)
  return {
    blob: await response.blob(),
    filename: filenameFromDisposition(response.headers.get('Content-Disposition'), fallbackFilename),
  }
}

function encode(value: string): string {
  return encodeURIComponent(value)
}

export type StudioApi = {
  schema(): Promise<SchemaResponse>
  rows(table: string, request: RowsRequest): Promise<RowsResponse>
  query(request: QueryRequest): Promise<QueryResponse>
  export(request: ExportRequest): Promise<DownloadedExport>
  backups(): Promise<Backup[]>
  createBackup(): Promise<Backup>
  backupDownloadUrl(id: string): string
}

export function createStudioApi(): StudioApi {
  return {
    schema: () => requestJson<SchemaResponse>('/schema'),

    rows: (table, request) => {
      const params = new URLSearchParams({
        page: String(Math.max(1, Math.trunc(request.page))),
        page_size: String(Math.min(200, Math.max(1, Math.trunc(request.pageSize)))),
      })
      if (request.sort) params.set('sort', request.sort)
      if (request.direction) params.set('dir', request.direction)
      if (request.filter) {
        params.set('fcol', request.filter.column)
        params.set('fop', request.filter.operator)
        if (request.filter.operator !== 'is_null' && request.filter.operator !== 'not_null') params.set('fval', request.filter.value ?? '')
      }
      if (request.reveal) params.set('reveal', '1')
      return requestJson<RowsResponse>(`/tables/${encode(table)}/rows?${params.toString()}`)
    },

    query: (request) => requestJson<QueryResponse>('/query', {
      method: 'POST',
      body: JSON.stringify({
        sql: request.sql,
        mode: request.mode,
        confirm_write: request.confirm_write,
        max_rows: Math.min(1000, Math.max(1, Math.trunc(request.max_rows ?? 500))),
        reveal: request.reveal === true,
      }),
    }),

    export: (request) => {
      const fallback = `${'table' in request ? request.table : 'query'}.${request.format}`
      return requestBlob('/export', { method: 'POST', body: JSON.stringify(request) }, fallback)
    },

    backups: async () => (await requestJson<BackupsResponse>('/backups')).backups,

    createBackup: () => requestJson<Backup>('/backups', { method: 'POST' }),

    backupDownloadUrl: (id) => `${BASE}/backups/${encode(id)}/download`,
  }
}

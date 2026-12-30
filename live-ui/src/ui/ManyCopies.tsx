import { useCallback, useEffect, useRef, useState } from 'react'
import { toast } from '@/app/toast'
import { csrfHeader } from '@/library/csrf'
import { CLIENT_ID } from '@/library/client-id'
import type { QueueResult } from '@/library/types'

type Group = 'books' | 'gutenberg' | 'articles'

type Row = {
  source: 'manycopies'
  kind: 'book' | 'pg' | 'article'
  key: string
  title: string
  author: string
  year: string
  lang: string
  format: string
  bytes: number
  doi: string
  local?: { state: string }
}

type Page = {
  state: string
  cached_at: string | null
  group: Group
  q: string
  offset: number
  next_offset: number | null
  more: boolean
  rows: Row[]
  notice: string | null
}

type Status = { enabled: boolean; downloads_enabled: boolean; available: string }

type Props = {
  query: string
  onQueued: (made: QueueResult, title: string) => void
  onCount?: (count: number) => void
}

const TABS: { id: Group; label: string }[] = [
  { id: 'books', label: 'Books' },
  { id: 'gutenberg', label: 'Gutenberg' },
  { id: 'articles', label: 'Articles' },
]

const sizeOf = (bytes: number) => (bytes <= 0 ? '' : bytes >= 1048576 ? `${(bytes / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`)

export function ManyCopies({ query, onQueued, onCount }: Props) {
  const [status, setStatus] = useState<Status | null>(null)
  const [group, setGroup] = useState<Group>('books')
  const [offset, setOffset] = useState(0)
  const [page, setPage] = useState<Page | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [tick, setTick] = useState(0)
  const countRef = useRef(onCount)

  useEffect(() => {
    countRef.current = onCount
  }, [onCount])

  useEffect(() => {
    let alive = true
    fetch('/api/live/manycopies/status', { cache: 'no-store', credentials: 'same-origin', headers: { Accept: 'application/json' } })
      .then((res) => (res.ok ? res.json() : null))
      .then((value) => {
        if (alive) setStatus(value && typeof value.enabled === 'boolean' ? value : null)
      })
      .catch(() => {
        if (alive) setStatus(null)
      })
    return () => {
      alive = false
    }
  }, [])

  useEffect(() => {
    setOffset(0)
  }, [query, group])

  useEffect(() => {
    if (!status?.enabled || !query.trim()) {
      setPage(null)
      setError(null)
      setLoading(false)
      countRef.current?.(0)
      return
    }
    const ctrl = new AbortController()
    setLoading(true)
    const params = new URLSearchParams({ q: query, group, offset: String(offset) })
    if (tick) params.set('refresh', '1')
    fetch('/api/live/manycopies/search?' + params.toString(), {
      cache: 'no-store',
      credentials: 'same-origin',
      signal: ctrl.signal,
      headers: { Accept: 'application/json', 'X-Swarmholler-Client': CLIENT_ID },
    })
      .then(async (res) => {
        const body = await res.json().catch(() => null)
        if (!res.ok) throw new Error(body?.error?.message || 'Many Copies did not answer.')
        return body as Page
      })
      .then((body) => {
        setPage(body)
        setError(null)
        countRef.current?.(body.rows.length)
      })
      .catch((err: Error) => {
        if (ctrl.signal.aborted) return
        setPage(null)
        setError(err?.message || 'Many Copies did not answer.')
        countRef.current?.(0)
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setLoading(false)
      })
    return () => ctrl.abort()
  }, [status?.enabled, query, group, offset, tick])

  const getCopy = useCallback(
    async (row: Row) => {
      if (!status?.downloads_enabled) return
      const id = `${row.kind}:${row.key}`
      setBusy(id)
      try {
        const res = await fetch('/api/jobs', {
          method: 'POST',
          cache: 'no-store',
          credentials: 'same-origin',
          headers: { 'Content-Type': 'application/json', Accept: 'application/json', 'X-Swarmholler-Client': CLIENT_ID, ...csrfHeader() },
          body: JSON.stringify({ mode: 'manycopies', kind: row.kind, key: row.key, title: row.title, confirm: true }),
        })
        const body = await res.json().catch(() => null)
        if (!res.ok) throw new Error(body?.error?.message || 'Many Copies did not accept this download.')
        onQueued({ job_id: body.job.id, already: Boolean(body.reused) }, row.title)
      } catch (err) {
        toast.error(err instanceof Error ? err.message : 'Many Copies did not accept this download.')
      } finally {
        setBusy(null)
      }
    },
    [onQueued, status?.downloads_enabled],
  )

  if (!status?.enabled) return null

  const rows = page?.rows ?? []
  const from = page?.offset ?? 0
  const canPrev = from > 0 && !loading
  const canNext = Boolean(page?.more && page.next_offset != null) && !loading

  return (
    <section className="lane mc-lane" aria-labelledby="mc-title" data-busy={loading || undefined}>
      <header className="mc-head">
        <h3 id="mc-title" className="mc-title">Many Copies</h3>
        <div className="mc-tabs" role="tablist" aria-label="Many Copies catalogue">
          {TABS.map((tab) => (
            <button key={tab.id} type="button" role="tab" aria-selected={group === tab.id} className="mc-tab" onClick={() => setGroup(tab.id)}>
              {tab.label}
            </button>
          ))}
        </div>
        <button type="button" className="mc-refresh" onClick={() => setTick((n) => n + 1)} disabled={loading}>
          Refresh
        </button>
      </header>
      {!query.trim() && <p className="mc-note">Search the catalogue to find books, Gutenberg texts and articles.</p>}
      {query.trim() && loading && !page && <p className="mc-note" role="status">Searching Many Copies…</p>}
      {query.trim() && error && !loading && <p className="mc-error" role="alert">{error}</p>}
      {query.trim() && page && rows.length === 0 && !loading && <p className="mc-note">No Many Copies records on this page.</p>}
      {rows.length > 0 && (
        <ol className="mc-rows" aria-busy={loading}>
          {rows.map((row) => {
            const id = `${row.kind}:${row.key}`
            const canDownload = status.downloads_enabled && row.kind !== 'pg' && row.bytes > 0
            const meta = [row.year, row.lang, row.format.toUpperCase(), sizeOf(row.bytes)].filter(Boolean).join(' · ')
            return (
              <li key={id} className="mc-row">
                <span className="mc-kind">{row.kind === 'pg' ? 'GUTENBERG' : row.kind.toUpperCase()}</span>
                <div className="mc-body">
                  <strong className="mc-row-title">{row.title || row.key}</strong>
                  {row.author && <span className="mc-author">{row.author}</span>}
                  {meta && <span className="mc-meta">{meta}</span>}
                </div>
                <div className="mc-actions">
                  <a className="mc-link" href={`https://manycopies.org/?q=${encodeURIComponent(row.title || row.key)}`} target="_blank" rel="noopener noreferrer">
                    Open
                  </a>
                  {canDownload && (
                    <button type="button" className="mc-get" onClick={() => getCopy(row)} disabled={busy === id}>
                      {busy === id ? 'Waiting…' : 'Get a copy'}
                    </button>
                  )}
                </div>
              </li>
            )
          })}
        </ol>
      )}
      {query.trim() && page && (page.more || from > 0) && (
        <footer className="mc-foot">
          <button type="button" className="mc-page" onClick={() => setOffset(Math.max(0, from - 20))} disabled={!canPrev}>Previous</button>
          <span className="mc-count">Showing {rows.length} from {from + 1}</span>
          <button type="button" className="mc-page" onClick={() => page.next_offset != null && setOffset(page.next_offset)} disabled={!canNext}>Next</button>
        </footer>
      )}
    </section>
  )
}

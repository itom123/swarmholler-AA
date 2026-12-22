import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { LiveApi, LiveError, LiveErrorCode, LiveRow, LiveSearchResult, LiveStatus } from './live-types'

const NOTICE_KEY = 'babel.live.privacy.v1'
/** Status is re-read on these occasions so a passing state (a running download, a used-up allowance) never sticks. */
const STATUS_POLL_MS = 60_000
const STATUS_FOCUS_MIN_MS = 15_000
const STATUS_AFTER_QUEUE_MS = 8_000
/** An older library host answers "busy" while another download runs. Nothing was downloaded, so retrying is safe. */
const BUSY_RETRY_MS = 3_000
const BUSY_RETRIES = 6
const sleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms))

export type LiveViewError = { code: LiveErrorCode | 'unavailable'; retryAfter?: number }

function codeOf(error: unknown): LiveViewError {
  const value = error as LiveError | undefined
  return { code: value?.liveCode ?? 'unavailable', retryAfter: value?.retryAfter }
}
function hasNotice(): boolean { try { return localStorage.getItem(NOTICE_KEY) === '1' } catch { return false } }
function saveNotice(): void { try { localStorage.setItem(NOTICE_KEY, '1') } catch { /* session only */ } }

export function useLiveZ(api: LiveApi, query: string) {
  const normalisedQuery = query.replace(/\s+/g, ' ').trim()
  const queryRef = useRef(normalisedQuery)
  queryRef.current = normalisedQuery
  const [status, setStatus] = useState<LiveStatus | null>(null)
  const [started, setStarted] = useState(false)
  const [rows, setRows] = useState<LiveRow[]>([])
  const [result, setResult] = useState<LiveSearchResult | null>(null)
  const [loading, setLoading] = useState(false)
  const [refreshing, setRefreshing] = useState(false)
  const [paging, setPaging] = useState(false)
  const [error, setError] = useState<LiveViewError | null>(null)
  const [selected, setSelected] = useState<LiveRow | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [detailUnavailable, setDetailUnavailable] = useState(false)
  const [confirming, setConfirming] = useState<LiveRow | null>(null)
  const [queued, setQueued] = useState<{ job_id: string; already?: boolean; title: string } | null>(null)
  const [queueing, setQueueing] = useState(false)
  const [slotRetrying, setSlotRetrying] = useState(false)
  const [queueError, setQueueError] = useState<LiveViewError | null>(null)
  const [openingLocal, setOpeningLocal] = useState(false)
  const [showPrivacy, setShowPrivacy] = useState(false)
  const request = useRef<AbortController | null>(null)
  const mounted = useRef(true)
  const pendingBegin = useRef(false)
  const statusAt = useRef(0)

  const loadStatus = useCallback(async () => {
    statusAt.current = Date.now()
    try { const next = await api.status(); if (mounted.current) setStatus(next) }
    catch {
      // Keep the last good status on a transient failure; only fall back when there is none.
      if (mounted.current) setStatus((previous) => previous ?? { search_enabled: false, downloads_enabled: false, available: 'unavailable', quota: 'unknown' })
    }
  }, [api])

  useEffect(() => {
    mounted.current = true
    void loadStatus()
    return () => { mounted.current = false; request.current?.abort() }
  }, [loadStatus])

  useEffect(() => {
    if (!started) return
    const visible = () => typeof document === 'undefined' || document.visibilityState !== 'hidden'
    const onFocus = () => { if (visible() && Date.now() - statusAt.current >= STATUS_FOCUS_MIN_MS) void loadStatus() }
    const timer = window.setInterval(() => { if (visible()) void loadStatus() }, STATUS_POLL_MS)
    window.addEventListener('focus', onFocus)
    document.addEventListener('visibilitychange', onFocus)
    return () => { window.clearInterval(timer); window.removeEventListener('focus', onFocus); document.removeEventListener('visibilitychange', onFocus) }
  }, [started, loadStatus])

  /** One page of live results replaces the cards on screen (pages, not an endless list). */
  const runSearch = useCallback(async (page: number, refresh: boolean, flip = false) => {
    if (!queryRef.current) return
    request.current?.abort()
    const controller = new AbortController(); request.current = controller
    setError(null)
    if (flip) setPaging(true); else if (rows.length > 0) setRefreshing(true); else setLoading(true)
    try {
      const next = await api.search({ q: queryRef.current, page, refresh, signal: controller.signal })
      if (!mounted.current) return
      setResult(next)
      setRows(next.rows)
    } catch (err) {
      if (controller.signal.aborted) return
      if (mounted.current) setError(codeOf(err))
    } finally {
      if (mounted.current && request.current === controller) { setLoading(false); setRefreshing(false); setPaging(false) }
    }
  }, [api, rows.length])

  const begin = useCallback(() => {
    if (!queryRef.current) return
    if (!status) { pendingBegin.current = true; return }
    if (status.search_enabled !== true) return
    pendingBegin.current = false
    setStarted(true); setQueued(null); setQueueError(null)
    if (!hasNotice()) setShowPrivacy(true)
    void runSearch(1, false)
    void loadStatus()
  }, [runSearch, loadStatus, status?.search_enabled])

  useEffect(() => {
    if (status && pendingBegin.current) {
      pendingBegin.current = false
      if (status.search_enabled) {
        setStarted(true); setQueued(null); setQueueError(null)
        if (!hasNotice()) setShowPrivacy(true)
        void runSearch(1, false)
      }
    }
  }, [status, runSearch])

  const refresh = useCallback(() => { if (!started) setStarted(true); setQueueError(null); void runSearch(result?.page ?? 1, true); void loadStatus() }, [runSearch, loadStatus, started, result?.page])
  const goPage = useCallback((dir: number) => {
    if (!result || paging || loading) return
    const next = result.page + dir
    if (next < 1 || next > result.total_pages) return
    void runSearch(next, false, true)
  }, [paging, loading, result, runSearch])

  const openRow = useCallback(async (row: LiveRow) => {
    setSelected(row); setDetailUnavailable(false); setQueueError(null)
    setDetailLoading(true)
    try { const next = await api.book(row.id); if (!mounted.current) return; setSelected(next); setRows((previous) => previous.map((item) => item.id === next.id ? next : item)) }
    catch { if (mounted.current) setDetailUnavailable(true) }
    finally { if (mounted.current) setDetailLoading(false) }
  }, [api])
  const closeRow = useCallback(() => { setSelected(null); setConfirming(null); setQueueError(null) }, [])
  const askFetch = useCallback((row: LiveRow) => { setQueueError(null); setQueued(null); setConfirming(row) }, [])
  const cancelFetch = useCallback(() => { if (!queueing) setConfirming(null) }, [queueing])
  const confirmFetch = useCallback(async () => {
    if (!confirming || queueing) return
    const row = confirming
    setQueueing(true); setQueueError(null)
    try {
      let next: { job_id: string; already?: boolean } | null = null
      for (let attempt = 0; ; attempt++) {
        try { next = await api.queueLive(row); break }
        catch (err) {
          if (codeOf(err).code !== 'busy' || attempt >= BUSY_RETRIES || !mounted.current) throw err
          setSlotRetrying(true)
          await sleep(BUSY_RETRY_MS)
        }
      }
      if (!mounted.current) return
      setQueued({ ...next, title: row.title }); setConfirming(null)
      void loadStatus()
      // The allowance moves when the job actually starts; read it again shortly after.
      window.setTimeout(() => { if (mounted.current) void loadStatus() }, STATUS_AFTER_QUEUE_MS)
    }
    catch (err) { if (mounted.current) { setQueueError(codeOf(err)); setConfirming(null); void loadStatus() } }
    finally { if (mounted.current) { setQueueing(false); setSlotRetrying(false) } }
  }, [api, confirming, queueing, loadStatus])

  const openLocal = useCallback(async (row: LiveRow) => {
    if (openingLocal) return
    setOpeningLocal(true); setQueueError(null)
    try {
      const opened = await api.openSaved(row)
      if (!opened) {
        const next = await api.queueLocal(row)
        if (mounted.current) setQueued({ ...next, title: row.title })
      }
    } catch (err) { if (mounted.current) setQueueError(codeOf(err)) }
    finally { if (mounted.current) setOpeningLocal(false) }
  }, [api, openingLocal])

  const dismissPrivacy = useCallback(() => { saveNotice(); setShowPrivacy(false) }, [])

  return useMemo(() => ({
    query: normalisedQuery, status, started, rows, result, loading, refreshing, paging, error,
    selected, detailLoading, detailUnavailable, confirming, queued, queueing, slotRetrying, queueError, openingLocal, showPrivacy,
    begin, refresh, goPage, openRow, closeRow, askFetch, cancelFetch, confirmFetch, openLocal, dismissPrivacy,
  }), [normalisedQuery, status, started, rows, result, loading, refreshing, paging, error, selected, detailLoading, detailUnavailable, confirming, queued, queueing, slotRetrying, queueError, openingLocal, showPrivacy, begin, refresh, goPage, openRow, closeRow, askFetch, cancelFetch, confirmFetch, openLocal, dismissPrivacy])
}

export type LiveLookup = ReturnType<typeof useLiveZ>

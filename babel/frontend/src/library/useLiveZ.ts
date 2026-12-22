import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { LiveApi, LiveError, LiveErrorCode, LiveRow, LiveSearchResult, LiveStatus } from './live-types'

const NOTICE_KEY = 'babel.live.privacy.v1'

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
  const [loadingMore, setLoadingMore] = useState(false)
  const [error, setError] = useState<LiveViewError | null>(null)
  const [selected, setSelected] = useState<LiveRow | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [detailUnavailable, setDetailUnavailable] = useState(false)
  const [confirming, setConfirming] = useState<LiveRow | null>(null)
  const [queued, setQueued] = useState<{ job_id: string; already?: boolean; title: string } | null>(null)
  const [queueing, setQueueing] = useState(false)
  const [queueError, setQueueError] = useState<LiveViewError | null>(null)
  const [openingLocal, setOpeningLocal] = useState(false)
  const [showPrivacy, setShowPrivacy] = useState(false)
  const request = useRef<AbortController | null>(null)
  const mounted = useRef(true)
  const pendingBegin = useRef(false)

  const loadStatus = useCallback(async () => {
    try { const next = await api.status(); if (mounted.current) setStatus(next) }
    catch { if (mounted.current) setStatus({ search_enabled: false, downloads_enabled: false, available: 'unavailable', quota: 'unknown' }) }
  }, [api])

  useEffect(() => {
    mounted.current = true
    void loadStatus()
    return () => { mounted.current = false; request.current?.abort() }
  }, [loadStatus])

  const runSearch = useCallback(async (page: number, refresh: boolean) => {
    if (!queryRef.current) return
    request.current?.abort()
    const controller = new AbortController(); request.current = controller
    const more = page > 1
    setError(null)
    if (more) setLoadingMore(true); else if (rows.length > 0) setRefreshing(true); else setLoading(true)
    try {
      const next = await api.search({ q: queryRef.current, page, refresh, signal: controller.signal })
      if (!mounted.current) return
      setResult(next)
      setRows((previous) => more ? [...previous, ...next.rows] : next.rows)
    } catch (err) {
      if (controller.signal.aborted) return
      if (mounted.current) setError(codeOf(err))
    } finally {
      if (!mounted.current) return
      setLoading(false); setRefreshing(false); setLoadingMore(false)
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
  }, [runSearch, status?.search_enabled])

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

  const refresh = useCallback(() => { if (!started) setStarted(true); void runSearch(1, true) }, [runSearch, started])
  const loadMore = useCallback(() => { if (!result || loadingMore || result.page >= result.total_pages) return; void runSearch(result.page + 1, false) }, [loadingMore, result, runSearch])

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
    setQueueing(true); setQueueError(null)
    try { const next = await api.queueLive(confirming); if (!mounted.current) return; setQueued({ ...next, title: confirming.title }); setConfirming(null); void loadStatus() }
    catch (err) { if (mounted.current) { setQueueError(codeOf(err)); setConfirming(null) } }
    finally { if (mounted.current) setQueueing(false) }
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
    query: normalisedQuery, status, started, rows, result, loading, refreshing, loadingMore, error,
    selected, detailLoading, detailUnavailable, confirming, queued, queueing, queueError, openingLocal, showPrivacy,
    begin, refresh, loadMore, openRow, closeRow, askFetch, cancelFetch, confirmFetch, openLocal, dismissPrivacy,
  }), [normalisedQuery, status, started, rows, result, loading, refreshing, loadingMore, error, selected, detailLoading, detailUnavailable, confirming, queued, queueing, queueError, openingLocal, showPrivacy, begin, refresh, loadMore, openRow, closeRow, askFetch, cancelFetch, confirmFetch, openLocal, dismissPrivacy])
}

export type LiveLookup = ReturnType<typeof useLiveZ>

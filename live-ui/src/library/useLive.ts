import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { Adapter, LiveAdmin, LiveError, LiveErrorCode, LiveRow, LiveSearchResult, LiveStatus, QueueResult } from './types'

const NOTICE_KEY = 'swarmholler.live.privacy.v1'

export type LiveViewError = {
  code: LiveErrorCode | 'unavailable'
  retryAfter?: number
}

export type LiveLookup = {
  query: string
  status: LiveStatus | null
  statusLoading: boolean
  started: boolean
  rows: LiveRow[]
  result: LiveSearchResult | null
  loading: boolean
  refreshing: boolean
  loadingMore: boolean
  error: LiveViewError | null
  selected: LiveRow | null
  detailLoading: boolean
  detailUnavailable: boolean
  confirming: LiveRow | null
  queued: QueueResult | null
  queueing: boolean
  queueError: LiveViewError | null
  showPrivacy: boolean
  adminOpen: boolean
  admin: LiveAdmin | null
  adminLoading: boolean
  adminError: LiveViewError | null
  begin: () => void
  refresh: () => void
  loadMore: () => void
  openRow: (row: LiveRow) => void
  closeRow: () => void
  askFetch: (row: LiveRow) => void
  cancelFetch: () => void
  confirmFetch: () => Promise<void>
  dismissPrivacy: () => void
  openAdmin: () => void
  closeAdmin: () => void
  updateSettings: (settings: Partial<Pick<LiveAdmin, 'search_enabled' | 'downloads_enabled' | 'auto_fallback' | 'per_client_daily_downloads'>>) => Promise<void>
  checkAdmin: () => Promise<void>
  clearCache: () => Promise<void>
}

function codeOf(error: unknown): LiveViewError {
  const value = error as LiveError | undefined
  return { code: value?.liveCode ?? 'unavailable', retryAfter: value?.retryAfter }
}

function hasNotice(): boolean {
  try {
    return localStorage.getItem(NOTICE_KEY) === '1'
  } catch {
    return false
  }
}

function saveNotice(): void {
  try {
    localStorage.setItem(NOTICE_KEY, '1')
  } catch {
    /* A notice that cannot be persisted can still be dismissed for this session. */
  }
}

export function useLive(adapter: Adapter, query: string, previewName?: string): LiveLookup {
  const normalisedQuery = query.replace(/\s+/g, ' ').trim()
  const queryRef = useRef(normalisedQuery)
  queryRef.current = normalisedQuery
  const [status, setStatus] = useState<LiveStatus | null>(null)
  const [statusLoading, setStatusLoading] = useState(false)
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
  const [queued, setQueued] = useState<QueueResult | null>(null)
  const [queueing, setQueueing] = useState(false)
  const [queueError, setQueueError] = useState<LiveViewError | null>(null)
  const [showPrivacy, setShowPrivacy] = useState(false)
  const [adminOpen, setAdminOpen] = useState(false)
  const [admin, setAdmin] = useState<LiveAdmin | null>(null)
  const [adminLoading, setAdminLoading] = useState(false)
  const [adminError, setAdminError] = useState<LiveViewError | null>(null)
  const request = useRef<AbortController | null>(null)
  const mounted = useRef(true)

  const loadStatus = useCallback(async () => {
    if (!adapter.liveStatus) return
    setStatusLoading(true)
    try {
      const next = await adapter.liveStatus()
      if (mounted.current) setStatus(next)
    } catch (err) {
      if (mounted.current) setStatus({ search_enabled: false, downloads_enabled: false, available: 'unavailable', quota: 'unknown', admin: false })
    } finally {
      if (mounted.current) setStatusLoading(false)
    }
  }, [adapter])

  useEffect(() => {
    mounted.current = true
    void loadStatus()
    return () => {
      mounted.current = false
      request.current?.abort()
    }
  }, [loadStatus])

  const runSearch = useCallback(async (page: number, refresh: boolean) => {
    if (!adapter.liveSearch || !queryRef.current) return
    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    const more = page > 1
    setError(null)
    if (more) setLoadingMore(true)
    else if (rows.length > 0) setRefreshing(true)
    else setLoading(true)
    try {
      const next = await adapter.liveSearch({ q: queryRef.current, page, refresh, signal: controller.signal })
      if (!mounted.current) return
      setResult(next)
      setRows((previous) => page > 1 ? [...previous, ...next.rows] : next.rows)
    } catch (err) {
      if (controller.signal.aborted) return
      if (mounted.current) setError(codeOf(err))
    } finally {
      if (!mounted.current) return
      setLoading(false)
      setRefreshing(false)
      setLoadingMore(false)
    }
  }, [adapter, rows.length])

  const begin = useCallback(() => {
    if (!queryRef.current || status?.search_enabled !== true) return
    setStarted(true)
    if (!hasNotice()) setShowPrivacy(true)
    void runSearch(1, false)
  }, [runSearch, status?.search_enabled])

  const refresh = useCallback(() => {
    if (!started) setStarted(true)
    void runSearch(1, true)
  }, [runSearch, started])

  const loadMore = useCallback(() => {
    if (!result || loadingMore || result.page >= result.total_pages) return
    void runSearch(result.page + 1, false)
  }, [loadingMore, result, runSearch])

  const openRow = useCallback(async (row: LiveRow) => {
    setSelected(row)
    setDetailUnavailable(false)
    if (!adapter.liveBook) return
    setDetailLoading(true)
    try {
      const next = await adapter.liveBook(row.id)
      if (!mounted.current) return
      setSelected(next)
      setRows((previous) => previous.map((item) => item.id === next.id ? next : item))
    } catch {
      if (mounted.current) setDetailUnavailable(true)
    } finally {
      if (mounted.current) setDetailLoading(false)
    }
  }, [adapter])

  const closeRow = useCallback(() => {
    setSelected(null)
    setConfirming(null)
    setQueueError(null)
  }, [])

  const askFetch = useCallback((row: LiveRow) => {
    setQueueError(null)
    setConfirming(row)
  }, [])

  const cancelFetch = useCallback(() => {
    if (!queueing) setConfirming(null)
  }, [queueing])

  const confirmFetch = useCallback(async () => {
    if (!confirming || !adapter.queueLive || queueing) return
    setQueueing(true)
    setQueueError(null)
    try {
      const next = await adapter.queueLive(confirming)
      if (!mounted.current) return
      setQueued(next)
      setConfirming(null)
    } catch (err) {
      if (mounted.current) setQueueError(codeOf(err))
    } finally {
      if (mounted.current) setQueueing(false)
    }
  }, [adapter, confirming, queueing])

  const dismissPrivacy = useCallback(() => {
    saveNotice()
    setShowPrivacy(false)
  }, [])

  const openAdmin = useCallback(() => {
    if (!status?.admin || !adapter.adminLive) return
    setAdminOpen(true)
    setAdminLoading(true)
    setAdminError(null)
    void adapter.adminLive().then(
      (next) => { if (mounted.current) setAdmin(next) },
      (err) => { if (mounted.current) setAdminError(codeOf(err)) },
    ).finally(() => { if (mounted.current) setAdminLoading(false) })
  }, [adapter, status?.admin])

  const closeAdmin = useCallback(() => setAdminOpen(false), [])

  const updateSettings = useCallback(async (settings: Partial<Pick<LiveAdmin, 'search_enabled' | 'downloads_enabled' | 'auto_fallback' | 'per_client_daily_downloads'>>) => {
    if (!adapter.updateLiveSettings) return
    setAdminLoading(true)
    setAdminError(null)
    try {
      const next = await adapter.updateLiveSettings(settings)
      if (mounted.current) {
        setAdmin(next)
        setStatus((current) => current ? { ...current, search_enabled: next.search_enabled, downloads_enabled: next.downloads_enabled } : current)
      }
    } catch (err) {
      if (mounted.current) setAdminError(codeOf(err))
    } finally {
      if (mounted.current) setAdminLoading(false)
    }
  }, [adapter])

  const checkAdmin = useCallback(async () => {
    if (!adapter.checkLive) return
    setAdminLoading(true)
    setAdminError(null)
    try {
      const next = await adapter.checkLive()
      if (mounted.current) setAdmin(next)
    } catch (err) {
      if (mounted.current) setAdminError(codeOf(err))
    } finally {
      if (mounted.current) setAdminLoading(false)
    }
  }, [adapter])

  const clearCache = useCallback(async () => {
    if (!adapter.clearLiveCache) return
    setAdminLoading(true)
    setAdminError(null)
    try {
      const next = await adapter.clearLiveCache()
      if (mounted.current) {
        setAdmin(next)
        setRows([])
        setResult(null)
      }
    } catch (err) {
      if (mounted.current) setAdminError(codeOf(err))
    } finally {
      if (mounted.current) setAdminLoading(false)
    }
  }, [adapter])

  useEffect(() => {
    if (!previewName || statusLoading || !normalisedQuery) return
    if (!previewName.startsWith('live-') || previewName === 'live-off') return
    if (previewName === 'live-admin') {
      openAdmin()
      return
    }
    if (!started && status?.search_enabled) begin()
  }, [begin, normalisedQuery, openAdmin, previewName, started, status?.search_enabled, statusLoading])

  useEffect(() => {
    if (!previewName || !started || loading || rows.length === 0) return
    if (previewName === 'live-detail' && !selected) void openRow(rows[0])
    if (previewName === 'live-confirm' && !confirming && !selected) void openRow(rows[0])
    if (previewName === 'live-confirm' && selected && !confirming) askFetch(selected)
  }, [askFetch, confirming, loading, openRow, previewName, rows, selected, started])

  return useMemo(() => ({
    query: normalisedQuery, status, statusLoading, started, rows, result, loading, refreshing, loadingMore, error,
    selected, detailLoading, detailUnavailable, confirming, queued, queueing, queueError, showPrivacy, adminOpen,
    admin, adminLoading, adminError, begin, refresh, loadMore, openRow, closeRow, askFetch, cancelFetch,
    confirmFetch, dismissPrivacy, openAdmin, closeAdmin, updateSettings, checkAdmin, clearCache,
  }), [admin, adminError, adminLoading, adminOpen, askFetch, begin, cancelFetch, checkAdmin, clearCache, closeAdmin, closeRow, confirmFetch, confirming, detailLoading, detailUnavailable, dismissPrivacy, error, loadMore, loading, loadingMore, openAdmin, openRow, queueError, queueing, queued, refresh, refreshing, result, rows, showPrivacy, started, status, statusLoading, updateSettings, normalisedQuery])
}

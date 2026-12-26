import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { isSaved, type Deed } from './found'
import type { FoundDetails } from './found-name'
import type { LiveApi, LiveError, LiveErrorCode, LiveRow, LiveSearchResult, LiveStatus } from './live-types'
import type { QueueResult } from './types'

const NOTICE_KEY = 'babel.live.privacy.v1'
const STATUS_POLL_MS = 60_000
const STATUS_FOCUS_MIN_MS = 15_000
const STATUS_AFTER_QUEUE_MS = 8_000
const BUSY_RETRY_MS = 3_000
const BUSY_RETRIES = 6
const sleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms))

export type LiveViewError = { code: LiveErrorCode | 'unavailable'; retryAfter?: number }
export type Order = 'busy' | LiveViewError

function codeOf(error: unknown): LiveViewError {
  const value = error as LiveError | undefined
  return { code: value?.liveCode ?? 'unavailable', retryAfter: value?.retryAfter }
}
async function patiently<T>(work: () => Promise<T>, onWait?: () => void): Promise<T> {
  for (let attempt = 0; ; attempt++) {
    try { return await work() }
    catch (error) {
      if (codeOf(error).code !== 'busy' || attempt >= BUSY_RETRIES) throw error
      onWait?.()
      await sleep(BUSY_RETRY_MS)
    }
  }
}
function hasNotice(): boolean { try { return localStorage.getItem(NOTICE_KEY) === '1' } catch { return false } }
function saveNotice(): void { try { localStorage.setItem(NOTICE_KEY, '1') } catch { } }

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
  const [confirming, setConfirming] = useState<{ row: LiveRow; deed: Deed } | null>(null)
  const [queued, setQueued] = useState<QueueResult & { title: string } | null>(null)
  const [orders, setOrders] = useState<Record<string, Order>>({})
  const [queueing, setQueueing] = useState(false)
  const [slotRetrying, setSlotRetrying] = useState(false)
  const [queueError, setQueueError] = useState<LiveViewError | null>(null)
  const [openingLocal, setOpeningLocal] = useState(false)
  const [showPrivacy, setShowPrivacy] = useState(false)
  const request = useRef<AbortController | null>(null)
  const pendingBegin = useRef(false)
  const statusAt = useRef(0)

  const loadStatus = useCallback(async () => {
    statusAt.current = Date.now()
    try { setStatus(await api.status()) }
    catch { setStatus((previous) => previous ?? { search_enabled: false, downloads_enabled: false, available: 'unavailable', quota: 'unknown' }) }
  }, [api])

  const lookAgain = useCallback(() => {
    void loadStatus()
    window.setTimeout(() => void loadStatus(), STATUS_AFTER_QUEUE_MS)
  }, [loadStatus])

  useEffect(() => { void loadStatus() }, [loadStatus])

  useEffect(() => {
    if (!started) return
    const visible = () => typeof document === 'undefined' || document.visibilityState !== 'hidden'
    const onFocus = () => { if (visible() && Date.now() - statusAt.current >= STATUS_FOCUS_MIN_MS) void loadStatus() }
    const timer = window.setInterval(() => { if (visible()) void loadStatus() }, STATUS_POLL_MS)
    window.addEventListener('focus', onFocus)
    document.addEventListener('visibilitychange', onFocus)
    return () => { window.clearInterval(timer); window.removeEventListener('focus', onFocus); document.removeEventListener('visibilitychange', onFocus) }
  }, [started, loadStatus])

  const runSearch = useCallback(async (page: number, refresh: boolean, flip = false) => {
    if (!queryRef.current) return
    request.current?.abort()
    const controller = new AbortController(); request.current = controller
    setError(null)
    setOrders((all) => Object.fromEntries(Object.entries(all).filter(([, order]) => order === 'busy')))
    if (flip) setPaging(true); else if (rows.length > 0) setRefreshing(true); else setLoading(true)
    try {
      const next = await api.search({ q: queryRef.current, page, refresh, signal: controller.signal })
      if (controller.signal.aborted) return
      setResult(next)
      setRows(next.rows)
    } catch (err) {
      if (controller.signal.aborted) return
      setError(codeOf(err))
    } finally {
      if (request.current === controller) { setLoading(false); setRefreshing(false); setPaging(false) }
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
  const reset = useCallback(() => {
    request.current?.abort()
    pendingBegin.current = false
    setStarted(false); setRows([]); setResult(null); setError(null); setQueueError(null)
    setLoading(false); setRefreshing(false); setPaging(false)
  }, [])
  const goPage = useCallback((dir: number) => {
    if (!result || paging || loading) return
    const next = result.page + dir
    if (next < 1 || next > result.total_pages) return
    void runSearch(next, false, true)
  }, [paging, loading, result, runSearch])

  const openRow = useCallback(async (row: LiveRow) => {
    setSelected(row); setQueueError(null)
    setDetailLoading(true)
    try { const next = await api.book(row.id); setSelected((current) => (current?.id === row.id ? next : current)); setRows((previous) => previous.map((item) => item.id === next.id ? next : item)) }
    catch { }
    finally { setDetailLoading(false) }
  }, [api])
  const closeRow = useCallback(() => setSelected(null), [])
  const askFetch = useCallback((row: LiveRow, deed: Deed = 'download') => { setQueueError(null); setQueued(null); setSelected(null); setConfirming({ row, deed }) }, [])
  const cancelFetch = useCallback(() => { if (!queueing) setConfirming(null) }, [queueing])
  const confirmFetch = useCallback(async () => {
    if (!confirming || queueing) return
    const { row } = confirming
    setQueueing(true); setQueueError(null)
    try {
      const next = await patiently(() => api.queueLive(row), () => setSlotRetrying(true))
      setQueued({ ...next, title: row.title }); setConfirming(null)
      lookAgain()
    }
    catch (err) { setQueueError(codeOf(err)); setConfirming(null); void loadStatus() }
    finally { setQueueing(false); setSlotRetrying(false) }
  }, [api, confirming, queueing, loadStatus, lookAgain])

  const mark = useCallback((row: LiveRow, order?: Order) => setOrders(({ [row.id]: _, ...rest }) => (order ? { ...rest, [row.id]: order } : rest)), [])
  const fetchNow = useCallback(async (row: LiveRow, details: FoundDetails): Promise<QueueResult | null> => {
    mark(row, 'busy')
    try {
      const made = await (isSaved(row) ? api.queueLocal(row, details) : patiently(() => api.queueLive(row, details)))
      mark(row)
      return made
    } catch (err) {
      mark(row, codeOf(err))
      return null
    } finally { lookAgain() }
  }, [api, mark, lookAgain])

  const openLocal = useCallback(async (row: LiveRow) => {
    if (openingLocal) return
    setOpeningLocal(true); setQueueError(null)
    try {
      const opened = await api.openSaved(row)
      if (!opened) {
        const next = await api.queueLocal(row)
        setQueued({ ...next, title: row.title })
      }
    } catch (err) { setQueueError(codeOf(err)) }
    finally { setOpeningLocal(false) }
  }, [api, openingLocal])

  const dismissPrivacy = useCallback(() => { saveNotice(); setShowPrivacy(false) }, [])

  return useMemo(() => ({
    query: normalisedQuery, status, started, rows, result, loading, refreshing, paging, error,
    selected, detailLoading, confirming, queued, orders, queueing, slotRetrying, queueError, openingLocal, showPrivacy,
    begin, refresh, reset, goPage, openRow, closeRow, askFetch, cancelFetch, confirmFetch, fetchNow, mark, lookAgain, openLocal, dismissPrivacy,
  }), [normalisedQuery, status, started, rows, result, loading, refreshing, paging, error, selected, detailLoading, confirming, queued, orders, queueing, slotRetrying, queueError, openingLocal, showPrivacy, begin, refresh, reset, goPage, openRow, closeRow, askFetch, cancelFetch, confirmFetch, fetchNow, mark, lookAgain, openLocal, dismissPrivacy])
}

export type LiveLookup = ReturnType<typeof useLiveZ>

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { ProQuestApi, ProQuestError, ProQuestPage, ProQuestRow, ProQuestStatus } from './proquest.ts'
import type { QueueResult } from './types.ts'

const OFF: ProQuestStatus = { search: false, downloads: false }

export function useProQuest(api: ProQuestApi, query: string) {
  const typed = useRef(query)
  typed.current = query.replace(/\s+/g, ' ').trim()
  const [status, setStatus] = useState(OFF)
  const [asked, setAsked] = useState('')
  const [page, setPage] = useState<ProQuestPage | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [orders, setOrders] = useState<Record<string, string>>({})
  const request = useRef<AbortController | null>(null)
  const known = useRef(new Map<string, ProQuestPage>())

  useEffect(() => { void api.status().then(setStatus, () => {}) }, [api])

  const run = useCallback((q: string, wanted: number, refresh = false) => {
    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    const place = `${q} ${wanted}`
    if (refresh) known.current.clear()
    const ready = known.current.get(place)
    setAsked(q)
    setError(null)
    setOrders({})
    setLoading(!ready)
    if (ready) return setPage(ready)
    api.search({ q, page: wanted, refresh, signal: controller.signal }).then(
      (found) => {
        if (controller.signal.aborted) return
        if (found.savedAt === null) known.current.set(place, found)
        setPage(found)
        setLoading(false)
      },
      (failure: ProQuestError) => {
        if (controller.signal.aborted) return
        setPage((shown) => (shown?.page === wanted ? shown : null))
        setError(failure.code)
        setLoading(false)
      },
    )
  }, [api])

  const begin = useCallback(() => {
    if (!typed.current) return
    known.current.clear()
    setPage(null)
    run(typed.current, 1)
  }, [run])
  const reset = useCallback(() => {
    request.current?.abort()
    known.current.clear()
    setAsked('')
    setPage(null)
    setError(null)
    setLoading(false)
  }, [])
  const goTo = useCallback((wanted: number) => run(asked, Math.max(1, wanted)), [asked, run])
  const refresh = useCallback(() => run(asked, page?.page ?? 1, true), [asked, page, run])

  const mark = useCallback((row: ProQuestRow, order?: string) => {
    setOrders(({ [row.doc_id]: _, ...rest }) => (order ? { ...rest, [row.doc_id]: order } : rest))
  }, [])
  const fetchNow = useCallback(async (row: ProQuestRow): Promise<QueueResult | null> => {
    mark(row, 'busy')
    try {
      const made = await api.queue(row)
      mark(row)
      return made
    } catch (failure) {
      mark(row, (failure as ProQuestError).code === 'busy' ? 'full' : (failure as ProQuestError).code)
      return null
    }
  }, [api, mark])

  return useMemo(() => ({
    status, query: asked, started: !!asked, page, loading, error, orders, begin, reset, goTo, refresh, mark, fetchNow,
  }), [status, asked, page, loading, error, orders, begin, reset, goTo, refresh, mark, fetchNow])
}

export type ProQuestLookup = ReturnType<typeof useProQuest>

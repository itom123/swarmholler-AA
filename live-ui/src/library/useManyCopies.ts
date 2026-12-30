import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { CopiesApi, CopiesError, CopiesGroup, CopiesPage, CopiesRow, CopiesStatus } from './copies'
import type { FoundDetails } from './found-name'
import type { QueueResult } from './types'

const FIRST: CopiesGroup = 'books'
const OFF: CopiesStatus = { search: false, downloads: false }

export function useManyCopies(api: CopiesApi, query: string) {
  const typed = useRef(query)
  typed.current = query.replace(/\s+/g, ' ').trim()
  const [status, setStatus] = useState(OFF)
  const [asked, setAsked] = useState('')
  const [group, setGroup] = useState<CopiesGroup>(FIRST)
  const [page, setPage] = useState<CopiesPage | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [orders, setOrders] = useState<Record<string, string>>({})
  const [known] = useState(() => new Map<string, CopiesPage>())
  const request = useRef<AbortController | null>(null)

  useEffect(() => { void api.status().then(setStatus, () => {}) }, [api])

  const run = useCallback((q: string, wanted: CopiesGroup, offset: number, refresh = false) => {
    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    const place = `${wanted} ${offset}`
    if (refresh) known.clear()
    const ready = known.get(place)
    setAsked(q)
    setGroup(wanted)
    setError(null)
    setOrders({})
    setLoading(!ready)
    if (ready) return setPage(ready)
    api.search({ q, group: wanted, offset, refresh, signal: controller.signal }).then(
      (found) => {
        if (controller.signal.aborted) return
        if (found.savedAt === null) known.set(place, found)
        setPage(found)
        setLoading(false)
      },
      (failure: CopiesError) => {
        if (controller.signal.aborted) return
        setPage((shown) => (shown?.group === wanted ? shown : null))
        setError(failure.code)
        setLoading(false)
      },
    )
  }, [api, known])

  const begin = useCallback(() => {
    if (!typed.current) return
    known.clear()
    setPage(null)
    run(typed.current, FIRST, 0)
  }, [known, run])
  const reset = useCallback(() => {
    request.current?.abort()
    known.clear()
    setAsked('')
    setPage(null)
    setError(null)
    setLoading(false)
  }, [known])
  const show = useCallback((wanted: CopiesGroup) => run(asked, wanted, 0), [asked, run])
  const goTo = useCallback((offset: number) => run(asked, group, offset), [asked, group, run])
  const refresh = useCallback(() => run(asked, group, page?.group === group ? page.offset : 0, true), [asked, group, page, run])

  const mark = useCallback((row: CopiesRow, order?: string) => setOrders(({ [row.id]: _, ...rest }) => (order ? { ...rest, [row.id]: order } : rest)), [])
  const fetchNow = useCallback(async (row: CopiesRow, details?: FoundDetails): Promise<QueueResult | null> => {
    mark(row, 'busy')
    try {
      const made = await api.queue(row, details)
      mark(row)
      return made
    } catch (failure) {
      mark(row, (failure as CopiesError).code === 'busy' ? 'full' : (failure as CopiesError).code)
      return null
    }
  }, [api, mark])

  return useMemo(() => ({
    status, query: asked, started: !!asked, group, page, loading, error, orders, begin, reset, show, goTo, refresh, mark, fetchNow,
  }), [status, asked, group, page, loading, error, orders, begin, reset, show, goTo, refresh, mark, fetchNow])
}

export type CopiesLookup = ReturnType<typeof useManyCopies>

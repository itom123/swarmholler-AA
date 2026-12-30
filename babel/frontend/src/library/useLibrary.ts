import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { T } from './copy'
import { createJobPoll } from './jobs'
import { createPageCache } from './page-cache'
import { SECTION_PAGE_SIZE } from './page-size'
import { DEFAULT_SOURCE, hasTerms, type SearchTerms } from './search-address'
import type { FoundDetails } from './found-name'
import type { Action, Adapter, Job, LibraryError, LibraryRecord, RemoteOptions, SearchRequest, SearchResult, Source, SpellSuggestion } from './types'

export type Form = { q: string; title: string; author: string; collection: string; format: string }
export type Params = Omit<SearchRequest, 'page' | 'signal'>
export type Phase = 'initial' | 'searching' | 'results' | 'none' | 'error'
export type FailKind = 'search' | 'offline' | 'remote'
export type ActState = { state: 'busy' | 'queued' | 'error'; tone?: 'ok' | 'have' | 'crit'; note?: string }

export type View = {
  phase: Phase
  paging: boolean
  early: boolean
  shown: Params | null
  shownKey: string | null
  items: LibraryRecord[]
  page: number
  pageSize: number
  hasMore: boolean
  remote: boolean
  fail: FailKind | null
  refusal: { status: number; text: string } | null
}

const START: View = { phase: 'initial', paging: false, early: false, shown: null, shownKey: null, items: [], page: 1, pageSize: SECTION_PAGE_SIZE, hasMore: false, remote: false, fail: null, refusal: null }

const SOURCES_RETRY_MS = 1000
const SOURCES_RETRY_MAX_MS = 15_000

const norm = (s: string) => s.replace(/\s+/g, ' ').trim()

export const keyOf = (p: Params) => [p.source, p.q.toLowerCase(), p.title.toLowerCase(), p.author.toLowerCase(), p.collection, p.format].join('\u0001')
const pageKey = (p: Params, page: number) => `${keyOf(p)}\u0001${page}`

const FALLBACK: Source = { code: DEFAULT_SOURCE, label: 'All local', kind: 'aggregate', queryLabel: 'Title, author or identifier', description: '', examples: [] }

const shownAs = (p: Params, res: SearchResult): View => ({
  phase: res.items.length ? 'results' : 'none', paging: false, early: false, shown: p, shownKey: keyOf(p), items: res.items,
  page: res.page, pageSize: res.page_size, hasMore: res.has_more, remote: res.remote, fail: null, refusal: null,
})

export function useLibrary(adapter: Adapter) {
  const [sources, setSources] = useState<Source[]>([])
  const [remoteOptions, setRemoteOptions] = useState<RemoteOptions>({ collection: [], format: [] })
  const [source, setSource] = useState(DEFAULT_SOURCE)
  const [form, setForm] = useState<Form>({ q: '', title: '', author: '', collection: '', format: '' })
  const [view, setView] = useState<View>(START)
  const [acts, setActs] = useState<Record<string, ActState>>({})
  const [jobs, setJobs] = useState<Job[]>([])
  const [online, setOnline] = useState(true)
  const [ready, setReady] = useState(false)
  const [suggestion, setSuggestion] = useState<{ key: string; s: SpellSuggestion } | null>(null)
  const seq = useRef(0)
  const ctrl = useRef<AbortController | null>(null)
  const [pages] = useState(() => createPageCache<SearchResult>())

  const src = sources.find((s) => s.code === source) ?? FALLBACK
  const remote = src.kind === 'remote'
  const params: Params = useMemo(
    () => ({
      source,
      q: norm(form.q),
      title: norm(form.title),
      author: norm(form.author),
      collection: remote ? form.collection : '',
      format: remote ? form.format : '',
    }),
    [source, form, remote],
  )
  const formKey = keyOf(params)
  const empty = !hasTerms(params)
  const settled = view.phase === 'results' || view.phase === 'none'
  const lit = settled && view.shownKey === formKey

  useEffect(() => {
    let timer = 0
    let here = true
    const load = async (attempt: number) => {
      try {
        const { sources: found, remote_options: options } = await adapter.sources()
        if (!here) return
        setSources(found)
        setRemoteOptions(options)
        setForm((f) => ({ ...f, collection: f.collection || (options.collection[0] ?? ''), format: f.format || (options.format[0] ?? '') }))
        setOnline(true)
      } catch {
        if (!here) return
        setOnline(false)
        timer = window.setTimeout(load, Math.min(SOURCES_RETRY_MAX_MS, SOURCES_RETRY_MS * 2 ** attempt), attempt + 1)
      }
      setReady(true)
    }
    void load(0)
    return () => {
      here = false
      window.clearTimeout(timer)
    }
  }, [adapter])

  const suggest = useCallback((p: Params, id: number, signal: AbortSignal) => {
    setSuggestion(null)
    void adapter.suggest({ source: p.source, q: p.q, title: p.title, author: p.author, signal }).then((s) => {
      const same = s && [s.q, s.title, s.author].every((value, i) => norm(value).toLowerCase() === [p.q, p.title, p.author][i].toLowerCase())
      if (s && !same && id === seq.current) setSuggestion({ key: keyOf(p), s })
    })
  }, [adapter])

  const run = useCallback(
    (p: Params, page: number, fresh = false): Promise<void> => {
      ctrl.current?.abort()
      const c = new AbortController()
      ctrl.current = c
      const id = ++seq.current
      const key = pageKey(p, page)
      const turning = page > 1 || fresh
      if (page === 1 && !fresh) suggest(p, id, c.signal)
      const ready = fresh ? undefined : pages.get(key)
      if (ready) {
        setView(shownAs(p, ready))
        return Promise.resolve()
      }
      const early = page > 1 && !fresh ? pages.get(pageKey(p, page - 1))?.ahead ?? [] : []
      setView((v) => {
        if (!turning) return { ...v, phase: 'searching', paging: false, fail: null }
        return early.length ? { ...v, paging: true, early: true, page, items: early, hasMore: false } : { ...v, paging: true }
      })
      return adapter.search({ ...p, page, signal: c.signal }).then(
        (res) => {
          if (id !== seq.current) return
          pages.set(key, res)
          setOnline(true)
          setView(shownAs(p, res))
        },
        (err: LibraryError) => {
          if (id !== seq.current || err?.name === 'AbortError') return
          const fail: FailKind = err?.code === 'OFFLINE' ? 'offline' : err?.code === 'REMOTE_DOWN' ? 'remote' : 'search'
          if (fail === 'offline') setOnline(false)
          const { status = 0 } = err
          const refusal = status >= 400 && status < 500 ? { status, text: err.message } : null
          const kept = page > 1 ? pages.get(pageKey(p, page - 1)) : undefined
          setView((v) => (!turning ? { ...START, phase: 'error', fail, refusal } : v.early && kept ? shownAs(p, kept) : { ...v, paging: false, early: false }))
          throw err
        },
      )
    },
    [adapter, pages, suggest],
  )

  const submit = useCallback(() => run(params, 1), [run, params])

  const settleEmpty = useCallback(() => {
    ctrl.current?.abort()
    seq.current++
    setSuggestion(null)
    setView({ ...START, phase: 'none', shown: params, shownKey: keyOf(params) })
  }, [params])

  const fill = useCallback((terms: SearchTerms) => {
    const known = sources.find((s) => s.code === terms.source)
    ctrl.current?.abort()
    seq.current++
    setSource(known?.kind === 'remote' && !known.unavailable ? known.code : DEFAULT_SOURCE)
    setForm((f) => ({ ...f, q: terms.q, title: terms.title, author: terms.author }))
    if (!hasTerms(terms)) setView(START)
  }, [sources])

  const goPage = useCallback(
    (dir: number) => {
      if (!view.shown || view.phase !== 'results' || view.paging || view.remote) return Promise.resolve()
      const next = view.page + dir
      if (next < 1 || (dir > 0 && !view.hasMore)) return Promise.resolve()
      return run(view.shown, next)
    },
    [run, view],
  )

  const reload = useCallback(() => {
    if (view.paging || view.phase === 'searching') return Promise.resolve()
    return run(view.shown ?? params, view.phase === 'results' && !view.remote ? view.page : 1, view.phase !== 'error')
  }, [run, view, params])

  const selectSource = useCallback(
    (code: string) => {
      const next = sources.find((s) => s.code === code)
      if (code === source || next?.unavailable) return false
      ctrl.current?.abort()
      seq.current++
      setSource(code)
      setView(START)
      return !empty && next?.kind !== 'remote'
    },
    [source, sources, empty],
  )

  const [{ poll, start, stop }] = useState(() => createJobPoll(async (full) => (await adapter.jobs({ full })).jobs, setJobs, setOnline))
  useEffect(() => {
    start()
    return stop
  }, [start, stop])

  const queue = useCallback(
    (rec: LibraryRecord, action: Action, details?: FoundDetails) => {
      const k = rec.key + '|' + action.id
      setActs((a) => ({ ...a, [k]: { state: 'busy', note: T.note.sending } }))
      return adapter.queue(rec, action, details).then(
        (res) => {
          setActs((a) => ({ ...a, [k]: { state: 'queued', tone: res.already ? 'have' : 'ok', note: res.already ? T.note.already : T.note.queued } }))
          void poll()
          return res
        },
        (err: LibraryError) => {
          setActs((a) => ({ ...a, [k]: { state: 'error', tone: 'crit', note: err?.message || T.status.failed } }))
          if (err?.code === 'OFFLINE') setOnline(false)
          throw err
        },
      )
    },
    [adapter, poll],
  )

  const forget = useCallback((rec: LibraryRecord) => setActs((a) => Object.fromEntries(Object.entries(a).filter(([key]) => !key.startsWith(rec.key + '|')))), [])

  const clearJobs = useCallback((ids: string[]) => adapter.clearJobs(ids).finally(() => poll(true)), [adapter, poll])
  const cancelJob = useCallback((id: string) => adapter.cancelJob(id).finally(() => poll(true)), [adapter, poll])

  return {
    ready, sources, src, remote, remoteOptions, source, form, setForm, view, acts, jobs, online,
    params, formKey, empty, settled, lit, submit, settleEmpty, fill, goPage, reload, selectSource,
    suggestion: suggestion && suggestion.key === view.shownKey ? suggestion.s : null, queue, forget, poll, clearJobs, cancelJob,
  }
}

export type Library = ReturnType<typeof useLibrary>

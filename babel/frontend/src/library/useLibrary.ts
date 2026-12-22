/**
 * The screen's state: sources, form, results, queue notes, jobs and the connection.
 *
 * The owner's rule for the Search button lives in `lit`: it is true only while the results on screen came
 * from exactly what the form holds now (source, words, title, author and, for D6, collection and format).
 * The button is the kit's GlassActionButton with `resetKey = formKey`, so changing anything in the form
 * returns it from "Searched" to "Search". Turning pages keeps it lit.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { T } from './copy'
import type { Action, Adapter, Job, LibraryError, LibraryRecord, RemoteOptions, SearchRequest, Source, SpellSuggestion } from './types'

export type Form = { q: string; title: string; author: string; collection: string; format: string }
export type Params = Omit<SearchRequest, 'page' | 'signal'>
export type Phase = 'initial' | 'searching' | 'results' | 'none' | 'error'
export type FailKind = 'search' | 'offline' | 'remote'
export type ActState = { state: 'busy' | 'queued' | 'error'; tone?: 'ok' | 'have' | 'crit'; note?: string }

export type View = {
  phase: Phase
  /** A page change is loading: results stay on screen and the button stays lit. */
  paging: boolean
  /** The page being loaded while `paging` (the same page on a Refresh). */
  pagingTo?: number
  shown: Params | null
  shownKey: string | null
  items: LibraryRecord[]
  page: number
  pageSize: number
  hasMore: boolean
  remote: boolean
  took: number
  fail: FailKind | null
}

const START: View = { phase: 'initial', paging: false, shown: null, shownKey: null, items: [], page: 1, pageSize: 40, hasMore: false, remote: false, took: 0, fail: null }

/** Poll the jobs every 700 ms while one is active, every 5 s otherwise; a failed poll means offline. */
export const POLL_ACTIVE_MS = 700
export const POLL_IDLE_MS = 5000

const norm = (s: string) => s.replace(/\s+/g, ' ').trim()

export const keyOf = (p: Params) => [p.source, p.q.toLowerCase(), p.title.toLowerCase(), p.author.toLowerCase(), p.collection, p.format].join('\u0001')

export const isActive = (j: Job) => j.status !== 'ready' && j.status !== 'failed' && j.status !== 'expired'

const FALLBACK: Source = { code: 'D0', label: 'All local', kind: 'aggregate', queryLabel: 'Title, author or identifier', description: '', examples: [] }

export function useLibrary(adapter: Adapter) {
  const [sources, setSources] = useState<Source[]>([])
  const [remoteOptions, setRemoteOptions] = useState<RemoteOptions>({ collection: [], format: [] })
  const [source, setSource] = useState('D0')
  const [form, setForm] = useState<Form>({ q: '', title: '', author: '', collection: '', format: '' })
  const [view, setView] = useState<View>(START)
  const [acts, setActs] = useState<Record<string, ActState>>({})
  const [jobs, setJobs] = useState<Job[]>([])
  const [retention, setRetention] = useState(24)
  const [online, setOnline] = useState(true)
  const [ready, setReady] = useState(false)
  const [suggestion, setSuggestion] = useState<{ key: string; s: SpellSuggestion } | null>(null)
  const seq = useRef(0)
  const ctrl = useRef<AbortController | null>(null)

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
  const empty = !params.q && !params.title && !params.author
  const lit = !!view.shownKey && view.shownKey === formKey && (view.phase === 'results' || view.phase === 'none')

  useEffect(() => {
    adapter.sources().then(
      (res) => {
        setSources(res.sources)
        setRemoteOptions(res.remote_options)
        setRetention(res.retention_hours)
        setForm((f) => ({ ...f, collection: res.remote_options.collection[0] ?? '', format: res.remote_options.format[0] ?? '' }))
        setReady(true)
      },
      () => {
        setOnline(false)
        setReady(true)
      },
    )
  }, [adapter])

  /** Runs a search. Resolves once results are on screen; rejects when it fails (the button then offers Try again). */
  const run = useCallback(
    (p: Params, page: number, paging = false): Promise<void> => {
      ctrl.current?.abort()
      const c = new AbortController()
      ctrl.current = c
      const id = ++seq.current
      setView((v) => (paging ? { ...v, paging: true, pagingTo: page } : { ...v, phase: 'searching', paging: false, fail: null }))
      // "Did you mean …?" is asked alongside a new search (not on a page flip) and shown only while
      // that same search is on screen; it never delays the results.
      if (!paging && adapter.suggest) {
        setSuggestion(null)
        const key = keyOf(p)
        void adapter.suggest({ source: p.source, q: p.q, title: p.title, author: p.author, signal: c.signal }).then((s) => {
          // Never offer the search that is already on screen (case and spacing aside).
          const same = s && [s.q, s.title, s.author].map((x) => norm(x).toLowerCase()).join('\u0001') === [p.q, p.title, p.author].map((x) => x.toLowerCase()).join('\u0001')
          if (s && !same && id === seq.current) setSuggestion({ key, s })
        })
      }
      return adapter.search({ ...p, page, signal: c.signal }).then(
        (res) => {
          if (id !== seq.current) return
          setOnline(true)
          setView({
            phase: res.items.length ? 'results' : 'none', paging: false, shown: p, shownKey: keyOf(p), items: res.items,
            page: res.page, pageSize: res.page_size, hasMore: res.has_more, remote: res.remote, took: res.took_ms, fail: null,
          })
        },
        (err: LibraryError) => {
          if (id !== seq.current || err?.name === 'AbortError') return
          const fail: FailKind = err?.code === 'OFFLINE' ? 'offline' : err?.code === 'REMOTE_DOWN' ? 'remote' : 'search'
          if (fail === 'offline') setOnline(false)
          setView({ ...START, phase: 'error', fail })
          throw err
        },
      )
    },
    [adapter],
  )

  /** The Search button's action: the form as it is now, page 1. */
  const submit = useCallback(() => run(params, 1), [run, params])

  const goPage = useCallback(
    (dir: number) => {
      if (!view.shown || view.phase !== 'results' || view.paging || view.remote) return
      const next = view.page + dir
      if (next < 1 || (dir > 0 && !view.hasMore)) return
      run(view.shown, next, true).catch(() => {})
    },
    [run, view],
  )

  /** Re-runs what is on screen: the same search and page, keeping the cards up while it loads. */
  const reload = useCallback(() => {
    if (view.paging || view.phase === 'searching') return Promise.resolve()
    if (view.shown && view.phase === 'results') return run(view.shown, view.remote ? 1 : view.page, true).catch(() => {})
    if (view.shown) return run(view.shown, 1).catch(() => {})
    return run(params, 1).catch(() => {})
  }, [run, view, params])

  /** Switching source resets the results. Returns true when the form holds words and the new source is local: the caller re-runs. */
  const selectSource = useCallback(
    (code: string) => {
      if (code === source) return false
      // A source that is under construction is shown but never selected (tabs, phone menu, deep links).
      if (sources.find((s) => s.code === code)?.unavailable) return false
      ctrl.current?.abort()
      seq.current++
      setSource(code)
      setView(START)
      const next = sources.find((s) => s.code === code)
      return !empty && next?.kind !== 'remote'
    },
    [source, sources, empty],
  )

  /** Clear search: empties the form and returns to the first-load state. */
  const clearAll = useCallback(() => {
    ctrl.current?.abort()
    seq.current++
    setForm((f) => ({ ...f, q: '', title: '', author: '' }))
    setView(START)
  }, [])

  /* ---- jobs ---- */

  const jobsRef = useRef<Job[]>([])
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const alive = useRef(true)

  const poll = useCallback(() => {
    if (timer.current) clearTimeout(timer.current)
    adapter
      .jobs()
      .then((res) => {
        setOnline(true)
        setRetention(res.retention_hours)
        jobsRef.current = res.jobs
        setJobs(res.jobs)
      })
      .catch(() => setOnline(false))
      .finally(() => {
        if (alive.current) timer.current = setTimeout(poll, jobsRef.current.some(isActive) ? POLL_ACTIVE_MS : POLL_IDLE_MS)
      })
  }, [adapter])

  useEffect(() => {
    alive.current = true
    poll()
    return () => {
      alive.current = false
      if (timer.current) clearTimeout(timer.current)
    }
  }, [poll])

  const queue = useCallback(
    (rec: LibraryRecord, action: Action) => {
      const k = rec.key + '|' + action.id
      setActs((a) => ({ ...a, [k]: { state: 'busy', note: T.note.sending } }))
      return adapter.queue(rec, action).then(
        (res) => {
          setActs((a) => ({ ...a, [k]: { state: 'queued', tone: res.already ? 'have' : 'ok', note: res.already ? T.note.already : T.note.queued } }))
          poll()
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

  /** Clears the given finished jobs and returns the service's counts; the list refreshes after. */
  const clearJobs = useCallback(
    async (ids: string[]) => {
      const result = await adapter.clearJobs?.(ids)
      poll()
      return result
    },
    [adapter, poll],
  )

  const cancelJob = useCallback(
    async (id: string) => {
      if (!adapter.cancelJob) return
      await adapter.cancelJob(id)
      poll()
    },
    [adapter, poll],
  )

  return {
    ready, sources, src, remote, remoteOptions, source, form, setForm, view, acts, jobs, retention, online,
    params, formKey, empty, lit, run, submit, goPage, reload, selectSource,
    suggestion: suggestion && suggestion.key === view.shownKey ? suggestion.s : null, clearAll, queue, poll, clearJobs, cancelJob,
  }
}

export type Library = ReturnType<typeof useLibrary>

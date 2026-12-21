/**
 * The screen's state: sources, form, results, queue notes, jobs and the connection.
 *
 * The owner's rule for the Search button lives in `lit`: it is true only while the results on screen came
 * from exactly what the form holds now (source, words, title, author and, for D6, collection and format).
 * The button is the kit's GlassActionButton with `resetKey = formKey`, so changing anything in the form
 * returns it from "Searched" to "Search". Turning pages keeps it lit.
 *
 * Job polling: one request in flight at a time (a call while one is running sets a "run again" bit),
 * failures back off 0.7 s → 15 s, the timer pauses while the tab is hidden and polls once when it
 * returns, and the job list is only replaced when something in it actually changed.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { T } from './copy'
import type { Action, Adapter, Job, LibraryError, LibraryRecord, RemoteOptions, SearchRequest, Source } from './types'

export type Form = { q: string; title: string; author: string; collection: string; format: string }
export type Params = Omit<SearchRequest, 'page' | 'signal'>
export type Phase = 'initial' | 'searching' | 'results' | 'none' | 'error'
export type FailKind = 'search' | 'offline' | 'remote'
export type ActState = { state: 'busy' | 'queued' | 'error'; tone?: 'ok' | 'have' | 'crit'; note?: string }

export type View = {
  phase: Phase
  /** A page change is loading: results stay on screen and the button stays lit. */
  paging: boolean
  shown: Params | null
  shownKey: string | null
  items: LibraryRecord[]
  page: number
  pageSize: number
  hasMore: boolean
  remote: boolean
  took: number
  fail: FailKind | null
  /** The service's own message for a 4xx refusal; null for every other failure. */
  failMessage: string | null
  /** The service's HTTP status when it answered with an error. */
  failStatus: number | null
}

const START: View = {
  phase: 'initial', paging: false, shown: null, shownKey: null, items: [], page: 1, pageSize: 40, hasMore: false, remote: false, took: 0,
  fail: null, failMessage: null, failStatus: null,
}

/** Poll the jobs every 700 ms while one is active, every 5 s otherwise; a failed poll means offline. */
export const POLL_ACTIVE_MS = 700
export const POLL_IDLE_MS = 5000
export const POLL_MAX_BACKOFF_MS = 15000
/** Every this many successful polls ask for a full listing, so deletions made elsewhere are noticed. */
export const FULL_RESYNC_EVERY = 10
/** The source list is retried with this backoff while it is still empty (page opened during a restart). */
export const SOURCES_RETRY_MIN_MS = 1000
export const SOURCES_RETRY_MAX_MS = 15000

const norm = (s: string) => s.replace(/\s+/g, ' ').trim()

export const keyOf = (p: Params) => [p.source, p.q.toLowerCase(), p.title.toLowerCase(), p.author.toLowerCase(), p.collection, p.format].join('\u0001')

export const isActive = (j: Job) => j.status !== 'ready' && j.status !== 'failed' && j.status !== 'expired'

const FALLBACK: Source = { code: 'D0', label: 'All local', kind: 'aggregate', queryLabel: 'Title, author or identifier', description: '', examples: [] }

/** Every field of Job that reaches the screen; used to skip `setJobs` when a poll changed nothing. */
const JOB_FIELDS: (keyof Job)[] = [
  'id', 'title', 'mode', 'status', 'total', 'loaded', 'speed', 'eta_s', 'message', 'stage', 'error', 'clears_at',
  'file_url', 'filename', 'delivery_count', 'intermediate_bytes', 'intermediate_cleared',
]

export function sameJobs(a: Job[], b: Job[]): boolean {
  if (a === b) return true
  if (a.length !== b.length) return false
  for (let i = 0; i < a.length; i++) {
    const x = a[i]
    const y = b[i]
    if (x === y) continue
    for (const k of JOB_FIELDS) if (x[k] !== y[k]) return false
  }
  return true
}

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
  const [pageError, setPageError] = useState<{ id: number; message: string } | null>(null)
  const seq = useRef(0)
  const ctrl = useRef<AbortController | null>(null)
  const alive = useRef(true)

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

  /* ---- sources: load, and retry with backoff while the list is still empty ---- */

  const sourcesRef = useRef<Source[]>([])
  const sourcesGen = useRef(0)
  const sourcesTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const sourcesLoading = useRef(false)
  const sourcesAttempt = useRef(0)

  const loadSources = useCallback((): void => {
    if (sourcesLoading.current) return
    if (sourcesTimer.current) {
      clearTimeout(sourcesTimer.current)
      sourcesTimer.current = null
    }
    sourcesLoading.current = true
    const gen = sourcesGen.current
    adapter.sources().then(
      (res) => {
        if (gen !== sourcesGen.current) return
        sourcesLoading.current = false
        sourcesAttempt.current = 0
        sourcesRef.current = res.sources
        setSources(res.sources)
        setRemoteOptions(res.remote_options)
        setRetention(res.retention_hours)
        setForm((f) => ({
          ...f,
          collection: f.collection || res.remote_options.collection[0] || '',
          format: f.format || res.remote_options.format[0] || '',
        }))
        setOnline(true)
        setReady(true)
      },
      () => {
        if (gen !== sourcesGen.current) return
        sourcesLoading.current = false
        setOnline(false)
        setReady(true)
        if (sourcesRef.current.length === 0 && alive.current) {
          const delay = Math.min(SOURCES_RETRY_MAX_MS, SOURCES_RETRY_MIN_MS * 2 ** Math.min(sourcesAttempt.current, 5))
          sourcesAttempt.current += 1
          sourcesTimer.current = setTimeout(() => {
            sourcesTimer.current = null
            if (alive.current) loadSources()
          }, delay)
        }
      },
    )
  }, [adapter])

  useEffect(() => {
    alive.current = true
    sourcesGen.current += 1
    sourcesRef.current = []
    sourcesAttempt.current = 0
    sourcesLoading.current = false
    loadSources()
    return () => {
      alive.current = false
      sourcesGen.current += 1
      sourcesLoading.current = false
      if (sourcesTimer.current) {
        clearTimeout(sourcesTimer.current)
        sourcesTimer.current = null
      }
    }
  }, [loadSources])

  /* When the connection mark comes back and the tabs never loaded, try the source list at once. */
  useEffect(() => {
    if (online && sourcesRef.current.length === 0) loadSources()
  }, [online, loadSources])

  /* ---- search ---- */

  /** Runs a search. Resolves once results are on screen; rejects when it fails (the button then offers Try again). */
  const run = useCallback(
    (p: Params, page: number, paging = false): Promise<void> => {
      ctrl.current?.abort()
      const c = new AbortController()
      ctrl.current = c
      const id = ++seq.current
      setView((v) => (paging ? { ...v, paging: true } : { ...v, phase: 'searching', paging: false, fail: null, failMessage: null, failStatus: null }))
      return adapter.search({ ...p, page, signal: c.signal }).then(
        (res) => {
          if (id !== seq.current) return
          setOnline(true)
          setView({
            phase: res.items.length ? 'results' : 'none', paging: false, shown: p, shownKey: keyOf(p), items: res.items,
            page: res.page, pageSize: res.page_size, hasMore: res.has_more, remote: res.remote, took: res.took_ms, fail: null,
            failMessage: null, failStatus: null,
          })
        },
        (err: LibraryError) => {
          if (id !== seq.current || err?.name === 'AbortError') return
          const fail: FailKind = err?.code === 'OFFLINE' ? 'offline' : err?.code === 'REMOTE_DOWN' ? 'remote' : 'search'
          const status = typeof err?.status === 'number' ? err.status : null
          const refused = status != null && status >= 400 && status < 500
          if (fail === 'offline') setOnline(false)
          if (paging) {
            // A failed page turn keeps the page already on screen; the caller shows a toast.
            setView((v) => ({ ...v, paging: false }))
          } else {
            setView({ ...START, phase: 'error', fail, failMessage: refused ? err.message : null, failStatus: status })
          }
          throw err
        },
      )
    },
    [adapter],
  )

  /** The Search button's action: the form as it is now, page 1. */
  const submit = useCallback(() => run(params, 1), [run, params])

  const pageErrSeq = useRef(0)
  const goPage = useCallback(
    (dir: number) => {
      if (!view.shown || view.phase !== 'results' || view.paging || view.remote) return
      const next = view.page + dir
      if (next < 1 || (dir > 0 && !view.hasMore)) return
      run(view.shown, next, true).catch((err: LibraryError) => {
        setPageError({ id: ++pageErrSeq.current, message: err?.message || T.status.failed })
      })
    },
    [run, view],
  )

  /** Switching source resets the results. Returns true when the form holds words and the new source is local: the caller re-runs. */
  const selectSource = useCallback(
    (code: string) => {
      if (code === source) return false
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
  const polling = useRef(false)
  const again = useRef(false)
  const againFull = useRef(false)
  const fullNext = useRef(true)
  const pollsSinceFull = useRef(0)
  const pollId = useRef(0)
  const pollFailures = useRef(0)
  const pollRef = useRef<() => void>(() => {})

  const schedulePoll = useCallback((delay: number): void => {
    if (timer.current) clearTimeout(timer.current)
    timer.current = null
    if (!alive.current || document.hidden) return
    timer.current = setTimeout(() => {
      timer.current = null
      pollRef.current()
    }, delay)
  }, [])

  const poll = useCallback((forceFull = false): void => {
    if (!alive.current) return
    if (document.hidden) {
      if (forceFull) fullNext.current = true
      if (timer.current) {
        clearTimeout(timer.current)
        timer.current = null
      }
      return
    }
    if (polling.current) {
      // One chain only: remember that another pass was asked for and run it when this one settles.
      again.current = true
      if (forceFull) againFull.current = true
      return
    }
    if (forceFull) fullNext.current = true
    if (timer.current) {
      clearTimeout(timer.current)
      timer.current = null
    }
    polling.current = true
    const id = ++pollId.current
    const wantFull = fullNext.current || pollsSinceFull.current >= FULL_RESYNC_EVERY
    fullNext.current = false
    adapter
      .jobs({ full: wantFull })
      .then(
        (res) => {
          if (id !== pollId.current) return
          pollFailures.current = 0
          pollsSinceFull.current = wantFull ? 0 : pollsSinceFull.current + 1
          setOnline(true)
          setRetention(res.retention_hours)
          const prev = jobsRef.current
          jobsRef.current = res.jobs
          if (!sameJobs(prev, res.jobs)) setJobs(res.jobs)
        },
        () => {
          if (id !== pollId.current) return
          pollFailures.current = Math.min(pollFailures.current + 1, 12)
          // A failed full request is retried as a full request.
          if (wantFull) fullNext.current = true
          setOnline(false)
        },
      )
      .finally(() => {
        if (id !== pollId.current) return
        polling.current = false
        if (!alive.current) return
        if (again.current) {
          const full = againFull.current
          again.current = false
          againFull.current = false
          poll(full)
          return
        }
        const failed = pollFailures.current > 0
        const delay = failed
          ? Math.min(POLL_MAX_BACKOFF_MS, POLL_ACTIVE_MS * 2 ** (pollFailures.current - 1))
          : jobsRef.current.some(isActive)
            ? POLL_ACTIVE_MS
            : POLL_IDLE_MS
        schedulePoll(delay)
      })
  }, [adapter, schedulePoll])

  useEffect(() => {
    pollRef.current = poll
  }, [poll])

  useEffect(() => {
    alive.current = true
    pollFailures.current = 0
    again.current = false
    againFull.current = false
    fullNext.current = true
    pollsSinceFull.current = 0
    poll()
    return () => {
      alive.current = false
      pollId.current++
      polling.current = false
      again.current = false
      againFull.current = false
      if (timer.current) {
        clearTimeout(timer.current)
        timer.current = null
      }
    }
  }, [poll])

  /* Pause while the tab is hidden; one full poll as soon as it is visible again. */
  useEffect(() => {
    const onVisibility = () => {
      if (!document.hidden && alive.current) poll(true)
    }
    document.addEventListener('visibilitychange', onVisibility)
    return () => document.removeEventListener('visibilitychange', onVisibility)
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
    params, formKey, empty, lit, run, submit, goPage, selectSource, clearAll, queue, poll, clearJobs, cancelJob, pageError,
  }
}

export type Library = ReturnType<typeof useLibrary>

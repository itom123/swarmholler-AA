/**
 * The page (brief B0): one column on every width, in the order of the owner's layout sketch —
 * 01 Search (its form bar frozen), 02 Downloads, 03 Results — then the footer notes (B11).
 * Glass is on the controls (the kit's components, verbatim); the boxes are plain panels over a fixed colour field.
 */
import { useCallback, useEffect, useMemo, useRef, useState, type ComponentType } from 'react'
import { createToaster, GlassToaster } from '@/components/liquid-glass/glass-toast'
import { T, fill } from '@/library/copy'
import type { PreviewPlan } from '@/library/preview'
import type { Action, Adapter, LibraryError, LibraryRecord, LiveRow } from '@/library/types'
import { mapLiveRow } from '@/library/live-adapter'
import { useLive } from '@/library/useLive'
import { isActive, useLibrary, type Library } from '@/library/useLibrary'
import { Downloads } from '@/ui/Downloads'
import { Results } from '@/ui/Results'
import { DownloadChip, SearchBar, SearchTop } from '@/ui/SearchArea'
import { LiveLookup } from '@/ui/LiveLookup'

const reduced = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false

type DockProps = { plan: PreviewPlan; onClearJobs: () => void }

/** Pending automatic handoffs survive a reload (a phone may discard the tab while a torrent runs). */
const PENDING_KEY = 'swarmholler.pending'
/** Several files finishing in one poll are handed over one per second; browsers may drop a burst. */
const HANDOFF_STAGGER_MS = 1000

function readStoredIds(key: string): string[] {
  try {
    const raw = localStorage.getItem(key)
    const parsed: unknown = raw ? JSON.parse(raw) : null
    return Array.isArray(parsed) ? parsed.filter((v): v is string => typeof v === 'string' && /^[0-9a-f]{32}$/.test(v)) : []
  } catch {
    return []
  }
}

/** `preview` and `Dock` come from main.tsx in prototype builds only; the live build passes neither. */
export function App({ adapter, preview, Dock }: { adapter: Adapter; preview: PreviewPlan | null; Dock?: ComponentType<DockProps> }) {
  const lib = useLibrary(adapter)
  const liveQuery = lib.form.q || lib.form.title || lib.form.author
  const live = useLive(adapter, liveQuery, preview?.name)
  const { queue: queueJob, clearJobs: clearDownloads, cancelJob: cancelJobRequest, setForm, submit, selectSource } = lib
  const [fieldsOpen, setFieldsOpen] = useState(false)
  const [jobsOpen, setJobsOpen] = useState(false)
  const [stuck, setStuck] = useState(false)
  const [chipShown, setChipShown] = useState(false)
  const [savedDemo, setSavedDemo] = useState<string | null>(null)
  const [toast] = useState(() => createToaster())
  const bar = useRef<HTMLFormElement>(null)
  const downloads = useRef<HTMLElement>(null)
  const results = useRef<HTMLElement>(null)
  const sentinel = useRef<HTMLDivElement>(null)
  /* A job queued from this page is handed to this browser exactly once, only
     after the PC has produced its final device-ready file. Pending ids are kept in
     localStorage so a discarded tab still receives the file after it comes back. */
  const autoPending = useRef<Set<string>>(new Set())
  const autoDelivered = useRef<Set<string>>(new Set())
  const pendingLoaded = useRef(false)
  if (!pendingLoaded.current) {
    pendingLoaded.current = true
    if (!adapter.demo) for (const id of readStoredIds(PENDING_KEY)) autoPending.current.add(id)
  }
  const persistPending = useCallback(() => {
    if (adapter.demo) return
    try {
      localStorage.setItem(PENDING_KEY, JSON.stringify([...autoPending.current]))
    } catch {
      /* storage unavailable: the handoff still happens in memory */
    }
  }, [adapter.demo])

  /* Every search a person starts goes through the Search button, so it plays its own states
     (Search → Searching → Searched): Enter, a Try term, a source switch with words in the form,
     the failure panel's Try again. Each press remounts the button (key={press}) as a fresh idle
     one; if the remounted button is not in the DOM yet the press is retried on the next ticks. */
  const [press, setPress] = useState(0)
  const pressSearch = useCallback(() => setPress((n) => n + 1), [])
  useEffect(() => {
    if (!press) return
    let timer = 0
    let tries = 0
    const attempt = () => {
      const button = bar.current?.querySelector<HTMLButtonElement>('.bar__go button')
      if (button) {
        if (!button.disabled) button.click()
        return
      }
      if (++tries < 30) timer = window.setTimeout(attempt, 16)
    }
    timer = window.setTimeout(attempt, 0)
    return () => window.clearTimeout(timer)
  }, [press])

  const scrollTo = useCallback((el: HTMLElement | null) => {
    if (!el) return
    const y = el.getBoundingClientRect().top + window.scrollY - (bar.current?.offsetHeight ?? 0) - 16
    window.scrollTo({ top: Math.max(0, y), behavior: reduced() ? 'auto' : 'smooth' })
  }, [])

  const onSearch = useCallback(() => {
    const run = submit()
    run.then(
      () => {
        // On a phone the results start below the fold: bring them up under the frozen bar.
        const top = results.current?.getBoundingClientRect().top ?? 0
        if (top > window.innerHeight * 0.6) scrollTo(results.current)
      },
      () => {},
    )
    return run
  }, [submit, scrollTo])

  const onSource = useCallback((code: string) => selectSource(code) && pressSearch(), [selectSource, pressSearch])

  /* A Try term resets the form, fills the query and searches (copy deck B6). */
  const onTry = useCallback(
    (q: string) => {
      setForm((f) => ({ ...f, q, title: '', author: '' }))
      pressSearch()
    },
    [setForm, pressSearch],
  )

  const onLiveQueueStarted = useCallback(
    (jobId: string, title: string, already?: boolean) => {
      if (!already && !adapter.demo) {
        autoPending.current.add(jobId)
        persistPending()
      }
      lib.poll()
      toast(already ? T.note.already : T.toast.queued, { description: title, action: { label: T.toast.show, onAction: () => scrollTo(downloads.current) } })
    },
    [adapter.demo, lib, persistPending, scrollTo, toast],
  )

  const onOpenLiveLocal = useCallback(
    (row: LiveRow) => {
      if (!adapter.queueLocal) return
      adapter.queueLocal(row).then(
        (res) => {
          lib.poll()
          toast(res.already ? T.note.already : T.toast.queued, { description: row.title, action: { label: T.toast.show, onAction: () => scrollTo(downloads.current) } })
        },
        (err: LibraryError) => toast.error(T.toast.notQueued, { description: err?.message }),
      )
    },
    [adapter, lib, scrollTo, toast],
  )


  const onQueue = useCallback(
    (rec: LibraryRecord, a: Action) => {
      queueJob(rec, a).then(
        (res) => {
          if (!res.already && !adapter.demo) {
            autoPending.current.add(res.job_id)
            persistPending()
          } else if (!res.already) {
            autoPending.current.add(res.job_id)
          }
          toast(res.already ? T.note.already : T.toast.queued, { description: rec.title, action: { label: T.toast.show, onAction: () => scrollTo(downloads.current) } })
        },
        (err: LibraryError) => toast.error(T.toast.notQueued, { description: err?.message }),
      )
    },
    [adapter.demo, persistPending, queueJob, toast, scrollTo],
  )

  const onClearJobs = useCallback(
    async (ids: string[]) => {
      const pendingCleared = ids.filter((id) => autoPending.current.has(id))
      try {
        const result = await clearDownloads(ids)
        if (pendingCleared.length) {
          for (const id of pendingCleared) autoPending.current.delete(id)
          persistPending()
        }
        const out = result && typeof result === 'object' ? result : null
        const cleared = out?.cleared ?? 0
        const remaining = out?.remaining ?? 0
        const removed = out?.files_removed ?? 0
        let description = cleared === 1 ? T.toast.clearedDescOne : fill(T.toast.clearedDesc, { n: cleared })
        if (removed > 0) description += ' ' + (removed === 1 ? T.toast.clearedDeletedOne : fill(T.toast.clearedDeleted, { f: removed }))
        if (remaining > 0) description += ' ' + fill(T.toast.clearedRemain, { r: remaining })
        toast.success(T.toast.cleared, { description })
      } catch (err) {
        toast.error(T.toast.clearFailed, { description: err instanceof Error ? err.message : undefined })
      }
    },
    [clearDownloads, persistPending, toast],
  )

  const onCancelJob = useCallback(
    async (id: string) => {
      try {
        await cancelJobRequest(id)
      } catch (err) {
        toast.error(T.toast.cancelFailed, { description: err instanceof Error ? err.message : undefined })
      }
    },
    [cancelJobRequest, toast],
  )

  /* A failed page turn keeps the page on screen and says so in a toast. */
  useEffect(() => {
    if (lib.pageError) toast.error(T.toast.pageFailed, { description: lib.pageError.message })
  }, [lib.pageError, toast])

  /* Paging: bring the new page's results under the frozen bar and move focus to them. */
  const lastShown = useRef<{ key: string | null; page: number }>({ key: null, page: 1 })
  useEffect(() => {
    const v = lib.view
    const prev = lastShown.current
    if (v.phase !== 'results') {
      if (v.phase === 'searching' || v.phase === 'initial') lastShown.current = { key: null, page: 1 }
      return
    }
    lastShown.current = { key: v.shownKey, page: v.page }
    if (!v.shownKey || v.shownKey !== prev.key || v.page === prev.page) return
    results.current?.focus({ preventScroll: true })
    scrollTo(results.current)
  }, [lib.view, scrollTo])

  /* Automatic handoffs, one per second: queued from this page, or still pending from before a reload. */
  const handoffTimer = useRef<number | null>(null)
  const handoffBusy = useRef(false)
  const handoffQueue = useRef<{ id: string; url: string; name: string }[]>([])
  const pumpHandoffs = useCallback((): void => {
    if (handoffBusy.current) return
    const next = handoffQueue.current.shift()
    if (!next) return
    const link = document.createElement('a')
    link.href = next.url
    link.download = next.name
    link.rel = 'noopener'
    link.style.display = 'none'
    document.body.appendChild(link)
    link.click()
    link.remove()
    autoPending.current.delete(next.id)
    autoDelivered.current.add(next.id)
    persistPending()
    handoffBusy.current = true
    handoffTimer.current = window.setTimeout(() => {
      handoffTimer.current = null
      handoffBusy.current = false
      pumpHandoffs()
    }, HANDOFF_STAGGER_MS)
  }, [persistPending])
  useEffect(
    () => () => {
      if (handoffTimer.current != null) window.clearTimeout(handoffTimer.current)
    },
    [],
  )

  /* Toasts for transfers that finish while the person looks elsewhere. */
  const seen = useRef<Record<string, string>>({})
  useEffect(() => {
    for (const j of lib.jobs) {
      const before = seen.current[j.id]
      if (before && before !== j.status) {
        if (j.status === 'ready') toast.success(T.toast.ready, { description: j.title })
        if (j.status === 'failed') {
          if (j.error === 'Cancelled') toast.error(T.toast.cancelled, { description: j.title })
          else toast.error(T.toast.failed, { description: j.title })
        }
      }
      if (autoPending.current.has(j.id)) {
        if (j.status === 'failed' || j.status === 'expired') {
          // Terminal without a deliverable file: stop waiting for it.
          autoPending.current.delete(j.id)
          persistPending()
        } else if (
          j.status === 'ready' &&
          !autoDelivered.current.has(j.id) &&
          j.file_url?.startsWith('/api/jobs/') &&
          !adapter.demo &&
          !handoffQueue.current.some((h) => h.id === j.id)
        ) {
          handoffQueue.current.push({ id: j.id, url: j.file_url, name: j.filename ?? '' })
        }
      }
      seen.current[j.id] = j.status
    }
    pumpHandoffs()
  }, [adapter.demo, lib.jobs, persistPending, pumpHandoffs, toast])

  /* Frozen bar: a sentinel above it says when it has stuck (its hairline and shadow show). */
  useEffect(() => {
    const el = sentinel.current
    if (!el) return
    const io = new IntersectionObserver(([e]) => setStuck(!e.isIntersecting))
    io.observe(el)
    return () => io.disconnect()
  }, [])

  /* The downloads chip shows in the bar once Downloads has slid under it. */
  useEffect(() => {
    let frame = 0
    const check = () => {
      frame = 0
      const d = downloads.current?.getBoundingClientRect()
      const b = bar.current?.getBoundingClientRect()
      setChipShown(!!d && !!b && d.bottom <= b.bottom + 4)
    }
    const onScroll = () => {
      if (!frame) frame = requestAnimationFrame(check)
    }
    check()
    window.addEventListener('scroll', onScroll, { passive: true })
    window.addEventListener('resize', onScroll)
    return () => {
      window.removeEventListener('scroll', onScroll)
      window.removeEventListener('resize', onScroll)
      cancelAnimationFrame(frame)
    }
  }, [])

  /* First load: the query field takes focus where there is a fine pointer (not on touch screens). */
  const focused = useRef(false)
  useEffect(() => {
    if (focused.current || !lib.ready || (preview && preview.name !== 'default')) return
    focused.current = true
    if (window.matchMedia?.('(pointer: fine)').matches) bar.current?.querySelector<HTMLInputElement>('input[name="q"]')?.focus({ preventScroll: true })
  }, [lib.ready, preview])

  /* "/" jumps to the query field. */
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null
      if (e.key !== '/' || /INPUT|TEXTAREA|SELECT/.test(t?.tagName ?? '') || t?.isContentEditable) return
      e.preventDefault()
      bar.current?.querySelector<HTMLInputElement>('input[name="q"]')?.focus()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [])

  /* Prototype previews: replay what a person would do, once the sources are in. */
  const step = useRef<'start' | 'searching' | 'done'>('start')
  useEffect(() => {
    if (!preview || !lib.ready) return
    const s = preview.script
    if (step.current === 'start') {
      step.current = s.search ? 'searching' : 'done'
      if (s.source) lib.selectSource(s.source)
      lib.setForm((f) => ({ ...f, q: s.q ?? f.q, title: s.title ?? f.title, author: s.author ?? f.author }))
      if (s.fieldsOpen) setFieldsOpen(true)
      if (s.showAllJobs) setJobsOpen(true)
      if (s.search) pressSearch()
      return
    }
    if (step.current === 'searching' && (lib.view.phase === 'results' || lib.view.phase === 'none')) {
      step.current = 'done'
      if (s.then === 'stale') lib.setForm((f) => ({ ...f, q: f.q + ' more' }))
      if (s.then === 'page2') lib.goPage(1)
      if (s.then === 'queue') {
        const rec = lib.view.items[0]
        const a = rec?.actions.find((x) => x.kind === 'queue')
        if (rec && a) onQueue(rec, a)
      }
      if (s.then === 'scroll') window.setTimeout(() => window.scrollTo(0, 980), 300)
    }
  }, [lib, preview, pressSearch, onQueue])

  /* Glass gathering animates the page behind every toast; on touch devices toasts stay still. */
  const coarse = useMemo(() => window.matchMedia?.('(pointer: coarse)').matches === true, [])

  const active = lib.jobs.filter(isActive)
  const loaded = active.reduce((s, j) => s + (j.loaded || 0), 0)
  const total = active.reduce((s, j) => s + (j.total || 0), 0)
  const chip =
    chipShown && lib.jobs.length > 0 ? (
      <DownloadChip active={active.length} recent={lib.jobs.length - active.length} pct={total ? Math.floor((loaded / total) * 100) : 0} onClick={() => scrollTo(downloads.current)} />
    ) : null

  return (
    <>
      <a className="skip" href="#lib-results">
        Skip to results
      </a>
      <main className="page" data-box="B0">
        <SearchTop lib={lib} fieldsOpen={fieldsOpen} onToggleFields={() => setFieldsOpen((o) => !o)} onSource={onSource} />
        <div ref={sentinel} className="sentinel" aria-hidden />
        <SearchBar ref={bar} lib={lib} fieldsOpen={fieldsOpen} stuck={stuck} press={press} chip={chip} status={<Status lib={lib} />} onSearch={onSearch} />
        <Downloads
          ref={downloads}
          jobs={lib.jobs}
          retention={lib.retention}
          open={jobsOpen}
          onToggle={() => setJobsOpen((o) => !o)}
          onClearJobs={onClearJobs}
          onCancelJob={adapter.cancelJob ? onCancelJob : undefined}
          demo={!!adapter.demo}
          savedDemo={savedDemo}
          onSaveDemo={setSavedDemo}
        />
        <Results ref={results} lib={lib} demo={!!adapter.demo} stillGlitch={!!preview?.still} onTry={onTry} onRetry={pressSearch} onQueue={onQueue} onLocal={() => onSource('D0')} liveQuery={liveQuery} liveEnabled={live.status?.search_enabled === true} onLive={live.begin} />
        <LiveLookup lookup={live} onQueueStarted={onLiveQueueStarted} onOpenLocal={onOpenLiveLocal} />
        <footer className="foot col" data-box="B11">
          <p>{T.footLeft}</p>
          <p>{T.footRight}</p>
        </footer>
      </main>
      <GlassToaster toaster={toast} side="bottom" align="end" gather={coarse ? false : undefined} />
      {preview && Dock && <Dock plan={preview} onClearJobs={() => clearDownloads([])} />}
    </>
  )
}

/** The status line (B7's live status, in the frozen bar so it is always in view). */
function Status({ lib }: { lib: Library }) {
  const { view } = lib
  const shownQ = view.shown ? view.shown.q || view.shown.title || view.shown.author : ''
  const from = (view.page - 1) * view.pageSize + 1
  let tone = ''
  let glyph = '›'
  let text: string = lib.remote ? T.status.readyRemote : T.status.ready
  if (view.phase === 'searching') {
    tone = 'busy'
    glyph = '…'
    text = T.status.searching
  } else if (view.paging) {
    tone = 'busy'
    glyph = '…'
    text = fill(T.status.paging, { p: view.page + 1 })
  } else if (view.phase === 'error') {
    tone = view.fail === 'remote' ? 'warn' : view.failMessage ? 'warn' : 'crit'
    glyph = view.fail === 'offline' ? '○' : view.fail === 'remote' || view.failMessage ? '!' : '×'
    text = view.failMessage ? T.rejectedTitle : view.fail === 'offline' ? T.status.offline : view.fail === 'remote' ? T.status.remoteDown : T.status.failed
  } else if (lib.lit) {
    tone = 'done'
    glyph = '■'
    text = view.phase === 'none' ? T.status.none : fill(view.remote ? T.status.remote : T.status.local, { from, to: from + view.items.length - 1 })
  } else if (!lib.empty) {
    tone = view.shown || lib.remote ? 'warn' : ''
    glyph = view.shown ? '!' : '›'
    text = view.shown ? T.status.stale : lib.remote ? T.status.readyRemote : T.status.typed
  } else if (view.shown) text = T.status.cleared
  else if (lib.remote) tone = 'warn'

  const [before, after] = text.split('{q}')
  return (
    <p className="status" data-tone={tone} role="status" aria-live="polite">
      <span className="status__glyph" aria-hidden>
        {glyph}
      </span>
      <span className="status__text">
        {before}
        {after !== undefined && (
          <>
            <q className="status__q">{shownQ}</q>
            {after}
          </>
        )}
      </span>
    </p>
  )
}

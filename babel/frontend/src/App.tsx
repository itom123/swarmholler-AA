/**
 * The page (brief B0): one column on every width, in the order of the owner's layout sketch —
 * 01 Search (its form bar frozen), 02 Downloads, 03 Results — then the footer notes (B11).
 * Glass is on the controls (the kit's components, verbatim); the boxes are plain panels over a fixed colour field.
 */
import { useCallback, useEffect, useMemo, useRef, useState, type ComponentType } from 'react'
import { toast as sharedToast } from '@/app/toast'
import { T, fill } from '@/library/copy'
import { createLiveApi } from '@/library/live-api'
import type { PreviewPlan } from '@/library/preview'
import type { Action, Adapter, LibraryError, LibraryRecord, SpellSuggestion } from '@/library/types'
import { searchUploads } from '@/library/user-library'
import { useLiveZ } from '@/library/useLiveZ'
import { isActive, useLibrary, type Library } from '@/library/useLibrary'
import { useStore, viewerOf } from '@/proto/store'
import { Downloads } from '@/ui/Downloads'
import { LiveZ } from '@/ui/LiveZ'
import { Results, wordsOf } from '@/ui/Results'
import { DownloadChip, SearchBar, SearchTop } from '@/ui/SearchArea'
import { UploadedResults } from '@/ui/UploadedResults'
import './live-z.css'

const reduced = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
const liveApi = createLiveApi()

type DockProps = { plan: PreviewPlan; onClearJobs: () => void }

/** `preview` and `Dock` come from main.tsx in prototype builds only; the live build passes neither. */
export function App({ adapter, preview, Dock }: { adapter: Adapter; preview: PreviewPlan | null; Dock?: ComponentType<DockProps> }) {
  const lib = useLibrary(adapter)
  const liveQuery = (lib.form.q.trim() || [lib.form.title, lib.form.author].filter(Boolean).join(' ').trim())
  const live = useLiveZ(liveApi, liveQuery)
  const viewer = useStore(viewerOf)
  const libraryItems = useStore((s) => s.items)
  const [fieldsOpen, setFieldsOpen] = useState(false)
  const [jobsOpen, setJobsOpen] = useState(false)
  const [stuck, setStuck] = useState(false)
  const [chipShown, setChipShown] = useState(false)
  const [savedDemo, setSavedDemo] = useState<string | null>(null)
  const toast = sharedToast
  const bar = useRef<HTMLFormElement>(null)
  const downloads = useRef<HTMLElement>(null)
  const results = useRef<HTMLElement>(null)
  const sentinel = useRef<HTMLDivElement>(null)

  /* Priority lane: the member's own uploads that match the query on screen. This is checked before any
     network catalogue, so a book already on the library host is the first result and needs no Source Z
     download. While a new search is running it uses the form being submitted; otherwise it follows the
     results currently shown. */
  const viewPhase = lib.view.phase
  const uploadParams =
    lib.empty ? null
    : viewPhase === 'results' || viewPhase === 'none' ? lib.view.shown
    : viewPhase === 'searching' || viewPhase === 'error' ? lib.params
    : null
  const uploadQ = uploadParams?.q ?? ''
  const uploadTitle = uploadParams?.title ?? ''
  const uploadAuthor = uploadParams?.author ?? ''
  const uploadMatches = useMemo(
    () => searchUploads(libraryItems, viewer?.id, { q: uploadQ, title: uploadTitle, author: uploadAuthor }),
    [libraryItems, viewer?.id, uploadQ, uploadTitle, uploadAuthor],
  )
  const uploadWords = useMemo(
    () => [...new Set([...wordsOf(uploadQ), ...wordsOf(uploadTitle), ...wordsOf(uploadAuthor)])],
    [uploadQ, uploadTitle, uploadAuthor],
  )

  /* Every search a person starts goes through the Search button, so it plays its own states
     (Search → Searching → Searched): Enter, a Try term, a source switch with words in the form. */
  const [press, setPress] = useState(0)
  const pressSearch = useCallback(() => setPress((n) => n + 1), [])
  useEffect(() => {
    if (!press) return
    // Right after a search the button still shows "Searched" and ignores clicks; the form change
    // returns it to idle one render later. Wait (a few frames at most) instead of dropping the press,
    // which used to make a Try chip or no-match suggestion do nothing when tapped straight away.
    // A short timer, not requestAnimationFrame, which does not run while the page is in the background.
    let timer = 0
    let tries = 0
    const attempt = () => {
      const button = bar.current?.querySelector<HTMLButtonElement>('.bar__go button')
      if (button && !button.disabled && button.getAttribute('aria-disabled') !== 'true') { button.click(); return }
      if (++tries < 40) timer = window.setTimeout(attempt, 25)
    }
    attempt()
    return () => window.clearTimeout(timer)
  }, [press])

  const scrollTo = useCallback((el: HTMLElement | null) => {
    if (!el) return
    const y = el.getBoundingClientRect().top + window.scrollY - (bar.current?.offsetHeight ?? 0) - 16
    window.scrollTo({ top: Math.max(0, y), behavior: reduced() ? 'auto' : 'smooth' })
  }, [])

  const onSearch = useCallback(() => {
    const run = lib.submit()
    // One Search button: local and Source Z live lookup start together. The live
    // hook is a no-op when the operator has turned live search off or unavailable.
    if (!adapter.demo) live.begin()
    run.then(
      () => {
        // On a phone the results start below the fold: bring them up under the frozen bar.
        const top = results.current?.getBoundingClientRect().top ?? 0
        if (top > window.innerHeight * 0.6) scrollTo(results.current)
      },
      () => {},
    )
    return run
  }, [adapter.demo, lib, live, scrollTo])

  /* One Refresh for the whole Results panel: the library index page on screen and the Source Z page on screen. */
  const onRefreshAll = useCallback(() => {
    void lib.reload()
    if (!adapter.demo && live.started) live.refresh()
  }, [adapter.demo, lib, live])

  /* "Did you mean": put the corrected words back in the fields they came from and search again
     (the Search button runs local and Source Z together, as for any search). */
  const onSuggest = useCallback(
    (s: SpellSuggestion) => {
      lib.setForm((f) => ({ ...f, q: s.q, title: s.title, author: s.author }))
      if (s.title || s.author) setFieldsOpen(true)
      pressSearch()
    },
    [lib, pressSearch],
  )

  const onSource = useCallback((code: string) => lib.selectSource(code) && pressSearch(), [lib, pressSearch])

  /* A Try term resets the form, fills the query and searches (copy deck B6). */
  const onTry = useCallback(
    (q: string) => {
      lib.setForm((f) => ({ ...f, q, title: '', author: '' }))
      pressSearch()
    },
    [lib, pressSearch],
  )

  const onQueue = useCallback(
    (rec: LibraryRecord, a: Action) => {
      lib.queue(rec, a).then(
        (res) => toast(res.already ? T.note.already : T.toast.queued, { description: rec.title, action: { label: T.toast.show, onAction: () => scrollTo(downloads.current) } }),
        (err: LibraryError) => toast.error(T.toast.notQueued, { description: err?.message }),
      )
    },
    [lib, toast, scrollTo],
  )

  const onLiveQueued = useCallback(
    (jobId: string, title: string, already?: boolean) => {
      void jobId
      lib.poll()
      toast(already ? T.note.already : T.toast.queued, { description: title, action: { label: T.toast.show, onAction: () => scrollTo(downloads.current) } })
    },
    [lib, toast, scrollTo],
  )

  /* Toasts for transfers that finish while the person looks elsewhere. */
  const seen = useRef<Record<string, string>>({})
  useEffect(() => {
    for (const j of lib.jobs) {
      const before = seen.current[j.id]
      if (before && before !== j.status) {
        if (j.status === 'ready') toast.success(T.toast.ready, { description: j.title })
        if (j.status === 'failed') toast.error(T.toast.failed, { description: j.title })
      }
      seen.current[j.id] = j.status
    }
  }, [lib.jobs, toast])

  /* Clear finished downloads: the toast reports the service's own counts. */
  const { clearJobs: clearDownloads, cancelJob: cancelJobRequest } = lib
  const onClearJobs = useCallback(
    async (ids: string[]) => {
      try {
        const result = await clearDownloads(ids)
        const out = result && typeof result === 'object' ? result : null
        const cleared = out?.cleared ?? 0
        const remaining = out?.remaining ?? 0
        const removed = out?.files_removed ?? 0
        let description = cleared === 1 ? T.toast.clearedDescOne : fill(T.toast.clearedDesc, { n: cleared })
        if (removed > 0) description += ' ' + (removed === 1 ? T.toast.clearedDeletedOne : fill(T.toast.clearedDeleted, { f: removed }))
        if (remaining > 0) description += ' ' + (remaining === 1 ? T.toast.clearedRemainOne : fill(T.toast.clearedRemain, { r: remaining }))
        toast.success(T.toast.cleared, { description })
      } catch (err) {
        toast.error(T.toast.clearFailed, { description: err instanceof Error ? err.message : undefined })
      }
    },
    [clearDownloads, toast],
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
      <main className="page" id="main" data-box="B0">
        <div className="page-band">
          <SearchTop lib={lib} fieldsOpen={fieldsOpen} onToggleFields={() => setFieldsOpen((o) => !o)} onSource={onSource} />
        </div>
        <div ref={sentinel} className="sentinel" aria-hidden />
        <SearchBar ref={bar} lib={lib} fieldsOpen={fieldsOpen} stuck={stuck} chip={chip} status={<Status lib={lib} />} onSearch={onSearch} />
        <div className="page-band">
        <Downloads ref={downloads} jobs={lib.jobs} retention={lib.retention} open={jobsOpen} onToggle={() => setJobsOpen((o) => !o)} onClearJobs={onClearJobs} onCancelJob={adapter.cancelJob ? onCancelJob : undefined} demo={!!adapter.demo} savedDemo={savedDemo} onSaveDemo={setSavedDemo} />
        <Results
          ref={results}
          lib={lib}
          demo={!!adapter.demo}
          onTry={onTry}
          onQueue={onQueue}
          onLocal={() => onSource('D0')}
          uploadedSlot={uploadMatches.length ? <UploadedResults matches={uploadMatches} words={uploadWords} demo={!!adapter.demo} /> : undefined}
          uploadedCount={uploadMatches.length}
          othersShown={uploadMatches.length > 0 || (!adapter.demo && live.started && (live.rows.length > 0 || live.loading))}
          indexHeading={uploadMatches.length > 0 || (!adapter.demo && live.started)}
          liveSlot={!adapter.demo ? <LiveZ lookup={live} onQueued={onLiveQueued} onOpenDownloads={() => scrollTo(downloads.current)} /> : undefined}
          onRefresh={onRefreshAll}
          onSuggest={onSuggest}
          refreshing={lib.view.paging || live.refreshing || live.paging}
          refreshVisible={!adapter.demo && live.started}
        />
        <footer className="foot col" data-box="B11">
          <p>{T.footLeft}</p>
          <p>{T.footRight}</p>
        </footer>
        </div>
      </main>
      {preview && Dock && <Dock plan={preview} onClearJobs={() => void clearDownloads(lib.jobs.map((j) => j.id))} />}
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
    text = fill(T.status.paging, { p: view.pagingTo ?? view.page + 1 })
  } else if (view.phase === 'error') {
    tone = view.fail === 'remote' ? 'warn' : 'crit'
    glyph = view.fail === 'offline' ? '○' : view.fail === 'remote' ? '!' : '×'
    text = view.fail === 'offline' ? T.status.offline : view.fail === 'remote' ? T.status.remoteDown : T.status.failed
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

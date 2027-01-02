import { useCallback, useDeferredValue, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { navigate, useRoute } from '@/app/router'
import { toast } from '@/app/toast'
import { T, fill } from '@/library/copy'
import { copiesApi } from '@/library/copies'
import { proQuestApi } from '@/library/proquest'
import { guardEchoes } from '@/library/echo'
import { detailsOfRecord, isTaken, noticeAtEnd, type Vault } from '@/library/found'
import { addressOf, hasTerms, termsOf, type SearchTerms } from '@/library/search-address'
import { nextCopies, nextIndex } from '@/library/section-filter'
import type { Action, Adapter, LibraryError, LibraryRecord, Notice, QueueResult, SpellSuggestion } from '@/library/types'
import { useLiveZ } from '@/library/useLiveZ'
import type { LiveApi } from '@/library/live-types'
import { isActive } from '@/library/jobs'
import { saveFile, useHandoff } from '@/library/useHandoff'
import type { SectionId } from '@/library/section-spy'
import { useLibrary, type Library } from '@/library/useLibrary'
import { useManyCopies } from '@/library/useManyCopies'
import { useProQuest } from '@/library/useProQuest'
import { useCopiesMode, useDeep, useSections } from '@/library/useSections'
import { Downloads } from './Downloads'
import { CheckIcon, DownloadIcon } from './icons'
import { LiveZ } from './LiveZ'
import { ManyCopies } from './ManyCopies'
import { ProQuest } from './ProQuest'
import { useTitle } from './parts'
import { Results } from './Results'
import { SectionFilter } from './SectionFilter'
import { SectionRail, type RailSection } from './SectionRail'
import { SearchBar, SearchTop } from './SearchArea'

const reduced = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
const NOWHERE = '/'
const OFFER_MS = 8000
const DEEPEN_MS = 800

export type LocalMatches = { count: number; list: ReactNode; files?: ReadonlySet<string> }
const RAIL_HEIGHT = 56
const isRailInHeader = () => window.matchMedia('(max-width: 1023px)').matches

export type RepositoryLane = { count: number; more: boolean; list: ReactNode; onTerms: (terms: SearchTerms | null) => void }

type Props = {
  adapter: Adapter
  liveApi: LiveApi
  find?: (terms: SearchTerms, among?: ReadonlySet<string>) => LocalMatches
  onTyped?: (terms: SearchTerms | null) => void
  shelf?: ReactNode
  vault?: Vault
  repositories?: RepositoryLane
  notes?: RepositoryLane
  lesson?: ReactNode
}

export function SearchScreen({ adapter, liveApi, find: findLocal, onTyped, shelf, vault, repositories: lane, notes: notesLane, lesson }: Props) {
  const hasLocal = !!findLocal
  const hasLane = !!lane
  const hasNotes = !!notesLane
  const { deep, deepen } = useDeep()
  const onNotice = ({ text, closed }: Notice) => {
    if (closed) deepen(false)
    toast.error(text)
  }
  const lib = useLibrary(adapter, deep, onNotice)
  const { params, view, fill: fillForm, again } = lib
  const words = params.q || [params.title, params.author].filter(Boolean).join(' ')
  const live = useLiveZ(liveApi, words)
  const copies = useManyCopies(copiesApi, words)
  const copiesReady = copies.status.search
  const proquest = useProQuest(proQuestApi, words)
  const proquestReady = proquest.status.search
  const { copiesMode, setCopiesMode } = useCopiesMode()
  const present = useMemo<SectionId[]>(() => [...(hasLocal ? ['sec-library' as const] : []), ...(hasNotes ? ['sec-notes' as const] : []), ...(hasLane ? ['sec-github' as const] : []), 'sec-zlib', ...(copiesReady || proquestReady ? ['sec-copies' as const] : []), 'sec-index'], [hasLocal, hasNotes, hasLane, copiesReady, proquestReady])
  const { on, toggle } = useSections(present)
  const find = on.has('sec-library') ? findLocal : undefined
  const repositories = on.has('sec-github') ? lane : undefined
  const notes = on.has('sec-notes') ? notesLane : undefined
  const hasZ = on.has('sec-zlib')
  const hasCopies = on.has('sec-copies')
  const asksCopies = hasCopies && copiesReady
  const copiesDeep = hasCopies && copiesMode === 'deep' && proquestReady
  const hasIndex = on.has('sec-index')
  const route = useRoute()
  const [fieldsOpen, setFieldsOpen] = useState(false)
  const [jobsOpen, setJobsOpen] = useState(false)
  const [stuck, setStuck] = useState(false)
  const bar = useRef<HTMLFormElement>(null)
  const downloads = useRef<HTMLElement>(null)
  const results = useRef<HTMLElement>(null)
  const sentinel = useRef<HTMLDivElement>(null)
  const guarded = !!vault
  useEffect(() => (guarded ? guardEchoes() : undefined), [guarded])

  const typed = useDeferredValue(params)
  const onTerms = lane?.onTerms
  const showsLane = !!repositories
  useEffect(() => onTerms?.(showsLane ? typed : null), [onTerms, showsLane, typed])
  const showsLocal = !!find
  useEffect(() => onTyped?.(showsLocal ? typed : null), [onTyped, showsLocal, typed])
  const askNotes = notesLane?.onTerms
  const showsNotes = !!notes
  useEffect(() => askNotes?.(showsNotes ? typed : null), [askNotes, showsNotes, typed])
  const [look, setLook] = useState(0)
  const lookAnew = useCallback(() => {
    setLook((n) => n + 1)
    vault?.look()
  }, [vault])
  const seenAt = `${look} ${route.path} ${addressOf(typed)}`
  const held = useRef<{ seenAt: string; files?: ReadonlySet<string> }>({ seenAt: '' })
  const local = useMemo(() => {
    const files = held.current.seenAt === seenAt ? held.current.files : undefined
    const matches = find?.(typed, files)
    held.current = { seenAt, files: files ?? matches?.files }
    return matches
  }, [find, typed, seenAt])

  const [press, setPress] = useState(0)
  const waiting = useRef(false)
  const pressSearch = useCallback(() => { waiting.current = true; setPress((n) => n + 1) }, [])
  useEffect(() => {
    let timer = 0
    let tries = 0
    const attempt = () => {
      if (!waiting.current) return
      const button = bar.current?.querySelector<HTMLButtonElement>('.bar__go button')
      if (button && !button.disabled && button.getAttribute('aria-disabled') !== 'true') { waiting.current = false; button.click() }
      else if (++tries < 40) timer = window.setTimeout(attempt, 25)
    }
    attempt()
    return () => window.clearTimeout(timer)
  }, [press])

  const address = useRef(NOWHERE)
  const goTo = useCallback((next: string) => {
    if (next === address.current) return
    address.current = next
    navigate(next, { keep: true })
  }, [])

  const search = useCallback((terms: SearchTerms) => {
    fillForm(terms)
    if (terms.title || terms.author) setFieldsOpen(true)
    if (hasTerms(terms)) pressSearch()
  }, [fillForm, pressSearch])

  const { reset: resetZ } = live
  const { begin: beginCopies, reset: resetCopies } = copies
  const { begin: beginProQuest, reset: resetProQuest } = proquest
  const resetLive = useCallback(() => {
    resetZ()
    resetCopies()
    resetProQuest()
  }, [resetZ, resetCopies, resetProQuest])
  const isAsked = lib.lit || view.phase === 'searching'
  const wasAsked = useRef(isAsked)
  wasAsked.current = isAsked
  const askedCopies = useRef(asksCopies)
  useEffect(() => {
    if (askedCopies.current === asksCopies) return
    askedCopies.current = asksCopies
    if (!asksCopies) resetCopies()
    else if (wasAsked.current) beginCopies()
  }, [asksCopies, beginCopies, resetCopies])
  const hasProQuest = useRef(proquest.started)
  hasProQuest.current = proquest.started
  useEffect(() => {
    if (!copiesDeep) return resetProQuest()
    if (!wasAsked.current || hasProQuest.current) return
    const timer = window.setTimeout(() => { if (!hasProQuest.current) beginProQuest() }, DEEPEN_MS)
    return () => window.clearTimeout(timer)
  }, [copiesDeep, beginProQuest, resetProQuest])
  useEffect(() => {
    const terms = termsOf(new URLSearchParams(location.search))
    const wanted = addressOf(terms)
    if (!lib.ready || location.pathname !== '/' || wanted === address.current) return
    address.current = wanted
    if (!hasTerms(terms)) resetLive()
    search(terms)
  }, [lib.ready, route, search, resetLive])

  const wasEmpty = useRef(true)
  useEffect(() => {
    const cleared = lib.empty && !wasEmpty.current
    wasEmpty.current = lib.empty
    if (!cleared || address.current === NOWHERE) return
    goTo(NOWHERE)
    resetLive()
    fillForm({ source: params.source, q: '', title: '', author: '' })
  }, [lib.empty, params.source, goTo, fillForm, resetLive])

  const scrollTo = useCallback((el: HTMLElement | null) => {
    if (!el) return
    const y = el.getBoundingClientRect().top + window.scrollY - (bar.current?.offsetHeight ?? 0) - (isRailInHeader() ? RAIL_HEIGHT : 0) - 16
    window.scrollTo({ top: Math.max(0, y), behavior: reduced() ? 'auto' : 'smooth' })
  }, [])
  const showDownloads = useCallback(() => scrollTo(downloads.current), [scrollTo])

  const hasJobs = lib.jobs.length > 0
  const hadJobs = useRef(hasJobs)
  useLayoutEffect(() => {
    const panel = downloads.current
    if (hasJobs && !hadJobs.current && panel && !CSS.supports('overflow-anchor', 'auto') && panel.getBoundingClientRect().top < 0) {
      window.scrollBy(0, panel.offsetHeight + (parseFloat(getComputedStyle(panel).marginTop) || 0))
    }
    hadJobs.current = hasJobs
  }, [hasJobs])

  const onSearch = () => {
    goTo(addressOf(params))
    lookAnew()
    const run = hasIndex ? lib.submit() : Promise.resolve(lib.settleEmpty())
    if (hasZ) live.begin()
    if (asksCopies) copies.begin()
    if (copiesDeep) proquest.begin()
    run.then(
      () => {
        const top = results.current?.getBoundingClientRect().top ?? 0
        if (top > window.innerHeight * 0.6) scrollTo(results.current)
      },
      () => {},
    )
    return run
  }

  const onPageFailed = (err: LibraryError) => { toast.error(T.toast.pageFailed, { description: err.message }) }
  const onPage = (dir: number) => { lib.goPage(dir).catch(onPageFailed) }
  useEffect(() => {
    if (!hasIndex || !wasAsked.current) return
    const timer = window.setTimeout(() => { again().catch((err: LibraryError) => toast.error(T.toast.pageFailed, { description: err.message })) }, params.deep ? DEEPEN_MS : 0)
    return () => window.clearTimeout(timer)
  }, [params.deep, hasIndex, again])
  const onRefresh = () => {
    lookAnew()
    if (hasIndex) lib.reload().catch(onPageFailed)
    if (hasZ && live.started) live.refresh()
    if (copies.started) copies.refresh()
    if (copiesDeep && proquest.started) proquest.refresh()
  }
  const isAlone = on.size === 1
  const onCopies = () => {
    const mode = !hasCopies ? 'off' : copiesDeep ? 'deep' : 'on'
    const next = nextCopies(mode, proquestReady, isAlone)
    if ((next === 'off') === hasCopies) toggle('sec-copies')
    setCopiesMode(next)
  }
  const onIndex = () => {
    const mode = !hasIndex ? 'off' : params.deep ? 'deep' : 'on'
    const next = nextIndex(mode, lib.canDeepen, isAlone)
    if ((next === 'off') === hasIndex) toggle('sec-index')
    deepen(next === 'deep')
    if (!isAsked) return
    if (next === 'off') lib.settleEmpty()
    else if (mode === 'off') lib.submit().catch(onPageFailed)
  }
  const onToggle = (id: SectionId) => {
    if (id === 'sec-copies') return onCopies()
    if (id === 'sec-index') return onIndex()
    const adds = !on.has(id)
    if (!adds && isAlone) return
    toggle(id)
    if (id === 'sec-zlib') {
      if (!adds) live.reset()
      else if (lib.lit) live.begin()
    }
  }

  const onSuggest = (s: SpellSuggestion) => search({ ...s, source: params.source })
  const onTry = (q: string) => search({ source: params.source, q, title: '', author: '' })

  const expectFile = useHandoff(lib.jobs)
  const vaultNow = useRef(vault)
  vaultNow.current = vault
  const offerOf = useCallback((jobId: string, title: string) => {
    const add = async () => {
      const why = await vaultNow.current?.addJob(jobId)
      if (why) toast.error(why, { description: title })
    }
    return { duration: OFFER_MS, action: { label: T.vault.add, onAction: add } }
  }, [])
  const unoffered = useRef(new Set<string>())
  const announce = useCallback(({ job_id, already, file_url }: QueueResult, title: string, offer = false) => {
    const show = { label: T.toast.show, onAction: showDownloads }
    if (!vault) {
      if (!already) expectFile(job_id)
      toast(already ? T.note.already : T.toast.queued, { description: title, action: show })
      return
    }
    if (offer) unoffered.current.delete(job_id)
    else unoffered.current.add(job_id)
    const notice = { id: job_id, description: title, ...(offer ? offerOf(job_id, title) : { action: show }) }
    if (file_url) {
      saveFile(file_url)
      toast.success(T.toast.ready, notice)
    } else {
      expectFile(job_id)
      toast(T.toast.queued, { ...notice, type: 'default' })
    }
    vault.look()
  }, [expectFile, offerOf, showDownloads, vault])

  const onQueue = (rec: LibraryRecord, action: Action, offer?: boolean) =>
    lib.queue(rec, action, vault && detailsOfRecord(rec, action)).then(
      (made) => announce(made, rec.title, offer),
      (err: LibraryError) => { if (!vault) toast.error(T.toast.notQueued, { description: err?.message }) },
    )

  const { poll, clearJobs, cancelJob } = lib
  const onLiveQueued = useCallback((made: QueueResult, title: string, offer?: boolean) => {
    void poll()
    announce(made, title, offer)
  }, [poll, announce])

  const seen = useRef<Record<string, string>>({})
  useEffect(() => {
    for (const job of lib.jobs) {
      const before = seen.current[job.id]
      if (before && before !== job.status) {
        const known = vaultNow.current
        const end = known ? noticeAtEnd(job, known.placeOfJob(job.id), known) : 'plain'
        const notice = { description: job.title, ...(known && { id: job.id }) }
        if (job.status === 'ready' && end !== 'quiet') toast.success(T.toast.ready, { ...notice, ...(end === 'offer' && !unoffered.current.has(job.id) && offerOf(job.id, job.title)) })
        const isTold = toast.toasts().some(({ id, type }) => id === job.id && type === 'error')
        if (job.status === 'failed' && !isTold) toast.error(T.toast.failed, { ...notice, action: undefined })
      }
      seen.current[job.id] = job.status
    }
  }, [lib.jobs, offerOf])

  useEffect(() => {
    for (const { id, action } of toast.toasts()) {
      if (vault && action?.label === T.vault.add && isTaken(vault.placeOfJob(id))) toast.dismiss(id)
    }
  }, [vault])

  const onClearJobs = (ids: string[]) => clearJobs(ids).then(
    () => {
      ids.forEach((id) => toast.dismiss(id))
      toast.success(T.toast.cleared)
    },
    (err: Error) => { toast.error(T.toast.clearFailed, { description: err.message }) },
  )
  const onCancelJob = (id: string) => cancelJob(id).then(
    () => { toast.dismiss(id) },
    (err: Error) => { toast.error(T.toast.cancelFailed, { description: err.message }) },
  )

  useEffect(() => {
    const el = sentinel.current
    if (!el) return
    const io = new IntersectionObserver(([e]) => setStuck(!e.isIntersecting))
    io.observe(el)
    return () => io.disconnect()
  }, [])

  const focused = useRef(false)
  useEffect(() => {
    if (focused.current || !lib.ready) return
    focused.current = true
    if (window.matchMedia?.('(pointer: fine)').matches) bar.current?.querySelector<HTMLInputElement>('input[name="q"]')?.focus({ preventScroll: true })
  }, [lib.ready])

  useTitle(lib.settled ? view.shown?.q || view.shown?.title || view.shown?.author : '')

  const active = lib.jobs.filter(isActive)
  const loaded = active.reduce((sum, job) => sum + (job.loaded || 0), 0)
  const total = active.reduce((sum, job) => sum + (job.total || 0), 0)
  const progress = total ? `${Math.floor((loaded / total) * 100)}%` : String(active.length || lib.jobs.length)

  const indexCount =
    view.phase === 'results' ? `${view.items.length}${view.hasMore ? '+' : ''}`
    : view.phase === 'none' ? '0'
    : view.phase === 'searching' ? '…'
    : '–'
  const zlibCount =
    !live.started ? '–'
    : live.result ? `${live.rows.length}${live.result.total_pages > 1 ? '+' : ''}`
    : live.loading ? '…'
    : '0'
  const copiesRows = (copies.page?.rows.length ?? 0) + (copiesDeep ? (proquest.page?.rows.length ?? 0) : 0)
  const copiesMore = Boolean(copies.page && copies.page.next !== null) || Boolean(copiesDeep && proquest.page && proquest.page.next !== null)
  const copiesLoading = copies.loading || (copiesDeep && proquest.loading)
  const copiesCount =
    !copies.started && !(copiesDeep && proquest.started) ? '–'
    : copies.page || (copiesDeep && proquest.page) ? `${copiesRows}${copiesMore ? '+' : ''}`
    : copiesLoading ? '…'
    : '0'
  const busy = new Set<SectionId>([
    ...(live.loading || live.refreshing || live.paging ? ['sec-zlib' as const] : []),
    ...(copiesLoading ? ['sec-copies' as const] : []),
    ...(view.phase === 'searching' || view.paging ? ['sec-index' as const] : []),
  ])
  const matches = local?.count ?? 0
  const repositoryMatches = repositories?.count ?? 0
  const noteMatches = notes?.count ?? 0
  const sections: RailSection[] = [
    ...(find ? [{ id: 'sec-library' as const, count: lib.empty ? '–' : String(matches), ready: matches > 0 }] : []),
    ...(notes ? [{ id: 'sec-notes' as const, count: lib.empty ? '–' : `${noteMatches}${notes.more ? '+' : ''}`, ready: noteMatches > 0 }] : []),
    ...(repositories ? [{ id: 'sec-github' as const, count: lib.empty ? '–' : `${repositoryMatches}${repositories.more ? '+' : ''}`, ready: repositoryMatches > 0 }] : []),
    ...(hasZ ? [{ id: 'sec-zlib' as const, count: zlibCount, ready: live.started }] : []),
    ...(hasCopies ? [{ id: 'sec-copies' as const, count: copiesCount, ready: copies.started || (copiesDeep && proquest.started), deep: copiesDeep }] : []),
    ...(hasIndex ? [{ id: 'sec-index' as const, count: indexCount, ready: view.phase !== 'initial', deep: params.deep }] : []),
  ]

  return (
    <main className="page">
      <div className="page-band">
        <SearchTop filter={<SectionFilter present={present} on={on} busy={busy} deepens={lib.canDeepen} isDeep={hasIndex && params.deep} copiesDeepen={proquestReady} isCopiesDeep={copiesDeep} onToggle={onToggle} />} fieldsOpen={fieldsOpen} onToggleFields={() => setFieldsOpen((open) => !open)} />
      </div>
      <div ref={sentinel} className="sentinel" aria-hidden />
      <SearchBar ref={bar} lib={lib} fieldsOpen={fieldsOpen} stuck={stuck} status={<Status lib={lib} />} onSearch={onSearch} onSuggest={onSuggest} />
      <div className="page-band">
        {hasJobs && <Downloads ref={downloads} jobs={lib.jobs} vault={vault} open={jobsOpen} onToggle={() => setJobsOpen((open) => !open)} onClearJobs={onClearJobs} onCancelJob={onCancelJob} />}
        <div className="railed col">
          <SectionRail sections={sections} isHeaderHeld={stuck}>
            {hasJobs && (
              <GlassButton size="md" className="rail__chip" data-active={active.length > 0} icon={active.length ? <DownloadIcon /> : <CheckIcon />} iconPosition="start" onClick={showDownloads} aria-label={fill(T.chipA11y, { a: active.length, r: lib.jobs.length - active.length })}>
                <span className="rail__chip-word">{progress}</span>
              </GlassButton>
            )}
          </SectionRail>
          <Results
            ref={results}
            lib={lib}
            stale={!lib.empty && lib.settled && !lib.lit}
            onTry={onTry}
            onQueue={onQueue}
            vault={vault}
            onClear={() => search({ source: params.source, q: '', title: '', author: '' })}
            shelf={shelf}
            uploadedSlot={matches > 0 && local?.list}
            hasIndex={hasIndex}
            notesSlot={notes && (noteMatches > 0 && notes.list)}
            githubSlot={repositories && (repositoryMatches > 0 && repositories.list)}
            othersShown={matches > 0 || noteMatches > 0 || repositoryMatches > 0 || copies.started || (copiesDeep && proquest.started) || (hasZ && live.started && (live.rows.length > 0 || live.loading))}
            liveSlot={hasZ && <LiveZ lookup={live} alone={view.phase === 'none' && !matches && !noteMatches && !repositoryMatches && !copies.started && !(copiesDeep && proquest.started)} vault={vault} jobs={lib.jobs} onQueued={onLiveQueued} />}
            copiesSlot={hasCopies ? (
              <div className="copies-stage" data-copies-stage={copiesDeep ? 'deep' : 'on'}>
                <ManyCopies copies={copies} vault={vault} onQueued={onLiveQueued} />
                {copiesDeep && <ProQuest lookup={proquest} jobs={lib.jobs} onQueued={onLiveQueued} onCancelJob={onCancelJob} />}
              </div>
            ) : undefined}
            onPage={onPage}
            onRefresh={onRefresh}
            refreshing={view.paging || live.refreshing || live.paging || (copies.loading && !!copies.page) || (copiesDeep && proquest.loading && !!proquest.page)}
          />
        </div>
      </div>
      {lib.canDeepen && lesson}
    </main>
  )
}

function Status({ lib }: { lib: Library }) {
  const { view } = lib
  const from = (view.page - 1) * view.pageSize + 1
  const shownQ = view.shown ? view.shown.q || view.shown.title || view.shown.author : ''
  let text = ''
  if (view.phase === 'searching') text = T.status.searching
  else if (view.paging) text = fill(T.status.paging, { p: view.page })
  else if (view.phase === 'error') text = T.status.failed
  else if (lib.lit) text = view.phase === 'none' ? T.status.none : fill(T.status.shown, { from, to: from + view.items.length - 1 })
  else if (!lib.empty && view.shown) text = fill(T.status.stale, { q: shownQ })
  return <p className="visually-hidden" role="status">{text}</p>
}

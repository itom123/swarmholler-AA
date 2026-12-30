import { forwardRef, useMemo, type ReactNode } from 'react'
import { GlassButton, GlassButtonGroup, GlassButtonGroupItem, GlassButtonGroupText } from '@/components/liquid-glass'
import { copyWithToast } from '@/library/clipboard'
import { T, fill, pad } from '@/library/copy'
import { deedsFor, detailsOfRecord, formatOf, isTaken, kindOf, namesOfRecord, type Deed, type Vault } from '@/library/found'
import { foundAs } from '@/library/found-name'
import { shortAuthors } from '@/library/names'
import type { Action, LibraryRecord, Source } from '@/library/types'
import type { ActState, Library } from '@/library/useLibrary'
import { usePaged } from '@/library/paging'
import { AlertIcon, ArrowLeftIcon, ArrowRightIcon, BooksIcon, CheckIcon, CloseIcon, DownloadIcon, ExternalIcon, GlobeIcon, IndexIcon, OfflineIcon, RefreshIcon, SearchEmptyIcon, SearchIcon } from './icons'
import { FoundActions, useRoom } from './FoundActions'
import { HereChip } from './HereChip'
import { Hit, wordsOf } from './Hit'
import { ListPager } from './ListPager'
import { MoreMenu, type MenuEntry } from './MoreMenu'
import { SectionHead } from './SectionHead'
import { INK, SOFT } from './tones'

type Queue = (rec: LibraryRecord, a: Action, offer?: boolean) => Promise<void>

type Props = {
  lib: Library
  stale: boolean
  onTry: (q: string) => void
  onQueue: Queue
  vault?: Vault
  onLocal: () => void
  onClear: () => void
  uploadedSlot: ReactNode
  notesSlot?: ReactNode
  githubSlot?: ReactNode
  hasIndex: boolean
  shelf: ReactNode
  othersShown: boolean
  liveSlot: ReactNode
  copiesSlot?: ReactNode
  onRemote?: () => void
  onRefresh: () => void
  onPage: (dir: number) => void
  refreshing: boolean
}

export const Results = forwardRef<HTMLElement, Props>(function Results({ lib, stale, onTry, onQueue, vault, onLocal, onClear, uploadedSlot, notesSlot, githubSlot, hasIndex, shelf, othersShown, liveSlot, copiesSlot, onRemote, onRefresh, onPage, refreshing }, ref) {
  const { view, src } = lib
  const room = useRoom()
  const remote = usePaged(view.remote ? view.items : [], view.shownKey ?? '')
  const items = view.remote ? remote.items : view.items
  const from = view.remote ? remote.from : (view.page - 1) * view.pageSize
  const width = from + items.length > 99 ? 3 : 2
  const paged = view.phase === 'results' && !view.remote && (view.page > 1 || view.hasMore)
  const words = useMemo(() => wordsOf(view.shown), [view.shown])
  const idle = view.phase === 'initial' && !othersShown

  return (
    <section ref={ref} id="lib-results" className="panel col" aria-labelledby="lib-res-title" tabIndex={-1} data-phase={view.phase}>
      <header className={idle && !shelf ? 'visually-hidden' : 'panel__head'}>
        <h2 id="lib-res-title" className="panel__title">{idle && shelf ? T.recent : T.results}</h2>
        {!idle && (
          <div className="panel__actions">
            <GlassButton size="md" material="tinted" className={`${SOFT} w-10 !px-0`} onClick={onRefresh} disabled={refreshing || view.phase === 'searching'} aria-label={T.refreshAllA11y} title={T.refreshAll}>
              {refreshing ? <span className="spin" /> : <RefreshIcon />}
            </GlassButton>
          </div>
        )}
      </header>

      <div id="sec-library" data-paged="">{uploadedSlot}</div>
      {notesSlot !== undefined && <div id="sec-notes" data-paged="">{notesSlot}</div>}
      {githubSlot !== undefined && <div id="sec-github" data-paged="">{githubSlot}</div>}
      <div id="sec-zlib" data-paged="" data-stale={stale || undefined}>{liveSlot}</div>
      {copiesSlot !== undefined && <div id="sec-copies" data-paged="" data-stale={stale || undefined}>{copiesSlot}</div>}
      <div id="sec-index" data-paged="" data-stale={stale || undefined}>
        {idle && (shelf || <Initial src={src} onTry={onTry} />)}
        {view.phase === 'searching' && <Searching />}
        {view.phase === 'error' && <Fail kind={view.fail ?? 'search'} refusal={view.refusal} onRetry={lib.submit} onLocal={onLocal} />}
        {view.phase === 'none' && (hasIndex || !othersShown) && <NoMatches lib={lib} compact={othersShown} onTry={onTry} onLocal={onLocal} onRemote={onRemote} onClear={onClear} />}
        {view.phase === 'results' && (
          <section className="lane" aria-labelledby="index-title">
            <SectionHead tone="index" icon={IndexIcon} title={T.sections.index} id="index-title" from={from} count={items.length}>
              {onRemote && <GlassButton size="sm" material="tinted" className={SOFT} icon={<GlobeIcon />} iconPosition="start" onClick={onRemote}>{T.useRemote}</GlassButton>}
            </SectionHead>
            <ol className="recs" data-paging={view.paging && !view.early ? 'true' : 'false'} aria-busy={view.paging}>
              {items.map((rec, i) => (
                <RecordCard key={rec.key} rec={rec} n={from + i + 1} width={width} words={words} acts={lib.acts} onQueue={onQueue} found={vault && { vault, room, onForget: lib.forget }} />
              ))}
            </ol>
            {paged && (
              <footer className="lane__foot">
                <Pager label={fill(T.page, { p: view.page })} ariaLabel={T.indexPagesA11y} canPrev={view.page > 1} canNext={view.hasMore} busy={view.paging} onPrev={() => onPage(-1)} onNext={() => onPage(1)} />
              </footer>
            )}
            {view.remote && <ListPager page={remote.page} pages={remote.pages} step={remote.step} label={T.indexPagesA11y} className="lane__foot" />}
          </section>
        )}
      </div>
    </section>
  )
})

function Initial({ src, onTry }: { src: Source; onTry: (q: string) => void }) {
  const remote = src.kind === 'remote'
  return (
    <div className="pre" data-kind={src.kind}>
      <span className="pre__tile" aria-hidden>{remote ? <GlobeIcon className="size-7" /> : <BooksIcon className="size-7" />}</span>
      {!remote && src.examples.length > 0 && (
        <div className="try" role="group" aria-label={T.tryLabel}>
          {src.examples.map((q) => (
            <GlassButton key={q} size="md" material="tinted" className={SOFT} icon={<SearchIcon />} iconPosition="start" onClick={() => onTry(q)}>{q}</GlassButton>
          ))}
        </div>
      )}
    </div>
  )
}

function NoMatches({ lib, compact, onTry, onLocal, onRemote, onClear }: { lib: Library; compact: boolean; onTry: (q: string) => void; onLocal: () => void; onRemote?: () => void; onClear: () => void }) {
  const { src, view } = lib
  const shown = view.shown
  const q = (shown?.q || [shown?.title, shown?.author].filter(Boolean).join(' ') || '').trim()
  const shownQ = q.length > 60 ? q.slice(0, 57) + '…' : q
  const last = (shown?.q ?? '').trim().split(/\s+/).pop() ?? ''
  const prefix = shown?.q && src.kind !== 'remote' && /^[\p{L}\p{N}]{3,}$/u.test(last) ? shown.q.trim() + '*' : null
  const actions = (
    <div className="nomatch__acts">
      {prefix && <GlassButton size="md" material="tinted" className={SOFT} icon={<SearchIcon />} iconPosition="start" onClick={() => onTry(prefix)}>{prefix}</GlassButton>}
      {src.code !== 'D0' && <GlassButton size="md" material="tinted" className={SOFT} icon={<BooksIcon />} iconPosition="start" onClick={onLocal}>{T.useLocal}</GlassButton>}
      {onRemote && <GlassButton size="md" material="tinted" className={SOFT} icon={<GlobeIcon />} iconPosition="start" onClick={onRemote}>{T.useRemote}</GlassButton>}
      {!compact && <GlassButton size="md" material="tinted" className={SOFT} icon={<CloseIcon />} iconPosition="start" onClick={onClear}>{T.clearSearch}</GlassButton>}
    </div>
  )
  if (compact) {
    return (
      <section className="lane lane--empty" role="status" aria-label={T.sections.index}>
        <SectionHead tone="index" icon={IndexIcon} title={T.sections.index}><span className="lane-head__none">{T.none}</span></SectionHead>
        {(prefix || onRemote || src.code !== 'D0') && actions}
      </section>
    )
  }
  return (
    <div className="nomatch" role="status">
      <span className="nomatch__tile" aria-hidden><SearchEmptyIcon className="size-7" /></span>
      <h3 className="nomatch__title">{shownQ ? fill(T.noneTitleQ, { q: shownQ }) : T.none}</h3>
      {actions}
    </div>
  )
}

function Searching() {
  return (
    <div>
      <p className="visually-hidden" role="status">{T.search.pending}</p>
      <ol className="recs recs--skeleton" aria-hidden>
        {[0, 1, 2].map((i) => (
          <li key={i} className="rec rec--skeleton">
            <span className="sk sk--n" />
            <div className="rec__body">
              <span className="sk sk--title" />
              <span className="sk sk--by" />
              <span className="sk sk--chips" />
            </div>
            <div className="rec__side">
              <span className="sk sk--act" />
            </div>
          </li>
        ))}
      </ol>
    </div>
  )
}

function Fail({ kind, refusal, onRetry, onLocal }: { kind: 'search' | 'offline' | 'remote'; refusal: { status: number; text: string } | null; onRetry: () => Promise<void>; onLocal: () => void }) {
  return (
    <div className={`callout callout--${kind === 'remote' ? 'warn' : 'crit'} fail`} role="alert">
      <p className="callout__head">
        {kind === 'offline' ? <OfflineIcon className="size-5" /> : kind === 'remote' ? <GlobeIcon className="size-5" /> : <AlertIcon className="size-5" />}
        {refusal ? refusal.text || T.refusedTitle : kind === 'offline' ? T.offlineTitle : kind === 'remote' ? T.remoteTitle : T.failTitle}
      </p>
      <div className="fail__acts">
        {refusal?.status !== 400 && <GlassButton size="md" material="tinted" className={INK} onClick={() => void onRetry().catch(() => {})}>{T.retry}</GlassButton>}
        {kind === 'remote' && <GlassButton size="md" material="tinted" className={SOFT} onClick={onLocal}>{T.useLocal}</GlassButton>}
      </div>
    </div>
  )
}

export function Pager({ label, ariaLabel, canPrev, canNext, busy, onPrev, onNext, className = SOFT }: {
  label: string; ariaLabel: string; canPrev: boolean; canNext: boolean; busy: boolean; onPrev: () => void; onNext: () => void; className?: string
}) {
  return (
    <GlassButtonGroup aria-label={ariaLabel} size="md" material="tinted" className={className}>
      <GlassButtonGroupItem disabled={!canPrev || busy} onClick={onPrev} aria-label={T.prev}>
        <ArrowLeftIcon />
      </GlassButtonGroupItem>
      <GlassButtonGroupText>{label}</GlassButtonGroupText>
      <GlassButtonGroupItem disabled={!canNext || busy} onClick={onNext} aria-label={T.next}>
        <ArrowRightIcon />
      </GlassButtonGroupItem>
    </GlassButtonGroup>
  )
}

type Found = { vault: Vault; room: boolean; onForget: (rec: LibraryRecord) => void }

export function RecordCard({
  rec, n, width, words, acts, onQueue, found,
}: { rec: LibraryRecord; n: number; width: number; words: string[]; acts: Record<string, ActState>; onQueue: Queue; found?: Found }) {
  const note = found ? undefined : rec.actions.map((a) => acts[rec.key + '|' + a.id]).find((s) => s?.note)
  const st = (a: Action) => acts[rec.key + '|' + a.id]
  const open = (href: string | undefined, external = true) => {
    if (!href) return
    if (external) window.open(href, '_blank', 'noopener')
    else window.location.assign(href)
  }
  const authors = rec.authors.join(' · ')
  const [first, ...others] = rec.actions
  const run = (a: Action) => {
    if (a.kind === 'open') open(a.href)
    else void onQueue(rec, a, found && offered(rec, a, found.vault))
  }
  const entries: MenuEntry[] = [
    ...others.map((a): MenuEntry => ({ label: a.label, onSelect: () => run(a), disabled: st(a)?.state === 'busy' })),
    '-',
    ...rec.links.map((l): MenuEntry => ({ label: l.label, onSelect: () => open(l.href, l.external) })),
    ...(rec.checksum ? [{ label: T.copy, onSelect: () => void copyWithToast(rec.checksum!, T.copied) }] : []),
  ]
  const busy = first && st(first)?.state === 'busy'
  const own = found && first?.result && <FoundRecord {...found} rec={rec} first={first} st={st} entries={entries.length > 1 ? entries : []} onQueue={onQueue} />

  return (
    <li className="rec" data-source={rec.source}>
      <span className="rec__n">{pad(n, width)}</span>
      <div className="rec__body">
        <h4 className="rec__title"><Hit text={rec.title} words={words} /></h4>
        {authors && <p className="rec__by" title={authors}><Hit text={shortAuthors(authors, words)} words={words} /></p>}
        <ul className="chips">
          {rec.format && <li className="chip chip--format">{rec.format}</li>}
          {rec.type && <li className="chip">{rec.type}</li>}
          {rec.year && <li className="chip">{rec.year}</li>}
          {rec.language && <li className="chip">{rec.language}</li>}
          {first && <HereChip vault={found?.vault} names={namesOfRecord(rec)} details={detailsOfRecord(rec, first)} />}
          {rec.seeders === 0 && <li className="chip chip--warn">{T.noSeeds}</li>}
        </ul>
        {note?.note && (
          <p className="live" aria-live="polite" data-tone={note.tone ?? 'busy'}>
            {note.tone === 'crit' ? <AlertIcon className="size-3.5 shrink-0" /> : note.tone ? <CheckIcon className="size-3.5 shrink-0" /> : <span className="spin spin--sm" />}
            {note.note}
          </p>
        )}
      </div>
      <div className="rec__side">
        {own || first && (
          <GlassButton
            size="md"
            material="tinted"
            className={INK}
            icon={busy ? <span className="spin" /> : first.kind === 'open' ? <ExternalIcon /> : <DownloadIcon />}
            iconPosition="start"
            disabled={busy}
            data-queued={st(first)?.state === 'queued' ? '' : undefined}
            data-row=""
            onClick={() => run(first)}
          >
            {first.label}
          </GlassButton>
        )}
        {!own && entries.length > 1 && <MoreMenu label={fill(T.moreA11y, { title: rec.title })} entries={entries} row={!first} />}
      </div>
    </li>
  )
}

const deedsOf = (rec: LibraryRecord, action: Action, vault: Vault) => deedsFor(formatOf(rec, action), kindOf(rec, action), vault)
const offered = (rec: LibraryRecord, action: Action, vault: Vault) => deedsOf(rec, action, vault).includes('add') && !isTaken(vault.place(namesOfRecord(rec)))

function FoundRecord({ rec, first, st, entries, vault, room, onQueue, onForget }: Found & {
  rec: LibraryRecord; first: Action; st: (a: Action) => ActState | undefined; entries: MenuEntry[]; onQueue: Queue
}) {
  const place = vault.place(namesOfRecord(rec))
  const slip = rec.actions.find((a) => st(a)?.state === 'error')
  const press = (deed: Deed, action = first) => {
    if (deed === 'download') return onQueue(rec, action, offered(rec, action, vault))
    if (!action.result) return
    onForget(rec)
    return vault[deed](action.result, detailsOfRecord(rec, action))
  }
  const again = () => {
    if (slip) return press('download', slip)
    press(place.at === 'failed' ? place.again : 'add', rec.actions.find(({ result }) => result && place.at === 'failed' && foundAs(result) === place.found))
  }
  return (
    <FoundActions
      row
      title={rec.title}
      tone={INK}
      place={place}
      deeds={deedsOf(rec, first, vault)}
      room={room}
      busy={st(first)?.state === 'busy'}
      trouble={slip && st(slip)?.note}
      entries={entries}
      entryBusy={rec.actions.some((a) => a !== first && st(a)?.state === 'busy')}
      onDeed={press}
      onAgain={again}
      onWarm={vault.warm}
    />
  )
}

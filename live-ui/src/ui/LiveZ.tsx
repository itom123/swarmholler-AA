import { useEffect, useRef, type ReactNode } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { GlassDialog, GlassDialogClose, GlassDialogContent, GlassDialogDescription, GlassDialogFooter, GlassDialogTitle } from '@/components/liquid-glass/glass-dialog'
import { T } from '@/library/copy'
import { asksFirst, deedsFor, detailsOfRow, hasFile, isSaved, namesOfRow, resultOfRow, type Deed, type Place, type Vault } from '@/library/found'
import { LZ } from '@/library/live-copy'
import type { LiveRow } from '@/library/live-types'
import type { Job, QueueResult } from '@/library/types'
import { saveFile } from '@/library/useHandoff'
import type { LiveLookup } from '@/library/useLiveZ'
import { SECTION_PAGE_SIZE } from '@/library/paging'
import { ageStamp } from '@/library/time'
import { ConfirmDialog } from './ConfirmDialog'
import { FoundActions, comingLabel, useKeptFocus, useRoom } from './FoundActions'
import { HereChip } from './HereChip'
import { AlertIcon, DownloadIcon, ExternalIcon, GlobeIcon } from './icons'
import { Chip, Facts, Meter } from './parts'
import { revealSection } from './ListPager'
import { Pager } from './Results'
import { SectionHead } from './SectionHead'
import { SOFT } from './tones'

const LIVE_PAGE_SIZE = SECTION_PAGE_SIZE
const ZLIB_BTN = 'bg-[#0a84ff] text-white sz-btn-glow'
const ZLIB_PAGER = 'bg-[#0a84ff]/[0.10] text-[#0a3d86] dark:bg-[#0a84ff]/20 dark:text-[#eaf5ff]'

type Props = { lookup: LiveLookup; alone: boolean; vault?: Vault; jobs: readonly Job[]; onQueued: (made: QueueResult, title: string, offer?: boolean) => void }

type Desk = {
  place: Place
  deeds: Deed[]
  off: boolean
  busy: boolean
  trouble?: string
  run: (deed: Deed) => unknown
  press: (deed: Deed) => unknown
  again: () => unknown
}

const sizeOf = (row: LiveRow) => row.size_text || (row.size_bytes == null ? '' : `${(row.size_bytes / 1048576).toFixed(1)} MB`)

function savedAge(value: string | null | undefined): string {
  const parsed = value ? Date.parse(value) : NaN
  return LZ.saved(Number.isFinite(parsed) ? ageStamp(Date.now() - parsed) : '')
}

function statusMessage(lookup: LiveLookup): string | null {
  const code = lookup.error?.code ?? (lookup.result?.notice as string | null | undefined) ?? null
  if (code) {
    switch (code) {
      case 'signed_out': return LZ.signedOut
      case 'network': return LZ.network
      case 'rate_limited': return LZ.rateLimited
      case 'circuit_open': return LZ.circuit
      case 'timeout': return LZ.timeout
      case 'disabled': return LZ.off
      case 'not_installed': case 'bad_output': case 'unavailable': return LZ.unavailable
      default: break
    }
  }
  if (lookup.status?.available === 'signed_out') return LZ.signedOut
  if (lookup.status?.available === 'unavailable') return LZ.unavailable
  return null
}

function laneGate(lookup: LiveLookup): string | null {
  const status = lookup.status
  if (!status) return null
  if (status.downloads_enabled !== true) return LZ.downloadsOff
  if (status.available === 'signed_out') return LZ.signedOut
  if (status.quota === 'exhausted' || status.allowance?.remaining === 0) return LZ.quotaOut
  if (status.available !== 'ready' && status.available !== 'busy') return statusMessage(lookup) ?? LZ.unavailable
  return null
}

const rowGate = (row: LiveRow) => (!isSaved(row) && /^\.?zip$/i.test(row.extension ?? '') ? LZ.zipUnsupported : null)

function queueErrorText(code: string): string {
  switch (code) {
    case 'quota_exhausted': case 'client_cap': return LZ.quotaOut
    case 'signed_out': return LZ.signedOut
    case 'busy': return LZ.busy
    case 'disabled': return LZ.downloadsOff
    default: return LZ.unavailable
  }
}

function whyNot(code: string): string {
  switch (code) {
    case 'quota_exhausted': case 'client_cap': return LZ.why.none
    case 'signed_out': return LZ.why.signedOut
    case 'busy': return LZ.why.busy
    case 'disabled': return LZ.why.off
    default: return LZ.why.silent
  }
}

function deskOf(row: LiveRow, vault: Vault, { lookup, jobs, onQueued }: Pick<Props, 'lookup' | 'jobs' | 'onQueued'>): Desk {
  const place = vault.place(namesOfRow(row))
  const deeds = deedsFor(row.extension, 'book', vault)
  const details = detailsOfRow(row)
  const order = lookup.orders[row.id]
  const free = isSaved(row) || (place.at === 'failed' && place.kept) || (place.at === 'nowhere' && jobs.some((job) => job.id === place.jobId && hasFile(job)))
  const trouble = order && order !== 'busy' ? whyNot(order.code) : undefined
  const run = (deed: Deed) => {
    if (deed === 'download') return lookup.fetchNow(row, details).then((made) => { if (made) onQueued(made, row.title, deeds.includes('add') && place.at !== 'here') })
    lookup.mark(row)
    return vault[deed](resultOfRow(row), details).then(lookup.lookAgain)
  }
  const press = (deed: Deed) => (asksFirst(free, lookup.status?.allowance, vault.waiting(jobs)) ? lookup.askFetch(row, deed) : run(deed))
  const again = () => press(trouble ? 'download' : place.at === 'failed' ? place.again : 'add')
  return { place, deeds, off: !free && !!laneGate(lookup), busy: order === 'busy', trouble, run, press, again }
}

export function LiveZ({ lookup, alone, vault, jobs, onQueued }: Props) {
  const previousQueue = useRef<string | null>(null)
  useEffect(() => {
    if (!lookup.queued || lookup.queued.job_id === previousQueue.current) return
    previousQueue.current = lookup.queued.job_id
    onQueued(lookup.queued, lookup.queued.title)
  }, [lookup.queued, onQueued])
  const { lookAgain } = lookup
  const waiting = vault?.waiting(jobs) ?? 0
  const waited = useRef(waiting)
  useEffect(() => {
    if (waited.current !== waiting) lookAgain()
    waited.current = waiting
  }, [waiting, lookAgain])
  const desk = vault && ((row: LiveRow) => deskOf(row, vault, { lookup, jobs, onQueued }))

  return (
    <>
      {lookup.showPrivacy && (
        <aside className="sz-privacy" role="note" aria-label="Live search privacy notice">
          <p>{LZ.privacy}</p>
          <GlassButton size="md" material="tinted" className={SOFT} onClick={lookup.dismissPrivacy}>{LZ.gotIt}</GlassButton>
        </aside>
      )}
      {lookup.started && <LivePanel vault={vault} lookup={lookup} alone={alone} desk={desk} onWarm={vault?.warm} />}
      {lookup.selected && <DetailDialog lookup={lookup} row={lookup.selected} desk={desk?.(lookup.selected)} />}
      {lookup.confirming && <ConfirmFetch lookup={lookup} {...lookup.confirming} desk={desk?.(lookup.confirming.row)} />}
    </>
  )
}

function LivePanel({ lookup, alone, vault, desk, onWarm = () => {} }: { lookup: LiveLookup; alone: boolean; vault?: Vault; desk?: (row: LiveRow) => Desk; onWarm?: () => void }) {
  const { result, rows } = lookup
  const room = useRoom()
  const message = statusMessage(lookup)
  const gate = laneGate(lookup)
  const count = rows.length
  const from = result ? (result.page - 1) * LIVE_PAGE_SIZE : 0
  const width = from + count > 99 ? 3 : 2
  const allowance = lookup.status?.downloads_enabled ? lookup.status.allowance : null
  const left = allowance ? LZ.left(allowance) : ''
  const empty = !lookup.loading && !message && !!result && count === 0
  const lane = useRef<HTMLElement>(null)
  const shownPage = useRef(result?.page ?? 1)
  useEffect(() => {
    const page = result?.page ?? 1
    if (page === shownPage.current || lookup.paging) return
    shownPage.current = page
    if (lane.current) revealSection(lane.current)
  }, [result?.page, lookup.paging])
  if (empty && alone) return null
  return (
    <section ref={lane} className={`lane${empty ? ' lane--empty' : ''}`} aria-labelledby="sz-live-title" aria-live="polite" data-state={lookup.loading && !result ? 'loading' : count ? 'results' : 'empty'}>
      <SectionHead tone="zlib" icon={GlobeIcon} title={LZ.title} id="sz-live-title" from={from} count={count}>
        {empty && <span className="lane-head__none">{LZ.empty}</span>}
        {result?.state === 'stale' && <Chip tone="warn">{savedAge(result.cached_at)}</Chip>}
        {left && <Chip title={allowance ? LZ.allowanceLeft(allowance) : undefined}>{left}</Chip>}
      </SectionHead>
      {message && (
        <div className="sz-note" role="status">
          <AlertIcon className="size-4 shrink-0" /><p>{message}</p>
          <GlassButton size="sm" material="tinted" className={SOFT} onClick={lookup.refresh}>{LZ.tryAgain}</GlassButton>
        </div>
      )}
      {!message && gate && count > 0 && <p className="sz-note" role="status"><AlertIcon className="size-4 shrink-0" />{gate}</p>}
      {lookup.queueError && <p className="sz-note" role="alert"><AlertIcon className="size-4 shrink-0" />{queueErrorText(lookup.queueError.code)}</p>}
      {lookup.loading && !result && (
        <ol className="recs recs--skeleton" aria-label={LZ.searching}>
          {[0, 1, 2].map((n) => <li className="rec rec--zlib rec--skeleton" key={n}><span className="sk sk--n" /><div className="rec__body"><span className="sk sk--title" /><span className="sk sk--by" /></div></li>)}
        </ol>
      )}
      {count > 0 && (
        <ol className="recs" data-paging={lookup.paging ? 'true' : 'false'} aria-busy={lookup.paging}>
          {rows.map((row, i) => {
            const own = desk?.(row)
            const reason = !own || own.place.at === 'nowhere' ? rowGate(row) : null
            return (
              <LiveRowCard key={row.id} row={row} n={from + i + 1} width={width} lookup={lookup} vault={vault}>
                {reason ? <span className="rec__reason">{reason}</span>
                  : own ? <FoundActions {...own} title={row.title} tone={ZLIB_BTN} room={room} onDeed={own.press} onAgain={own.again} onWarm={onWarm} />
                  : <LiveAction row={row} lookup={lookup} gate={gate} />}
              </LiveRowCard>
            )
          })}
        </ol>
      )}
      {result && result.total_pages > 1 && (
        <footer className="lane__foot">
          <Pager label={LZ.pageOf(result.page, result.total_pages)} ariaLabel={LZ.pagesA11y} className={ZLIB_PAGER} canPrev={result.page > 1} canNext={result.page < result.total_pages} busy={lookup.paging || lookup.loading} onPrev={() => lookup.goPage(-1)} onNext={() => lookup.goPage(1)} />
        </footer>
      )}
    </section>
  )
}

function LiveAction({ row, lookup, gate }: { row: LiveRow; lookup: LiveLookup; gate: string | null }) {
  const local = isSaved(row)
  return (
    <GlassButton
      size="md"
      material="tinted"
      className={local ? SOFT : ZLIB_BTN}
      icon={local ? <ExternalIcon /> : <DownloadIcon />}
      iconPosition="start"
      disabled={(!local && !!(gate ?? rowGate(row))) || lookup.openingLocal || lookup.queueing}
      onClick={() => { if (local) void lookup.openLocal(row); else lookup.askFetch(row) }}
    >
      {local ? LZ.open : LZ.download}
    </GlassButton>
  )
}

function LiveRowCard({ row, n, width, lookup, vault, children }: { row: LiveRow; n: number; width: number; lookup: LiveLookup; vault?: Vault; children: ReactNode }) {
  const size = sizeOf(row)
  return (
    <li className="rec rec--zlib" data-source="ZLIB" data-live={row.id}>
      <span className="rec__n">{String(n).padStart(width, '0')}</span>
      <div className="rec__body">
        <h4 className="rec__title">
          <button type="button" className="rec__open" data-row="" onClick={() => void lookup.openRow(row)}>{row.title}</button>
        </h4>
        {row.authors.length > 0 && <p className="rec__by">{row.authors.join(' · ')}</p>}
        <ul className="chips">
          {row.extension && <li className="chip chip--format">{row.extension}</li>}
          {row.year != null && <li className="chip">{row.year}</li>}
          {row.language && <li className="chip">{row.language}</li>}
          {size && <li className="chip">{size}</li>}
          {row.publisher && <li className="chip chip--long">{row.publisher}</li>}
          <HereChip vault={vault} names={namesOfRow(row)} details={detailsOfRow(row)} />
          {LZ.localLabel[row.local.state] && <li className="chip chip--file">{LZ.localLabel[row.local.state]}</li>}
        </ul>
      </div>
      <div className="rec__side">{children}</div>
    </li>
  )
}

function ConfirmFetch({ lookup, row, deed, desk }: { lookup: LiveLookup; row: LiveRow; deed: Deed; desk?: Desk }) {
  const allowance = lookup.status?.allowance
  const waiting = lookup.slotRetrying ? LZ.slotRetrying : lookup.status?.download_active ? LZ.queueBehind : ''
  const cost = desk ? LZ.last : lookup.status?.quota === 'unknown' ? LZ.quotaUnknown : allowance ? LZ.allowanceUse(allowance) : ''
  return (
    <ConfirmDialog
      title={LZ.confirmTitle[deed](row.title)}
      text={[row.extension, sizeOf(row), cost].filter(Boolean).join(' · ')}
      confirm={T.vault[deed]}
      onConfirm={desk ? () => void desk.run(deed) : lookup.confirmFetch}
      onClose={lookup.cancelFetch}
      back={desk && `[data-live="${row.id}"] [role="progressbar"]`}
    >
      {waiting && <p className="file-note" role="status">{waiting}</p>}
    </ConfirmDialog>
  )
}

function DetailDialog({ lookup, row, desk }: { lookup: LiveLookup; row: LiveRow; desk?: Desk }) {
  const rows: [string, string][] = [
    [LZ.publisher, row.publisher ?? ''],
    [LZ.year, row.year == null ? '' : String(row.year)],
    [LZ.language, row.language ?? ''],
    [LZ.format, row.extension ?? ''],
    [LZ.size, sizeOf(row)],
    [LZ.rating, row.rating == null ? '' : String(row.rating)],
    [LZ.isbn, row.isbns.join(', ')],
  ]
  return (
    <GlassDialog open onOpenChange={(open: boolean) => !open && lookup.closeRow()}>
      <GlassDialogContent>
        <GlassDialogTitle>{row.title}</GlassDialogTitle>
        {row.authors.length > 0 && <GlassDialogDescription>{row.authors.join(' · ')}</GlassDialogDescription>}
        <div className="file-info" aria-busy={lookup.detailLoading}><Facts rows={rows.filter(([, value]) => value)} /></div>
        {desk ? <KeptFocus state={desk.place.at}><FoundAnswers lookup={lookup} row={row} desk={desk} /></KeptFocus> : <LiveAnswers lookup={lookup} row={row} />}
      </GlassDialogContent>
    </GlassDialog>
  )
}

function LiveAnswers({ lookup, row }: { lookup: LiveLookup; row: LiveRow }) {
  const local = isSaved(row)
  const blocked = rowGate(row) ?? (local ? null : laneGate(lookup))
  return (
    <>
      {blocked && <p className="file-note">{blocked}</p>}
      <GlassDialogFooter>
        <GlassDialogClose>{LZ.close}</GlassDialogClose>
        {!blocked && <GlassDialogClose variant="solid" onClick={() => { if (local) void lookup.openLocal(row); else lookup.askFetch(row) }}>{local ? LZ.open : LZ.download}</GlassDialogClose>}
      </GlassDialogFooter>
    </>
  )
}

function KeptFocus({ state, children }: { state: string; children: ReactNode }) {
  return <div className="contents" {...useKeptFocus(state)}>{children}</div>
}

function FoundAnswers({ lookup, row, desk }: { lookup: LiveLookup; row: LiveRow; desk: Desk }) {
  const { place, deeds, off, trouble, press, again } = desk
  const close = <GlassDialogClose key="close" data-main="">{LZ.close}</GlassDialogClose>
  const answer = (label: string, onClick: () => unknown, main = false) => (
    <GlassDialogClose key={label} variant={main ? 'solid' : 'quiet'} onClick={() => void onClick()}>{label}</GlassDialogClose>
  )
  if (place.at === 'coming') {
    return (
      <>
        <Meter label={comingLabel(row.title)} share={place.share} />
        <GlassDialogFooter>{close}{place.stop && answer(T.vault.cancel, place.stop)}</GlassDialogFooter>
      </>
    )
  }
  if (place.at === 'here') {
    return (
      <GlassDialogFooter>
        {close}
        {answer(T.vault.download, () => saveFile(place.file), !place.link)}
        {place.link && answer(T.vault.read, () => place.open(), true)}
      </GlassDialogFooter>
    )
  }
  const failed = trouble ?? (place.at === 'failed' ? place.why : null)
  const blocked = (place.at === 'nowhere' ? rowGate(row) : null) ?? (off ? laneGate(lookup) : null)
  const note = blocked ?? failed
  const [main, ...rest] = failed ? [] : deeds
  const others = failed ? deeds.filter((deed) => (deed === 'download') === !trouble) : rest
  const buttons = others.map((deed) => answer(T.vault[deed], () => press(deed)))
  return (
    <>
      {note && <p className="file-note" role="status">{note}</p>}
      <GlassDialogFooter>
        {close}
        {!blocked && (buttons.length > 1 ? <div key="others" className="found-pair">{buttons}</div> : buttons)}
        {!blocked && (main ? answer(T.vault[main], () => press(main), true) : answer(T.vault.again, again, true))}
      </GlassDialogFooter>
    </>
  )
}

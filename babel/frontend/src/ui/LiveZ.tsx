import { useEffect, useRef } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { LZ } from '@/library/live-copy'
import type { LiveRow } from '@/library/live-types'
import type { LiveLookup } from '@/library/useLiveZ'
import { AlertIcon, CheckIcon, CloseIcon, DashIcon, DownloadIcon, GlobeIcon, InfoIcon, SearchEmptyIcon } from './icons'
import { Pager } from './Results'

const SOFT = 'bg-black/[0.06] text-[#1d1d1f] dark:bg-white/10 dark:text-white'
const INK = 'bg-[#1d1d1f] text-white dark:bg-[#f5f5f7] dark:text-[#1d1d1f]'
const ZLIB_BTN = 'bg-[#0a84ff] text-white sz-btn-glow'
/** Cancel in the confirmation: tinted glass coloured by an ordinary background, the kit's documented way (no !important). */
const CANCEL_BTN = 'bg-white text-[#0b3f8f] ring-[1.5px] ring-inset ring-[#0a6ed2]/55 hover:bg-[#eef7ff] dark:bg-[#244a78] dark:text-white dark:ring-[#a0d7ff]/70 dark:hover:bg-[#2f5d94]'

/** Source Z page arrows: the same glass group as the library index pager, in the lane's blue. */
/** Rows per live page; matches SEARCH_PAGE_SIZE in zlib_live.py. */
const LIVE_PAGE_SIZE = 20
const pad = (n: number, w: number) => String(n).padStart(w, '0')
const ZLIB_PAGER = 'bg-[#0a84ff]/[0.10] text-[#0a3d86] dark:bg-[#0a84ff]/20 dark:text-[#eaf5ff]'

type Props = {
  lookup: LiveLookup
  onQueued?: (jobId: string, title: string, already?: boolean) => void
  onOpenDownloads?: () => void
}

function ageLabel(value: string | null | undefined): string {
  if (!value) return LZ.justNow
  const parsed = Date.parse(value)
  if (!Number.isFinite(parsed)) return LZ.unknownAge
  const minutes = Math.max(0, Math.floor((Date.now() - parsed) / 60000))
  if (minutes < 1) return LZ.justNow
  if (minutes < 60) return `${minutes} min`
  const hours = Math.floor(minutes / 60)
  if (hours < 48) return `${hours} h`
  return `${Math.floor(hours / 24)} d`
}

function formatSize(row: LiveRow): string {
  if (row.size_text) return row.size_text
  if (row.size_bytes == null) return 'Size not provided'
  return `${(row.size_bytes / 1048576).toFixed(1)} MB`
}

function localLabel(row: LiveRow): string {
  switch (row.local.state) {
    case 'verified': return LZ.localVerified
    case 'catalogue': return LZ.localCatalogue
    case 'possible': return LZ.localPossible
    default: return ''
  }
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
  // A running download ('busy' from older hosts) is not an error: new downloads queue behind it.
  return null
}

/** Why no live download can start right now, for every row alike (shown once, in the lane). */
function laneGate(lookup: LiveLookup): string | null {
  const status = lookup.status
  if (!status) return null
  if (status.downloads_enabled !== true) return LZ.downloadsOff
  if (status.available === 'signed_out') return LZ.signedOutAction
  if (status.quota === 'exhausted') return LZ.quotaOut
  if (status.allowance?.remaining === 0) return LZ.quotaExceeded
  // 'busy' (a download already running, older hosts) is deliberately allowed: the request queues.
  if (status.available !== 'ready' && status.available !== 'busy') return statusMessage(lookup) ?? LZ.unavailable
  return null
}

/** A reason that applies to this row only (shown on the card). */
function rowGate(row: LiveRow): string | null {
  if (row.local.state === 'verified') return null
  // ZIP collections fail the library host's file check after the download has already used an
  // allowance, so they are not offered until ZIP handling exists (report §11, §12.5).
  if (/^zip$/i.test((row.extension ?? '').replace(/^\./, ''))) return LZ.zipUnsupported
  return null
}

function gateReason(lookup: LiveLookup, row: LiveRow): string | null {
  if (row.local.state === 'verified') return null
  return rowGate(row) ?? laneGate(lookup)
}

function queueErrorText(code: string): string {
  switch (code) {
    case 'quota_exhausted': return LZ.quotaExhaustedShort
    case 'client_cap': return LZ.quotaExceeded
    case 'signed_out': return LZ.signedOut
    case 'busy': return LZ.busy
    case 'disabled': return LZ.downloadsOff
    case 'invalid_id': case 'unknown_book': return LZ.unavailable
    default: return LZ.unavailable
  }
}

export function LiveZ({ lookup, onQueued, onOpenDownloads }: Props) {
  const previousQueue = useRef<string | null>(null)
  useEffect(() => {
    if (!lookup.queued || lookup.queued.job_id === previousQueue.current) return
    previousQueue.current = lookup.queued.job_id
    onQueued?.(lookup.queued.job_id, lookup.queued.title, lookup.queued.already)
  }, [lookup.queued, onQueued])

  return (
    <div className="sz-live">
      {lookup.showPrivacy && (
        <aside className="sz-privacy" role="note" aria-label="Live search privacy notice">
          <InfoIcon className="size-5 shrink-0" /><p>{LZ.privacy}</p>
          <GlassButton size="md" material="tinted" className={SOFT} onClick={lookup.dismissPrivacy}>{LZ.gotIt}</GlassButton>
        </aside>
      )}
      {lookup.started && <LivePanel lookup={lookup} onOpenDownloads={onOpenDownloads} />}
      {lookup.selected && <DetailDrawer lookup={lookup} onOpenDownloads={onOpenDownloads} />}
      {lookup.confirming && <ConfirmDownload lookup={lookup} row={lookup.confirming} />}
    </div>
  )
}

function LivePanel({ lookup, onOpenDownloads }: { lookup: LiveLookup; onOpenDownloads?: () => void }) {
  const result = lookup.result
  const message = statusMessage(lookup)
  const gate = laneGate(lookup)
  const stale = result?.state === 'stale'
  const count = result?.rows.length ?? 0
  const age = ageLabel(result?.cached_at)
  const paged = !!result && result.total_pages > 1
  // Numbers continue across pages, like the library index (page 2 starts at 21).
  const offset = result ? (result.page - 1) * LIVE_PAGE_SIZE : 0
  const width = offset + count > 99 ? 3 : 2
  const lane = useRef<HTMLElement>(null)
  const shownPage = useRef(result?.page ?? 1)
  useEffect(() => {
    // After a page flip from the arrows at the end of the lane, bring the new page's first card into view.
    const page = result?.page ?? 1
    if (page !== shownPage.current && !lookup.paging) {
      shownPage.current = page
      const top = lane.current?.getBoundingClientRect().top ?? 0
      // Instant: a smooth scroll is cancelled by the layout shift of the new cards arriving.
      if (top < 0) lane.current?.scrollIntoView({ block: 'start' })
    }
  }, [result?.page, lookup.paging])
  const freshness = result ? (result.state === 'stale' ? 'may be stale' : result.state === 'cached' ? LZ.cachedAge(age) : LZ.justNow) : ''
  return (
    <section ref={lane} className="sz-zlib" aria-labelledby="sz-live-title" aria-live="polite" data-state={lookup.loading && !result ? 'loading' : count ? 'results' : 'empty'}>
      <header className="sz-zlib__head">
        <div className="sz-zlib__heading">
          <span className="sz-zlib__orb" aria-hidden><GlobeIcon /></span>
          <div>
            <h3 id="sz-live-title" className="sz-zlib__title">
              {LZ.title}
              {result && count > 0 && <span className="count sz-zlib__count">{`[ ${pad(offset + 1, width)}–${pad(offset + count, width)} ]`}</span>}
            </h3>
            <p className="sz-zlib__meta">
              {result ? [paged ? LZ.pageOf(result.page, result.total_pages) : `${count} ${count === 1 ? 'result' : 'results'}`, freshness].join(' · ') : lookup.loading ? LZ.searching : ''}
            </p>
            {lookup.status?.allowance && lookup.status.downloads_enabled && (
              <p className="sz-zlib__allowance" data-empty={lookup.status.allowance.remaining === 0 || undefined}>
                {LZ.allowanceLeft(lookup.status.allowance)}
              </p>
            )}
          </div>
        </div>
        {lookup.queued && onOpenDownloads && (
          <div className="sz-zlib__actions">
            <GlassButton size="md" material="tinted" className={SOFT} onClick={onOpenDownloads}>{LZ.openDownloads}</GlassButton>
          </div>
        )}
      </header>
      {stale && <p className="sz-note sz-note--warn"><AlertIcon className="size-4 shrink-0" />{result?.cached_at ? LZ.staleNote(age) : LZ.staleUnknown}</p>}
      {message && <div className="sz-state" role="status"><AlertIcon className="size-5 shrink-0" /><p>{message}</p><GlassButton size="md" material="tinted" className={SOFT} onClick={lookup.refresh}>{LZ.tryAgain}</GlassButton></div>}
      {!message && gate && result && count > 0 && <p className="sz-note sz-note--warn" role="status"><AlertIcon className="size-4 shrink-0" />{gate}</p>}
      {lookup.queued && (
        <p className="sz-banner sz-banner--ok" role="status"><CheckIcon className="size-4 shrink-0" />{lookup.queued.already ? LZ.alreadyLocal : LZ.jobQueued}{onOpenDownloads && <button type="button" className="sz-link" onClick={onOpenDownloads}>{LZ.openDownloads}</button>}</p>
      )}
      {lookup.queueError && <p className="sz-banner sz-banner--error" role="alert"><AlertIcon className="size-4 shrink-0" />{queueErrorText(lookup.queueError.code)}</p>}
      {lookup.loading && !result && <div className="sz-skeleton" aria-label="Live catalogue results loading">{[0, 1, 2].map((n) => <div className="sz-skeleton__row" key={n}><span /><span /><span /></div>)}</div>}
      {!lookup.loading && !message && result && count === 0 && (
        <div className="sz-state sz-state--empty" role="status"><SearchEmptyIcon className="size-5 shrink-0" /><div><p>{LZ.empty}</p><p>{LZ.emptyHint}</p></div></div>
      )}
      {result && count > 0 && (
        <ol className="recs recs--zlib" data-paging={lookup.paging ? 'true' : 'false'} aria-busy={lookup.paging}>
          {lookup.rows.map((row, i) => <LiveRowCard key={row.id} row={row} n={offset + i + 1} width={width} lookup={lookup} />)}
        </ol>
      )}
      {lookup.error && result && result.rows.length > 0 && <p className="sz-note sz-note--warn"><AlertIcon className="size-4 shrink-0" />{LZ.partialFail}</p>}
      {paged && result && (
        <footer className="sz-zlib__foot">
          <Pager label={LZ.pageOf(result.page, result.total_pages)} ariaLabel={LZ.pagesA11y} className={ZLIB_PAGER} canPrev={result.page > 1} canNext={result.page < result.total_pages} busy={lookup.paging || lookup.loading} onPrev={() => lookup.goPage(-1)} onNext={() => lookup.goPage(1)} />
        </footer>
      )}
      <p className="sz-caveat">{LZ.fetchCaveat}</p>
    </section>
  )
}

function LiveRowCard({ row, n, width, lookup }: { row: LiveRow; n: number; width: number; lookup: LiveLookup }) {
  const verified = row.local.state === 'verified'
  const reason = gateReason(lookup, row)
  const ownReason = rowGate(row)
  const busy = lookup.openingLocal
  const primaryLabel = verified ? (row.local.job_id ? LZ.openSaved : LZ.openLocal) : LZ.download
  const primaryAction = () => { if (verified) void lookup.openLocal(row); else lookup.askFetch(row) }
  return (
    <li className="rec rec--zlib" data-source="ZLIB">
      <span className="rec__n rec__n--zlib">{String(n).padStart(width, '0')}</span>
      <div className="rec__body">
        <h4 className="rec__title">
          <button type="button" className="sz-row__title" onClick={() => void lookup.openRow(row)}>{row.title}</button>
        </h4>
        <p className="rec__by" data-missing={row.authors.length ? undefined : ''}>{row.authors.length ? row.authors.join(' · ') : LZ.unknownAuthor}</p>
        <ul className="chips">
          {row.year != null && <li className="chip">{row.year}</li>}
          {row.language && <li className="chip">{row.language}</li>}
          {row.extension && <li className="chip chip--format">{row.extension}</li>}
          {row.publisher && <li className="chip sz-chip-publisher">{row.publisher}</li>}
          {(row.size_text || row.size_bytes != null) && <li className="chip">{formatSize(row)}</li>}
          {row.local.state !== 'none' && (
            <li className={`chip ${verified ? 'chip--file' : 'chip--nofile'}`}>
              {verified ? <CheckIcon className="size-3.5" /> : <DashIcon className="size-3.5" />}
              {localLabel(row)}
            </li>
          )}
          <li className="chip chip--zlib" aria-label={LZ.badgeAria}>
            <GlobeIcon className="size-3.5" />
            <span className="mono">ZLIB</span>
          </li>
        </ul>
      </div>
      <div className="rec__side">
        <div className="acts">
          <GlassButton
            size="md"
            material="tinted"
            className={verified ? SOFT : ZLIB_BTN}
            icon={verified ? <CheckIcon /> : <DownloadIcon />}
            iconPosition="start"
            disabled={(!verified && !!reason) || busy || lookup.queueing}
            onClick={primaryAction}
          >
            {verified ? primaryLabel : LZ.download}
          </GlassButton>
        </div>
        <button type="button" className="sz-details-link" onClick={() => void lookup.openRow(row)}>{LZ.details} →</button>
        {!verified && ownReason && <p className="sz-row-reason">{ownReason}</p>}
      </div>
    </li>
  )
}

function ConfirmDownload({ lookup, row }: { lookup: LiveLookup; row: LiveRow }) {
  const format = row.extension || 'format unknown'
  return (
    <div className="sz-modal-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) lookup.cancelFetch() }}>
      <div className="sz-confirm" role="alertdialog" aria-modal="true" aria-labelledby="sz-confirm-title">
        <h3 id="sz-confirm-title">{LZ.confirmTitle}</h3>
        <p>{LZ.confirmBody(row.title, format, formatSize(row))}</p>
                    <p>{lookup.status?.allowance ? LZ.allowanceUse(lookup.status.allowance) : LZ.quotaLine}</p>
        {lookup.status?.quota === 'unknown' && <p className="sz-confirm__warn">{LZ.quotaUnknownWarn}</p>}
        {(lookup.slotRetrying || lookup.status?.download_active) && <p className="sz-confirm__note" role="status">{lookup.slotRetrying ? LZ.slotRetrying : LZ.queueBehind(lookup.status?.download_waiting ?? 0)}</p>}
        <div><GlassButton size="md" material="tinted" className={ZLIB_BTN} icon={<DownloadIcon />} iconPosition="start" onClick={() => void lookup.confirmFetch()} disabled={lookup.queueing}>{lookup.queueing ? (lookup.slotRetrying ? LZ.slotRetrying : LZ.queueing) : LZ.confirm}</GlassButton><GlassButton size="md" material="tinted" className={CANCEL_BTN} onClick={lookup.cancelFetch} disabled={lookup.queueing}>{LZ.cancel}</GlassButton></div>
      </div>
    </div>
  )
}

function DetailDrawer({ lookup, onOpenDownloads }: { lookup: LiveLookup; onOpenDownloads?: () => void }) {
  const row = lookup.selected!
  const closeButton = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    closeButton.current?.focus()
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') lookup.closeRow() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [lookup])
  const verified = row.local.state === 'verified'
  const reason = gateReason(lookup, row)
  const primaryLabel = verified ? (row.local.job_id ? LZ.openSaved : LZ.openLocal) : LZ.download
  return (
    <div className="sz-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) lookup.closeRow() }}>
      <aside className="sz-drawer" role="dialog" aria-modal="true" aria-label="Live catalogue result details" aria-labelledby="sz-detail-title">
        <header className="sz-drawer__head">
          <div><p className="sz-eyebrow">{LZ.detailHeading}</p><h2 id="sz-detail-title">{row.title}</h2></div>
          <button ref={closeButton} type="button" className="sz-close" onClick={lookup.closeRow} aria-label={LZ.close}><CloseIcon /></button>
        </header>
        <p className="sz-drawer__authors">{row.authors.length ? row.authors.join(' · ') : LZ.unknownAuthor}</p>
        <dl className="sz-details">
          <Detail label={LZ.publisher} value={row.publisher || null} />
          <Detail label={LZ.year} value={row.year == null ? null : String(row.year)} />
          <Detail label={LZ.language} value={row.language || null} />
          <Detail label={LZ.format} value={row.extension || null} />
          <Detail label={LZ.size} value={row.size_text || (row.size_bytes == null ? null : formatSize(row))} />
          <Detail label={LZ.rating} value={row.rating == null ? null : String(row.rating)} />
          <Detail label={LZ.isbn} value={row.isbns.length ? row.isbns.join(', ') : null} />
        </dl>
        {lookup.detailLoading && <p className="sz-drawer__note">Loading details…</p>}
        {lookup.detailUnavailable && <p className="sz-drawer__note">{LZ.noDetail}</p>}
        <p className="sz-drawer__provenance"><GlobeIcon className="size-4 shrink-0" />{LZ.localExpl[row.local.state]} {LZ.provenance}</p>
        {lookup.queued && (
          <p className="sz-drawer__success" role="status"><CheckIcon className="size-4" />{lookup.queued.already ? LZ.alreadyLocal : LZ.jobQueued} {onOpenDownloads && <button type="button" className="sz-link" onClick={onOpenDownloads}>{LZ.openDownloads}</button>}</p>
        )}
        {lookup.queueError && <p className="sz-drawer__error" role="alert"><AlertIcon className="size-4" />{queueErrorText(lookup.queueError.code)}</p>}
        <div className="sz-drawer__action">
          <GlassButton size="lg" material="tinted" className={verified ? SOFT : ZLIB_BTN} icon={verified ? <CheckIcon /> : <DownloadIcon />} iconPosition="start" disabled={(!verified && !!reason) || lookup.queueing || lookup.openingLocal} onClick={() => { if (verified) void lookup.openLocal(row); else lookup.askFetch(row) }}>{primaryLabel}</GlassButton>
          {!verified && reason && <p>{reason}</p>}
          {!verified && !reason && lookup.status?.quota === 'unknown' && <p>{LZ.quotaUnknownWarn}</p>}
          {!verified && !reason && lookup.status?.quota === 'available' && <p>{LZ.quotaLine}</p>}
        </div>
      </aside>
    </div>
  )
}

function Detail({ label, value }: { label: string; value: string | null }) {
  return <><dt>{label}</dt><dd>{value == null || value === '' ? '—' : value}</dd></>
}

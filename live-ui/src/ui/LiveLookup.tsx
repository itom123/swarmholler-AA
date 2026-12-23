import { useEffect, useRef } from 'react'
import type { SVGProps } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { Switch } from '@/components/liquid-glass/controls/Switch'
import { T, fill } from '@/library/copy'
import type { LiveAdmin, LiveRow } from '@/library/types'
import type { LiveLookup } from '@/library/useLive'
import { AlertIcon, ArrowRightIcon, CheckIcon, CloseIcon, DownloadIcon, GlobeIcon, InfoIcon } from './icons'
import { INK, SOFT } from './Results'

const RefreshIcon = (props: SVGProps<SVGSVGElement>) => (
  <svg {...props} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M19 8.5A7.5 7.5 0 1 0 20 14" /><path d="M19 4.5v4h-4" /></svg>
)
type Props = {
  lookup: LiveLookup
  onQueueStarted?: (jobId: string, title: string, already?: boolean) => void
  onOpenLocal?: (row: LiveRow) => void
}

export function LiveLookup({ lookup, onQueueStarted, onOpenLocal }: Props) {
  const previousQueue = useRef<string | null>(null)
  useEffect(() => {
    if (!lookup.queued || lookup.queued.job_id === previousQueue.current) return
    previousQueue.current = lookup.queued.job_id
    onQueueStarted?.(lookup.queued.job_id, lookup.confirming?.title ?? lookup.selected?.title ?? T.live.title, lookup.queued.already)
  }, [lookup.confirming, lookup.queued, lookup.selected, onQueueStarted])

  if (lookup.adminOpen) return <LiveAdminPanel lookup={lookup} />

  const entry = lookup.status?.search_enabled ? (
    <div className="live-entry">
      <div>
        <p className="live-entry__title">{T.live.title}</p>
        <p className="live-entry__text">{T.live.entryHint}</p>
      </div>
      <GlassButton size="md" material="tinted" className={INK} icon={<GlobeIcon />} iconPosition="start" onClick={lookup.begin} disabled={!lookup.query || lookup.loading}>
        {lookup.query ? fill(T.live.searchFor, { q: lookup.query }) : T.live.searchAction}
      </GlassButton>
    </div>
  ) : lookup.status && !lookup.status.search_enabled ? (
    <p className="live-entry live-entry--muted" role="note">{T.live.off}</p>
  ) : null

  return (
    <>
      {entry}
      {lookup.showPrivacy && <PrivacyNotice onDismiss={lookup.dismissPrivacy} />}
      {lookup.started && <LivePanel lookup={lookup} onOpenLocal={onOpenLocal} />}
      {lookup.selected && <DetailDrawer lookup={lookup} onQueueStarted={onQueueStarted} onOpenLocal={onOpenLocal} />}
    </>
  )
}

function PrivacyNotice({ onDismiss }: { onDismiss: () => void }) {
  return (
    <aside className="live-privacy" role="note" aria-label="Live search privacy notice">
      <InfoIcon className="size-5 shrink-0" />
      <p>{T.live.privacy}</p>
      <GlassButton size="sm" material="tinted" className={SOFT} onClick={onDismiss}>{T.live.privacyDismiss}</GlassButton>
    </aside>
  )
}

function statusMessage(lookup: LiveLookup): string | null {
  if (lookup.error) {
    switch (lookup.error.code) {
      case 'signed_out': return T.live.signedOut
      case 'network': return T.live.network
      case 'rate_limited': return T.live.rateLimited
      case 'circuit_open': return T.live.circuit
      case 'timeout': return T.live.timeout
      case 'busy': return T.live.busy
      case 'disabled': return T.live.off
      case 'not_installed': return T.live.unavailable
      default: return T.live.unavailable
    }
  }
  if (lookup.status?.available === 'signed_out') return T.live.signedOut
  if (lookup.status?.available === 'unavailable') return T.live.unavailable
  if (lookup.status?.available === 'busy') return T.live.busy
  return null
}

function ageLabel(value: string | null | undefined): string {
  if (!value) return T.live.justNow
  const parsed = Date.parse(value)
  if (!Number.isFinite(parsed)) return T.live.cachedShort
  const hours = Math.max(0, Math.floor((Date.now() - parsed) / 3600000))
  if (hours < 1) return T.live.justNow
  return hours < 48 ? `${hours}h ago` : `${Math.floor(hours / 24)}d ago`
}

function formatSize(row: LiveRow): string {
  if (row.size_text) return row.size_text
  if (row.size_bytes == null) return '—'
  return `${(row.size_bytes / 1048576).toFixed(1)} MB`
}

function localLabel(row: LiveRow): string {
  switch (row.local.state) {
    case 'verified': return T.live.localVerified
    case 'catalogue': return T.live.localCatalogue
    case 'possible': return T.live.localPossible
    default: return T.live.localNone
  }
}

function LivePanel({ lookup, onOpenLocal }: { lookup: LiveLookup; onOpenLocal?: (row: LiveRow) => void }) {
  const result = lookup.result
  const message = statusMessage(lookup)
  const stale = result?.state === 'stale'
  return (
    <section className="live-panel" aria-labelledby="live-title" aria-live="polite" data-state={lookup.loading && !result ? 'loading' : result?.rows.length ? 'results' : 'empty'}>
      <header className="live-panel__head">
        <div>
          <h2 id="live-title" className="live-panel__title"><span className="live-panel__mark">LIVE</span>{T.live.title}</h2>
          <p className="live-panel__meta">
            {result ? `${fill(T.live.resultCount, { n: result.rows.length })} · ${fill(T.live.page, { page: result.page, total: result.total_pages })} · ${result.state === 'stale' ? T.live.stale : result.state === 'cached' ? `${T.live.cachedShort} ${ageLabel(result.cached_at)}` : ageLabel(result.cached_at)}` : lookup.loading ? T.live.searching : T.live.loading}
          </p>
        </div>
        <div className="live-panel__actions">
          {lookup.status?.admin && <GlassButton size="sm" material="tinted" className={SOFT} onClick={lookup.openAdmin}>{T.live.settings}</GlassButton>}
          <GlassButton size="sm" material="tinted" className={SOFT} icon={<RefreshIcon />} onClick={lookup.refresh} disabled={lookup.loading || lookup.refreshing}>
            {lookup.refreshing ? T.live.refreshing : T.live.refresh}
          </GlassButton>
        </div>
      </header>
      {stale && <p className="live-panel__notice live-panel__notice--warn"><AlertIcon className="size-4 shrink-0" />{T.live.staleExplanation}</p>}
      {message && <LiveStateMessage text={message} retry={lookup.refresh} />}
      {lookup.loading && !result && <LiveSkeleton />}
      {!lookup.loading && !message && result && result.rows.length === 0 && <LiveEmpty onRefresh={lookup.refresh} />}
      {result && result.rows.length > 0 && (
        <ol className="live-rows">
          {lookup.rows.map((row) => <LiveRowCard key={row.id} row={row} onOpen={() => lookup.openRow(row)} onOpenLocal={onOpenLocal} />)}
        </ol>
      )}
      {result && result.page < result.total_pages && (
        <footer className="live-panel__foot">
          <GlassButton size="md" material="tinted" className={SOFT} onClick={lookup.loadMore} disabled={lookup.loadingMore}>
            {lookup.loadingMore ? T.live.loadingMore : T.live.loadMore}
          </GlassButton>
        </footer>
      )}
    </section>
  )
}

function LiveSkeleton() {
  return <div className="live-skeleton" aria-label={T.live.searching}>{[0, 1, 2].map((n) => <div className="live-skeleton__row" key={n}><span /><span /><span /></div>)}</div>
}

function LiveStateMessage({ text, retry }: { text: string; retry: () => void }) {
  return <div className="live-state" role="status"><AlertIcon className="size-5 shrink-0" /><p>{text}</p><GlassButton size="sm" material="tinted" className={SOFT} onClick={retry}>{T.retry}</GlassButton></div>
}

function LiveEmpty({ onRefresh }: { onRefresh: () => void }) {
  return <div className="live-state live-state--empty" role="status"><CheckIcon className="size-5 shrink-0" /><div><p>{T.live.empty}</p><p>{T.live.emptyHint}</p></div><GlassButton size="sm" material="tinted" className={SOFT} onClick={onRefresh}>{T.live.editSearch}</GlassButton></div>
}

function LiveRowCard({ row, onOpen, onOpenLocal }: { row: LiveRow; onOpen: () => void; onOpenLocal?: (row: LiveRow) => void }) {
  return (
    <li className="live-row">
      <div className="live-row__main">
        <button type="button" className="live-row__title" onClick={onOpen}>{row.title}</button>
        <p className="live-row__authors">{row.authors.length ? row.authors.join(' · ') : T.unknownAuthor}</p>
        <p className="live-row__meta">
          {[row.year, row.publisher, row.language, row.extension, formatSize(row)].filter(Boolean).join(' · ')}
        </p>
        <div className="live-row__chips">
          <span className="live-chip live-chip--local">{localLabel(row)}</span>
          <span className="live-chip live-chip--source">{T.live.cachedShort.replace('CACHED', row.last_seen ? 'CACHED' : 'LIVE')}</span>
        </div>
      </div>
      <GlassButton size="sm" material="tinted" className={SOFT} icon={<ArrowRightIcon />} iconPosition="end" onClick={onOpen}>{T.live.details}</GlassButton>
    </li>
  )
}

function DetailDrawer({ lookup, onQueueStarted, onOpenLocal }: Props) {
  const row = lookup.selected!
  const closeButton = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    closeButton.current?.focus()
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') lookup.closeRow() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [lookup])

  const unavailable = statusMessage(lookup)
  const canFetch = lookup.status?.downloads_enabled === true && lookup.status.available === 'ready' && lookup.status.quota !== 'exhausted'
  const primaryLabel = row.local.state === 'verified' ? T.live.openLocal : T.live.getBook
  const primaryDisabled = row.local.state !== 'verified' && !canFetch
  const primaryAction = () => {
    if (row.local.state === 'verified') onOpenLocal?.(row)
    else lookup.askFetch(row)
  }
  const gateReason = row.local.state === 'verified' ? null : lookup.status?.downloads_enabled !== true ? T.live.downloadsOff : lookup.status?.available === 'signed_out' ? T.live.signedOutAction : lookup.status?.quota === 'exhausted' ? T.live.quotaOut : unavailable
  const isConfirming = lookup.confirming?.id === row.id
  return (
    <div className="live-drawer-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) lookup.closeRow() }}>
      <aside className="live-drawer" role="dialog" aria-modal="true" aria-labelledby="live-detail-title">
        <header className="live-drawer__head">
          <div><p className="live-drawer__eyebrow">{T.live.title}</p><h2 id="live-detail-title">{row.title}</h2></div>
          <button ref={closeButton} type="button" className="live-close" onClick={lookup.closeRow} aria-label={T.live.close}><CloseIcon /></button>
        </header>
        <p className="live-drawer__authors">{row.authors.length ? row.authors.join(' · ') : T.unknownAuthor}</p>
        <dl className="live-details">
          <Detail label={T.live.publisher} value={row.publisher} /><Detail label={T.live.year} value={row.year} /><Detail label={T.live.language} value={row.language} /><Detail label={T.live.format} value={row.extension} /><Detail label={T.live.size} value={formatSize(row)} /><Detail label={T.live.rating} value={row.rating == null ? null : String(row.rating)} /><Detail label={T.live.isbn} value={row.isbns.length ? row.isbns.join(', ') : null} />
        </dl>
        <p className="live-drawer__provenance"><GlobeIcon className="size-4 shrink-0" />{lookup.result?.state === 'stale' ? T.live.staleExplanation : T.live.provenance}</p>
        {lookup.detailUnavailable && <p className="live-drawer__note">{T.live.noDetail}</p>}
        {lookup.queued && <p className="live-drawer__success"><CheckIcon className="size-4" />{T.live.jobQueued}</p>}
        {lookup.queueError && <p className="live-drawer__error"><AlertIcon className="size-4" />{lookup.queueError.code === 'quota_exhausted' ? T.live.quotaOut : lookup.queueError.code === 'signed_out' ? T.live.signedOut : T.live.unavailable}</p>}
        {isConfirming ? <ConfirmFetch lookup={lookup} row={row} /> : (
          <div className="live-drawer__action">
            <GlassButton size="lg" material="tinted" className={row.local.state === 'verified' ? SOFT : INK} icon={row.local.state === 'verified' ? <CheckIcon /> : <DownloadIcon />} iconPosition="start" disabled={primaryDisabled || lookup.queueing} onClick={primaryAction}>{primaryLabel}</GlassButton>
            {gateReason && <p>{gateReason}</p>}
            {!gateReason && row.local.state !== 'verified' && lookup.status?.quota === 'unknown' && <p>{T.live.quotaUnknown}</p>}
          </div>
        )}
      </aside>
    </div>
  )
}

function Detail({ label, value }: { label: string; value: string | number | null | undefined }) {
  if (value == null || value === '') return null
  return <><dt>{label}</dt><dd>{value}</dd></>
}

function ConfirmFetch({ lookup, row }: { lookup: LiveLookup; row: LiveRow }) {
  return (
    <div className="live-confirm" role="alertdialog" aria-labelledby="live-confirm-title" aria-describedby="live-confirm-copy">
      <h3 id="live-confirm-title">{T.live.confirmTitle}</h3>
      <p id="live-confirm-copy">{fill(T.live.confirmBody, { title: row.title, format: row.extension || 'format unknown', size: formatSize(row) })}</p>
      <p>{T.live.quotaLine}</p>
      {lookup.status?.quota === 'unknown' && <p className="live-confirm__warn">{T.live.quotaUnknown}</p>}
      <div><GlassButton size="md" material="tinted" className={INK} onClick={() => void lookup.confirmFetch()} disabled={lookup.queueing}>{lookup.queueing ? T.queuing : T.live.confirm}</GlassButton><GlassButton size="md" material="tinted" className={SOFT} onClick={lookup.cancelFetch} disabled={lookup.queueing}>{T.live.cancel}</GlassButton></div>
    </div>
  )
}

function LiveAdminPanel({ lookup }: { lookup: LiveLookup }) {
  const admin = lookup.admin
  const set = (key: 'search_enabled' | 'downloads_enabled' | 'auto_fallback') => (checked: boolean) => void lookup.updateSettings({ [key]: checked })
  return (
    <section className="live-admin" aria-labelledby="live-admin-title">
      <header className="live-admin__head"><div><p className="live-drawer__eyebrow">{T.live.title}</p><h2 id="live-admin-title">{T.live.adminTitle}</h2></div><GlassButton size="sm" material="tinted" className={SOFT} onClick={lookup.closeAdmin}>{T.live.backToLibrary}</GlassButton></header>
      {lookup.adminError && <p className="live-state"><AlertIcon className="size-5" />{T.live.unavailable}</p>}
      {lookup.adminLoading && !admin && <p className="live-admin__loading">{T.live.loading}</p>}
      {admin && <>
        <div className="live-admin__flags">
          <Switch checked={admin.search_enabled} onChange={set('search_enabled')} label={T.live.searchEnabled} description={admin.search_enabled ? T.live.on : T.live.offLabel} color="#0a6cff" />
          <Switch checked={admin.downloads_enabled} onChange={set('downloads_enabled')} label={T.live.downloadsEnabled} description={admin.downloads_enabled ? T.live.on : T.live.offLabel} color="#0a6cff" disabled={!admin.search_enabled} />
          <Switch checked={admin.auto_fallback} onChange={set('auto_fallback')} label={T.live.autoFallback} description={admin.auto_fallback ? T.live.on : T.live.offLabel} color="#0a6cff" />
        </div>
        <div className="live-admin__grid">
          <AdminStat label={T.live.signedIn} value={admin.signed_in ? T.live.signedIn : T.live.notSignedIn} tone={admin.signed_in ? 'good' : 'warn'} />
          <AdminStat label={T.live.binary} value={admin.binary_found ? T.live.found : T.live.missing} />
          <AdminStat label={T.live.version} value={admin.version || '—'} />
          <AdminStat label={T.live.quota} value={admin.quota.known && admin.quota.remaining != null && admin.quota.limit != null ? fill(T.live.exactQuota, { remaining: admin.quota.remaining, limit: admin.quota.limit }) : T.live.unknownQuota} />
          <AdminStat label={T.live.cache} value={`${fill(T.live.books, { n: admin.cache.books })} · ${fill(T.live.queries, { n: admin.cache.queries })}`} />
        </div>
        {!admin.signed_in && <p className="live-admin__terminal"><InfoIcon className="size-4 shrink-0" />{T.live.terminalInstruction}</p>}
        <div className="live-admin__actions"><GlassButton size="md" material="tinted" className={SOFT} onClick={() => void lookup.checkAdmin()} disabled={lookup.adminLoading}>{lookup.adminLoading ? T.live.checking : T.live.checkNow}</GlassButton><GlassButton size="md" material="tinted" className="bg-[#fde7ea] text-[#8f1f30]" onClick={() => { if (window.confirm(T.live.clearCacheConfirm)) void lookup.clearCache() }} disabled={lookup.adminLoading}>{T.live.clearCache}</GlassButton></div>
        <div className="live-admin__events"><h3>{T.live.recentEvents}</h3>{admin.events.length ? admin.events.map((event, index) => <p key={`${event.at}-${index}`}><span>{event.at || '—'}</span><span>{event.operation || '—'}</span><span>{event.outcome || '—'}</span></p>) : <p>{T.live.noEvents}</p>}</div>
      </>}
    </section>
  )
}

function AdminStat({ label, value, tone }: { label: string; value: string; tone?: 'good' | 'warn' }) {
  return <div className="live-admin__stat"><dt>{label}</dt><dd data-tone={tone}>{value}</dd></div>
}

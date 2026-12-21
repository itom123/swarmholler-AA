/**
 * Box 02 · Downloads (brief B9, B9a–c). A plain panel: its glass is the controls in it.
 * Jobs come from the poll, at most 14, active before recent. Three show until "Show all".
 * The bar is a plain capsule (the kit has no progress glass) with the copy deck's states.
 */
import { forwardRef, useEffect, useRef, useState, type ReactElement } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { T, countdown, fill, formatEta, mb } from '@/library/copy'
import type { Job } from '@/library/types'
import { isActive } from '@/library/useLibrary'
import { AlertIcon, CheckIcon, DownloadIcon, InfoIcon, PcIcon, PhoneIcon, TrayIcon } from './icons'

const SHOWN = 3
export const SOFT = 'bg-black/[0.06] text-[#1d1d1f] dark:bg-white/10 dark:text-white'

type Props = {
  jobs: Job[]
  retention: number
  open: boolean
  onToggle: () => void
  /** Receives the ids of the finished jobs on screen; resolves once the service has answered. */
  onClearJobs: (ids: string[]) => Promise<void>
  /** Stops one queued or active transfer; absent when the service cannot cancel. */
  onCancelJob?: (id: string) => Promise<void>
  demo: boolean
  savedDemo: string | null
  onSaveDemo: (id: string) => void
}

const CLEAR = 'bg-[#fde7ea] text-[#8f1f30] ring-1 ring-inset ring-[#a43e32]/35 hover:bg-[#fbd5da] dark:bg-[#e84a5f]/20 dark:text-[#ffb3bf] dark:ring-[#ff8a9a]/45 dark:hover:bg-[#e84a5f]/30'

export const Downloads = forwardRef<HTMLElement, Props>(function Downloads({ jobs, retention, open, onToggle, onClearJobs, onCancelJob, demo, savedDemo, onSaveDemo }, ref) {
  const [clearing, setClearing] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const confirmRef = useRef<HTMLDivElement>(null)
  const active = jobs.filter(isActive).length
  const recent = jobs.length - active
  const shown = open ? jobs : jobs.slice(0, SHOWN)
  const hasAlternate = jobs.some((job) => job.mode === 'Alternate')
  const torrentActive = jobs.some((job) => job.mode === 'File' && isActive(job))
  const now = Date.now()

  /* Finished entries on screen, and how many ready files among them were never saved to a device. */
  const finished = jobs.filter((job) => !isActive(job))
  const unsaved = finished.filter((job) => job.status === 'ready' && (job.delivery_count ?? 0) === 0).length

  useEffect(() => {
    if (confirming) confirmRef.current?.focus()
  }, [confirming])

  const runClear = (ids: string[]) => {
    if (clearing) return
    setConfirming(false)
    setClearing(true)
    onClearJobs(ids).finally(() => setClearing(false))
  }

  const askClear = () => {
    if (clearing) return
    const ids = finished.map((job) => job.id)
    if (!ids.length) return
    // Removing a ready file that no device has saved yet deletes it from this PC: ask first.
    if (unsaved > 0) {
      setConfirming(true)
      return
    }
    runClear(ids)
  }

  return (
    <section ref={ref} id="lib-downloads" className="panel col" data-box="B9" aria-labelledby="lib-dl-title">
      <header className="panel__head">
        <h2 id="lib-dl-title" className="panel__title">
          <span className="idx">02</span>
          {T.downloads}
        </h2>
        {jobs.length > 0 && <span className={`badge ${active ? 'badge--live' : ''}`}>{active ? fill(T.badgeActive, { n: active }) : fill(T.badgeRecent, { n: recent })}</span>}
        {jobs.length > 0 && (
          <span className="ml-auto flex flex-wrap items-center justify-end gap-2">
            {recent > 0 && (
              <GlassButton size="sm" material="tinted" className={CLEAR} disabled={clearing} onClick={askClear}>
                {clearing ? T.clearing : active > 0 ? T.clearFinished : T.clearAll}
              </GlassButton>
            )}
            {jobs.length > SHOWN && (
              <GlassButton size="sm" material="tinted" className={SOFT} aria-expanded={open} aria-controls="lib-jobs" onClick={onToggle}>
                {open ? T.showFewer : fill(T.showAll, { n: jobs.length })}
              </GlassButton>
            )}
          </span>
        )}
      </header>

      {confirming && unsaved > 0 && finished.length > 0 && (
        <div
          ref={confirmRef}
          className="clear-confirm"
          data-box="B9f"
          role="alertdialog"
          aria-labelledby="lib-clear-confirm-title"
          aria-describedby="lib-clear-confirm-text"
          tabIndex={-1}
          onKeyDown={(e) => {
            if (e.key === 'Escape') {
              e.stopPropagation()
              setConfirming(false)
            }
          }}
        >
          <p id="lib-clear-confirm-title" className="clear-confirm__title">
            {T.clearConfirmTitle}
          </p>
          <p id="lib-clear-confirm-text" className="clear-confirm__text">
            {unsaved === 1 ? fill(T.clearConfirmTextOne, { n: finished.length }) : fill(T.clearConfirmText, { n: finished.length, u: unsaved })}
          </p>
          <div className="clear-confirm__acts">
            <GlassButton size="sm" material="tinted" className={CLEAR} disabled={clearing} onClick={() => runClear(finished.map((job) => job.id))}>
              {clearing ? T.clearing : T.clearConfirmYes}
            </GlassButton>
            <GlassButton size="sm" material="tinted" className={SOFT} disabled={clearing} onClick={() => setConfirming(false)}>
              {T.clearConfirmNo}
            </GlassButton>
          </div>
        </div>
      )}

      <div className="route">
        <span className="route__stop">
          <PcIcon className="size-4" />
          {T.stages[0]}
        </span>
        <span className="route__line" aria-hidden />
        <span className="route__stop">
          <PhoneIcon className="size-4" />
          {T.stages[1]}
        </span>
        <p className="route__text">{T.intro}</p>
      </div>

      {torrentActive && (
        <p className="keep keep--swarm" data-box="B9e" role="note">
          <InfoIcon className="size-4 shrink-0" />
          <span>{T.torrentNotice}</span>
        </p>
      )}

      {jobs.length === 0 ? (
        <div className="empty" data-box="B9a">
          <span className="empty__tile">
            <TrayIcon className="size-6" />
          </span>
          <p className="empty__title">{T.jobsEmptyTitle}</p>
          <p className="empty__text">{T.jobsEmptyText}</p>
          <p className="empty__tip" data-box="B6">
            {T.tip}
          </p>
        </div>
      ) : (
        <ol id="lib-jobs" className="jobs">
          {shown.map((job) => (
            <JobCard key={job.id} job={job} now={now} demo={demo} saved={savedDemo === job.id} onSaveDemo={onSaveDemo} onCancel={onCancelJob} />
          ))}
        </ol>
      )}

      <p className="keep" data-box="B9c">
        <InfoIcon className="size-4 shrink-0" />
        <span>{retention === 0 ? T.retentionOff : retention === 24 ? T.retention : fill(T.retentionHours, { h: retention })}</span>
      </p>
      {hasAlternate && (
        <p className="keep keep--alt" data-box="B9d">
          <InfoIcon className="size-4 shrink-0" />
          <span>{retention === 0 ? T.retentionAltOff : retention === 24 ? T.retentionAlt : fill(T.retentionAltHours, { h: retention })}</span>
        </p>
      )}
    </section>
  )
})

const INDETERMINATE = new Set(['preparing', 'verifying', 'converting'])

const ICON: Record<Job['status'], ReactElement> = {
  queued: <span className="mono">…</span>,
  preparing: <span className="spin" />,
  downloading: <DownloadIcon className="size-4" />,
  verifying: <span className="spin" />,
  converting: <span className="spin" />,
  ready: <CheckIcon className="size-4" />,
  failed: <AlertIcon className="size-4" />,
  expired: <span className="mono">○</span>,
}

/** B9b · one transfer. */
export function JobCard({
  job, now, demo, saved, onSaveDemo, onCancel,
}: { job: Job; now: number; demo: boolean; saved: boolean; onSaveDemo: (id: string) => void; onCancel?: (id: string) => Promise<void> }) {
  const [cancelling, setCancelling] = useState(false)
  const share = job.total ? Math.min(1, job.loaded / job.total) : 0
  const indeterminate = INDETERMINATE.has(job.status)
  const pct = indeterminate ? '…' : job.status === 'expired' ? T.removed : job.status === 'ready' ? '100%' : `${Math.floor(share * 100)}%`
  const bar = job.status === 'ready' ? 1 : job.status === 'expired' ? 0 : share
  const alternateStaging = job.mode === 'Alternate' && isActive(job)
  let detail = job.message ?? T.detail[job.status]
  if (job.status === 'downloading') {
    const eta = job.eta_s == null ? `ETA ${formatEta()}` : `ETA ${formatEta(job.eta_s)}`
    detail = alternateStaging
      ? fill(T.detail.alternateDownloading, { pct: `${Math.min(99, Math.floor(share * 100))}%` })
      : fill(T.detail.downloading, { done: mb(job.loaded), total: mb(job.total), speed: mb(job.speed), eta })
  }
  if (job.status === 'ready') {
    if (job.mode === 'Alternate') {
      detail = job.clears_at
        ? fill(T.detail.readyAlternate, { size: mb(job.total), left: countdown(job.clears_at - now) })
        : fill(T.detail.readyAlternateKeep, { size: mb(job.total) })
    } else {
      detail = job.clears_at ? fill(T.detail.ready, { left: countdown(job.clears_at - now) }) : T.detail.readyKeep
    }
  }
  if (job.status === 'failed') detail = job.mode === 'Z-Library live' && !job.error ? T.live.jobAmbiguous : job.error ?? T.detail.failed
  if (job.status === 'expired') detail = T.detail.expired
  const label = job.mode === 'Z-Library live' ? T.live.jobLabel : T.statusLabel[job.status]
  const cancel = () => {
    if (!onCancel || cancelling) return
    setCancelling(true)
    void onCancel(job.id)
      .catch(() => {})
      .finally(() => setCancelling(false))
  }
  return (
    <li className="job" data-status={job.status} data-box="B9b">
      <span className="job__icon" aria-hidden>
        {ICON[job.status]}
      </span>
      <div className="job__main">
        <p className="job__title">{job.title || T.untitled}</p>
        <p className="job__mode">
          {label === T.live.jobLabel ? label : `${job.mode} · ${label}`}
        </p>
      </div>
      <span className="job__pct">{pct}</span>
      <div
        className="meter"
        data-mode={indeterminate ? 'indeterminate' : 'determinate'}
        role="progressbar"
        aria-label={`${job.title || T.untitled}, ${label}`}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={indeterminate ? undefined : Math.round(bar * 100)}
        style={{ '--p': bar } as React.CSSProperties}
      >
        <span className="meter__fill" />
      </div>
      <p className="job__detail">{detail}</p>
      {(job.stage || saved || (job.mode === 'File' && job.status === 'downloading')) && (
        <p className="job__stage">{saved ? T.demoSave : job.stage || T.torrentStage}</p>
      )}
      {job.status === 'ready' && job.file_url && (
        <div className="job__save">
          <GlassButton asChild size="sm" material="tinted" className="bg-[#0a6cff] text-white" icon={<DownloadIcon />} iconPosition="start">
            <a
              href={job.file_url}
              download
              onClick={(e) => {
                if (!demo) return
                e.preventDefault()
                onSaveDemo(job.id)
              }}
            >
              {T.saveFile}
            </a>
          </GlassButton>
        </div>
      )}
      {isActive(job) && onCancel && (
        <div className="job__save">
          <GlassButton size="sm" material="tinted" className={SOFT} disabled={cancelling} onClick={cancel}>
            {cancelling ? T.cancelling : T.cancel}
          </GlassButton>
        </div>
      )}
    </li>
  )
}

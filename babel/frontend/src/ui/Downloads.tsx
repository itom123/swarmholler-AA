/**
 * Box 02 · Downloads (brief B9, B9a–c). A plain panel: its glass is the controls in it.
 * Jobs come from the poll, at most 14, active before recent. Three show until "Show all".
 * The bar is a plain capsule (the kit has no progress glass) with the copy deck's states.
 */
import { forwardRef, type ReactElement } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { T, countdown, fill, mb } from '@/library/copy'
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
  demo: boolean
  savedDemo: string | null
  onSaveDemo: (id: string) => void
}

export const Downloads = forwardRef<HTMLElement, Props>(function Downloads({ jobs, retention, open, onToggle, demo, savedDemo, onSaveDemo }, ref) {
  const active = jobs.filter(isActive).length
  const recent = jobs.length - active
  const shown = open ? jobs : jobs.slice(0, SHOWN)
  const now = Date.now()
  return (
    <section ref={ref} id="lib-downloads" className="panel col" data-box="B9" aria-labelledby="lib-dl-title">
      <header className="panel__head">
        <h2 id="lib-dl-title" className="panel__title">
          <span className="idx">02</span>
          {T.downloads}
        </h2>
        {jobs.length > 0 && <span className={`badge ${active ? 'badge--live' : ''}`}>{active ? fill(T.badgeActive, { n: active }) : fill(T.badgeRecent, { n: recent })}</span>}
        {jobs.length > SHOWN && (
          <span className="ml-auto">
            <GlassButton size="sm" material="tinted" className={SOFT} aria-expanded={open} aria-controls="lib-jobs" onClick={onToggle}>
              {open ? T.showFewer : fill(T.showAll, { n: jobs.length })}
            </GlassButton>
          </span>
        )}
      </header>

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
        <ol id="lib-jobs" className="jobs" aria-live="polite">
          {shown.map((job) => (
            <JobCard key={job.id} job={job} now={now} demo={demo} saved={savedDemo === job.id} onSaveDemo={onSaveDemo} />
          ))}
        </ol>
      )}

      <p className="keep" data-box="B9c">
        <InfoIcon className="size-4 shrink-0" />
        <span>{retention === 0 ? T.retentionOff : retention === 24 ? T.retention : fill(T.retentionHours, { h: retention })}</span>
      </p>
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
export function JobCard({ job, now, demo, saved, onSaveDemo }: { job: Job; now: number; demo: boolean; saved: boolean; onSaveDemo: (id: string) => void }) {
  const share = job.total ? Math.min(1, job.loaded / job.total) : 0
  const indeterminate = INDETERMINATE.has(job.status)
  const pct = indeterminate ? '…' : job.status === 'expired' ? T.removed : job.status === 'ready' ? '100%' : `${Math.floor(share * 100)}%`
  const bar = job.status === 'ready' ? 1 : job.status === 'expired' ? 0 : share
  let detail = job.message ?? T.detail[job.status]
  if (job.status === 'downloading') detail = fill(T.detail.downloading, { done: mb(job.loaded), total: mb(job.total), speed: mb(job.speed), eta: job.eta_s ?? 1 })
  if (job.status === 'ready') detail = job.clears_at ? fill(T.detail.ready, { left: countdown(job.clears_at - now) }) : T.detail.readyKeep
  if (job.status === 'failed') detail = job.error ?? T.detail.failed
  if (job.status === 'expired') detail = T.detail.expired
  const label = T.statusLabel[job.status]
  return (
    <li className="job" data-status={job.status} data-box="B9b">
      <span className="job__icon" aria-hidden>
        {ICON[job.status]}
      </span>
      <div className="job__main">
        <p className="job__title">{job.title || T.untitled}</p>
        <p className="job__mode">
          {job.mode} · {label}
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
      {(job.stage || saved) && <p className="job__stage">{saved ? T.demoSave : job.stage}</p>}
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
    </li>
  )
}

import { forwardRef, useId, useState, type ReactElement } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { T, countdown, fill, formatEta, mb } from '@/library/copy'
import { offersVault, type Place, type Vault } from '@/library/found'
import type { Job } from '@/library/types'
import { isActive } from '@/library/jobs'
import { ConfirmDialog } from './ConfirmDialog'
import { AlertIcon, BookIcon, CheckIcon, DownloadIcon, PlusIcon } from './icons'
import { useKeptFocus } from './FoundActions'
import { Meter } from './parts'
import { BLUE, SOFT } from './tones'

const SHOWN = 3

type Props = {
  jobs: Job[]
  vault?: Vault
  open: boolean
  onToggle: () => void
  onClearJobs: (ids: string[]) => Promise<void>
  onCancelJob: (id: string) => Promise<void>
}

export const Downloads = forwardRef<HTMLElement, Props>(function Downloads({ jobs, vault, open, onToggle, onClearJobs, onCancelJob }, ref) {
  const [clearing, setClearing] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const shown = open ? jobs : jobs.slice(0, SHOWN)
  const now = Date.now()
  const finished = jobs.filter((job) => !isActive(job))
  const unsaved = finished.filter((job) => job.status === 'ready' && (job.delivery_count ?? 0) === 0).length

  const clear = () => {
    if (clearing) return Promise.resolve()
    setClearing(true)
    return onClearJobs(finished.map((job) => job.id)).finally(() => setClearing(false))
  }

  return (
    <section ref={ref} id="lib-downloads" className="panel col" aria-labelledby="lib-dl-title">
      <header className="panel__head">
        <h2 id="lib-dl-title" className="panel__title">{T.downloads}</h2>
        <div className="panel__actions">
          {jobs.length > SHOWN && (
            <GlassButton size="md" material="tinted" className={SOFT} aria-expanded={open} aria-controls="lib-jobs" onClick={onToggle}>
              {open ? T.showFewer : fill(T.showAll, { n: jobs.length })}
            </GlassButton>
          )}
          {finished.length > 0 && (
            <GlassButton size="md" material="tinted" className={SOFT} disabled={clearing} onClick={() => (unsaved > 0 ? setConfirming(true) : void clear())}>
              {T.clear}
            </GlassButton>
          )}
        </div>
      </header>
      <ol id="lib-jobs" className="jobs">
        {shown.map((job) => (
          <JobCard key={job.id} job={job} vault={vault} now={now} onCancel={onCancelJob} />
        ))}
      </ol>
      {confirming && (
        <ConfirmDialog
          title={T.clearConfirmTitle}
          text={unsaved === 1 ? T.clearConfirmTextOne : fill(T.clearConfirmText, { u: unsaved })}
          confirm={T.clear}
          onConfirm={clear}
          onClose={() => setConfirming(false)}
        />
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

function detailOf(job: Job, now: number): string {
  if (job.status === 'downloading') return fill(T.detail.downloading, { done: mb(job.loaded), total: mb(job.total), speed: mb(job.speed), eta: formatEta(job.eta_s) })
  if (job.status === 'ready') return job.clears_at ? fill(T.detail.ready, { left: countdown(job.clears_at - now) }) : T.statusLabel.ready
  if (job.status === 'failed') return job.error ?? T.statusLabel.failed
  return job.message ?? T.statusLabel[job.status]
}

function VaultButton({ place, reason, onAdd }: { place: Place; reason: string; onAdd: () => Promise<unknown> }) {
  if (place.at === 'here') return place.link && <GlassButton asChild size="md" material="tinted" className={SOFT} icon={<BookIcon />} iconPosition="start" data-main="">{place.link}</GlassButton>
  if (place.at === 'failed') return <GlassButton size="md" material="tinted" className={SOFT} aria-describedby={reason} onClick={onAdd} data-main="">{T.vault.again}</GlassButton>
  const coming = place.at === 'coming'
  return (
    <GlassButton size="md" material="tinted" className={SOFT} icon={coming ? <span className="spin" /> : <PlusIcon />} iconPosition="start" disabled={coming} focusableWhenDisabled aria-busy={coming || undefined} onClick={onAdd} data-main="">
      {T.vault.add}
    </GlassButton>
  )
}

function JobCard({ job, vault, now, onCancel }: { job: Job; vault?: Vault; now: number; onCancel: (id: string) => Promise<void> }) {
  const [cancelling, setCancelling] = useState(false)
  const share = job.total ? Math.min(1, job.loaded / job.total) : 0
  const place = vault?.placeOfJob(job.id)
  const offer = vault && place && offersVault(job, place, vault) ? place : null
  const why = offer?.at === 'failed' ? offer.why : null
  const box = useKeptFocus(offer?.at ?? '')
  const reason = useId()
  const cancel = () => {
    setCancelling(true)
    void onCancel(job.id).finally(() => setCancelling(false))
  }
  return (
    <li className="job" data-status={job.status}>
      <span className="job__icon" aria-hidden>{ICON[job.status]}</span>
      <div className="job__main">
        <p className="job__title">{job.title || T.untitled}</p>
        <p id={reason} className="job__detail" data-tone={why ? 'crit' : undefined}>{why ?? detailOf(job, now)}</p>
      </div>
      {isActive(job) && <Meter label={`${job.title || T.untitled}, ${T.statusLabel[job.status]}`} share={INDETERMINATE.has(job.status) ? null : share} />}
      <div className="job__acts" {...box}>
        {offer && vault && <VaultButton place={offer} reason={reason} onAdd={() => vault.addJob(job.id)} />}
        {job.status === 'ready' && job.file_url && (
          <GlassButton asChild size="md" material="tinted" className={BLUE} icon={<DownloadIcon />} iconPosition="start">
            <a href={job.file_url} download>{T.saveFile}</a>
          </GlassButton>
        )}
        {isActive(job) && <GlassButton size="md" material="tinted" className={SOFT} disabled={cancelling} onClick={cancel}>{T.cancel}</GlassButton>}
      </div>
    </li>
  )
}

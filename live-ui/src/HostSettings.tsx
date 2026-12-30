import { useEffect, useState, type ReactNode } from 'react'
import { GlassDialog, GlassDialogClose, GlassDialogContent, GlassDialogFooter, GlassDialogTitle } from '@/components/liquid-glass/glass-dialog'
import { toast } from '@/app/toast'
import { LZ, MC } from '@/library/live-copy'
import type { CopiesFlags, CopiesHost, LiveFlags, LiveHost } from '@/library/live-types'
import { copiesFacts, CopiesSwitches, hostFacts, LiveSwitches, SourceChip } from '@/ui/LiveControls'
import { MoreMenu } from '@/ui/MoreMenu'
import { Empty, Facts } from '@/ui/parts'

const H = LZ.host
const PATH = '/api/admin/live'
const COPIES_PATH = '/api/admin/manycopies'

async function ask<T>(path: string, body?: unknown): Promise<T> {
  const response = await fetch(path, {
    method: body === undefined ? 'GET' : 'POST',
    cache: 'no-store',
    credentials: 'same-origin',
    headers: { Accept: 'application/json', 'X-Swarmholler-Admin': '1', ...(body !== undefined && { 'Content-Type': 'application/json' }) },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const answer = await response.json().catch(() => null)
  if (!response.ok) throw new Error(typeof answer?.error === 'string' ? answer.error : H.unavailable)
  return answer
}

export function HostSettings({ onClose }: { onClose: () => void }) {
  const [host, setHost] = useState<LiveHost | null>(null)
  const [copies, setCopies] = useState<CopiesHost | null>(null)
  const [failed, setFailed] = useState(false)
  const [busy, setBusy] = useState(false)

  useEffect(() => { void ask<LiveHost>(PATH).then(setHost, () => setFailed(true)) }, [])
  useEffect(() => { void ask<CopiesHost>(COPIES_PATH).then(setCopies, () => {}) }, [])

  const run = async <T,>(work: Promise<T>, done: string, show: (answer: T) => void) => {
    setBusy(true)
    try {
      const answer = await work
      show(answer)
      toast.success(done)
    } catch (failure) { toast.error((failure as Error).message) } finally { setBusy(false) }
  }
  const save = (patch: Partial<LiveFlags>) => run(ask<LiveFlags>(PATH, patch), H.saved, (flags) => setHost((current) => current && { ...current, flags }))
  const saveCopies = (patch: Partial<CopiesFlags>) => run(ask<CopiesFlags>(COPIES_PATH, patch), H.saved, (flags) => setCopies((current) => current && { ...current, flags }))

  return (
    <GlassDialog open onOpenChange={(open: boolean) => !open && onClose()}>
      <GlassDialogContent>
        <GlassDialogTitle>{H.sources}</GlassDialogTitle>
        <div className="host-sources">
          {host && (
            <Source id="host-live" title={H.title} chip={<SourceChip flags={host.flags} isPaused={host.circuit?.state === 'open'} />} busy={busy} onCheck={() => void run(ask<LiveHost>(`${PATH}/check`, {}), H.checked, setHost)} onClear={() => void run(ask(`${PATH}/clear-cache`, {}).then(() => ask<LiveHost>(PATH)), H.cleared, setHost)}>
              <LiveSwitches flags={host.flags} busy={busy} onSave={save} />
              <Facts rows={hostFacts(host)} />
            </Source>
          )}
          {copies && (
            <Source id="host-copies" title={MC.title} chip={<SourceChip flags={copies.flags} isPaused={copies.circuit?.state === 'open'} />} busy={busy} onCheck={() => void run(ask<CopiesHost>(`${COPIES_PATH}/check`, {}), H.checked, setCopies)} onClear={() => void run(ask(`${COPIES_PATH}/clear-cache`, {}).then(() => ask<CopiesHost>(COPIES_PATH)), H.cleared, setCopies)}>
              <CopiesSwitches flags={copies.flags} busy={busy} onSave={saveCopies} />
              <Facts rows={copiesFacts(copies)} />
            </Source>
          )}
          {!host && !copies && <Empty title={failed ? H.unavailable : H.loading} />}
        </div>
        <GlassDialogFooter><GlassDialogClose>{LZ.close}</GlassDialogClose></GlassDialogFooter>
      </GlassDialogContent>
    </GlassDialog>
  )
}

function Source({ id, title, chip, busy, onCheck, onClear, children }: { id: string; title: string; chip: ReactNode; busy: boolean; onCheck: () => void; onClear: () => void; children: ReactNode }) {
  return (
    <section className="host-source" aria-labelledby={id}>
      <div className="host-source__head">
        <h3 id={id} className="lane-head__title">{title}</h3>
        {chip}
        <MoreMenu label={title} disabled={busy} entries={[{ label: H.check, onSelect: onCheck }, '-', { label: H.clearCache, onSelect: onClear, destructive: true }]} />
      </div>
      {children}
    </section>
  )
}

import { useState, type ReactNode } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { LZ, MC } from '@/library/live-copy'
import type { CopiesFlags, LiveFlags, LiveHost } from '@/library/live-types'
import { ageStamp } from '@/library/time'
import { NumberRow, Rows, Stamp, SwitchRow } from './parts'

const H = LZ.host
const size = (bytes = 0) => (bytes >= 1048576 ? `${(bytes / 1048576).toFixed(1)}\u00a0MB` : `${Math.round(bytes / 1024)}\u00a0KB`)

export function LiveSwitches({ flags, busy, onSave }: { flags: LiveFlags; busy: boolean; onSave: (patch: Partial<LiveFlags>) => void }) {
  const saved = flags.per_client_daily_downloads
  const [typed, setTyped] = useState<string | null>(null)
  const limit = typed ?? String(saved)
  const wrong = limit === '' || Number(limit) > 1000
  return (
    <>
      <Rows>
        <SwitchRow label={H.search} checked={flags.search_enabled} disabled={busy} onChange={(on) => onSave(on ? { search_enabled: true } : { search_enabled: false, downloads_enabled: false })} />
        <SwitchRow label={H.downloads} checked={flags.downloads_enabled} disabled={busy || !flags.search_enabled} onChange={(on) => onSave({ downloads_enabled: on })} />
        <SwitchRow label={H.fallback} checked={flags.auto_fallback} disabled={busy} onChange={(on) => onSave({ auto_fallback: on })} />
        <NumberRow label={H.perMember} name="live-default-limit" unit={H.perDay} value={limit} onChange={setTyped} error={wrong ? H.limitError : null} />
      </Rows>
      {!wrong && Number(limit) !== saved && (
        <div className="row-save"><GlassButton size="md" disabled={busy} onClick={() => onSave({ per_client_daily_downloads: Number(limit) })}>{H.save}</GlassButton></div>
      )}
    </>
  )
}

export function CopiesSwitches({ flags, busy, onSave }: { flags: CopiesFlags; busy: boolean; onSave: (patch: Partial<CopiesFlags>) => void }) {
  return (
    <Rows>
      <SwitchRow label={MC.search} checked={flags.search_enabled} disabled={busy} onChange={(on) => onSave(on ? { search_enabled: true } : { search_enabled: false, downloads_enabled: false })} />
      <SwitchRow label={MC.downloads} checked={flags.downloads_enabled} disabled={busy || !flags.search_enabled} onChange={(on) => onSave({ downloads_enabled: on })} />
    </Rows>
  )
}

export function hostFacts({ binary_found: found, version, last_doctor: doctor, cache, circuit }: LiveHost): (readonly [string, ReactNode])[] {
  return [
    [H.cli, found ? version || H.installed : H.missing],
    [H.health, doctor?.checked_at ? `${doctor.error ? H.unreachable : H.reachable} · ${ageStamp(Date.now() - doctor.checked_at * 1000)}` : H.notChecked],
    [H.cache, H.cacheSize(cache?.queries ?? 0, cache?.books ?? 0, size(cache?.size_bytes))],
    ...(circuit?.state === 'open' ? [[H.paused, <Stamp key="paused" at={(circuit.open_until ?? 0) * 1000} />] as const] : []),
  ]
}

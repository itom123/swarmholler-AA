import type { ReactNode } from 'react'
import { LZ } from '@/library/live-copy'
import type { CopiesFlags, CopiesHost, LiveFlags, LiveHost } from '@/library/live-types'
import { ageStamp } from '@/library/time'
import { Chip, NumberSetting, Rows, Stamp, SwitchRow } from './parts'

const H = LZ.host
const size = (bytes = 0) => (bytes >= 1048576 ? `${(bytes / 1048576).toFixed(1)}\u00a0MB` : `${Math.round(bytes / 1024)}\u00a0KB`)

type Two = { search_enabled: boolean; downloads_enabled: boolean }

function SourceSwitches({ flags, busy, onSave, children }: { flags: Two; busy: boolean; onSave: (patch: Partial<Two>) => Promise<unknown>; children?: ReactNode }) {
  return (
    <Rows>
      <SwitchRow label={H.search} checked={flags.search_enabled} disabled={busy} onChange={(on) => void onSave(on ? { search_enabled: true } : { search_enabled: false, downloads_enabled: false })} />
      <SwitchRow label={H.downloads} checked={flags.downloads_enabled} disabled={busy || !flags.search_enabled} onChange={(on) => void onSave({ downloads_enabled: on })} />
      {children}
    </Rows>
  )
}

export function LiveSwitches({ flags, busy, onSave }: { flags: LiveFlags; busy: boolean; onSave: (patch: Partial<LiveFlags>) => Promise<unknown> }) {
  return (
    <SourceSwitches flags={flags} busy={busy} onSave={onSave}>
      <NumberSetting label={H.perMember} name="live-default-limit" unit={H.perDay} saved={flags.per_client_daily_downloads} most={1000} disabled={!flags.downloads_enabled} onSave={(per_client_daily_downloads) => onSave({ per_client_daily_downloads })} />
    </SourceSwitches>
  )
}

export function CopiesSwitches({ flags, busy, onSave }: { flags: CopiesFlags; busy: boolean; onSave: (patch: Partial<CopiesFlags>) => Promise<unknown> }) {
  return <SourceSwitches flags={flags} busy={busy} onSave={onSave} />
}

export function SourceChip({ flags, isPaused }: { flags: Two; isPaused: boolean }) {
  if (!flags.search_enabled) return <Chip dot>{H.off}</Chip>
  if (isPaused) return <Chip tone="warn" dot>{H.pausedChip}</Chip>
  return <Chip tone="good" dot>{flags.downloads_enabled ? H.on : H.searchOnly}</Chip>
}

const answered = (last: LiveHost['last_doctor']) => [H.health, last?.checked_at ? `${last.error ? H.unreachable : H.reachable} · ${ageStamp(Date.now() - last.checked_at * 1000)}` : H.notChecked] as const
const saved = (cache: LiveHost['cache']) => [H.cache, H.cacheSize(cache?.queries ?? 0, cache?.books ?? 0, size(cache?.size_bytes))] as const

export function hostFacts({ binary_found: found, version, last_doctor: doctor, cache, circuit }: LiveHost): (readonly [string, ReactNode])[] {
  return [
    answered(doctor),
    [H.cli, found ? version || H.installed : H.missing],
    saved(cache),
    ...(circuit?.state === 'open' ? [[H.paused, <Stamp key="paused" at={(circuit.open_until ?? 0) * 1000} />] as const] : []),
  ]
}

export function copiesFacts({ cache, health }: CopiesHost): (readonly [string, ReactNode])[] {
  return [answered(health), saved(cache)]
}

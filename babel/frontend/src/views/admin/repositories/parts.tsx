import type { ReactNode } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { Switch } from '@/components/liquid-glass/controls/Switch'
import { toast } from '@/app/toast'
import { copyWithToast } from '@/library/clipboard'
import { API, conditionOf, type ReleaseRule, type Repository } from '@/library/repositories'
import { CONDITION, RELEASE_RULES, RP } from '@/copy/repositories'
import { send } from '@/proto/store'
import { ConfirmDialog } from '@/ui/ConfirmDialog'
import type { MenuEntry } from '@/ui/MoreMenu'
import { Chip, Empty, Panel } from '@/ui/parts'
import { GlassStrip } from '@/ui/GlassStrip'

export function openOutside(address: string) {
  window.open(address, '_blank', 'noopener,noreferrer')
}

export function save(address: string) {
  const link = document.createElement('a')
  link.href = address
  link.download = ''
  document.body.append(link)
  link.click()
  link.remove()
}

export function RepositoryChips({ repository }: { repository: Repository }) {
  const condition = conditionOf(repository)
  const look = condition === 'ready' || condition === 'off' || condition === 'copying' ? null : CONDITION[condition]
  return (
    <>
      {look && <Chip tone={look.tone}>{condition === 'late' && repository.copiedAt === null ? RP.missing : look.label}</Chip>}
      {repository.private && <Chip>{RP.private}</Chip>}
      {repository.fork && <Chip>{RP.fork}</Chip>}
      {repository.archived && <Chip>{RP.archived}</Chip>}
    </>
  )
}

export function BareSwitch({ label, checked, onChange, disabled }: { label: string; checked: boolean; onChange: (checked: boolean) => void; disabled?: boolean }) {
  return <span className="bare-switch"><Switch label={label} checked={checked} onChange={onChange} disabled={disabled} color="#0a6cff" /></span>
}

export const RELEASE_CHOICES = Object.entries(RELEASE_RULES) as [ReleaseRule, string][]

export function ChoiceRow<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: readonly (readonly [T, string])[]; onChange: (value: T) => void }) {
  return (
    <div className="row row--choice">
      <span className="row__label">{label}</span>
      <GlassStrip aria-label={label} value={value} onValueChange={(next: T) => { if (next !== value) onChange(next) }} options={options.map(([key, name]) => ({ value: key, label: name }))} size="md" />
    </div>
  )
}

export function repositoryEntries(repository: Repository, onRemove: () => void, more: readonly (MenuEntry | false)[] = []): (MenuEntry | false)[] {
  const here = repository.onGithub === 'yes'
  const sync = () => void send(`${API}/${repository.id}/sync`, 'POST', {}).then(() => toast(RP.syncing), (problem: Error) => toast.error(problem.message))
  return [
    ...more,
    here && repository.wanted && { label: RP.sync, onSelect: sync },
    here && { label: RP.openGithub, onSelect: () => openOutside(repository.github) },
    repository.copiedAt !== null && { label: RP.copyFolder, onSelect: () => void copyWithToast(repository.folder, RP.folderCopied) },
    '-',
    repository.copiedAt !== null && !repository.removing && { label: RP.remove, onSelect: onRemove, destructive: true },
  ]
}

export function Dim({ on, children }: { on: boolean; children: ReactNode }) {
  return <div className="repo-dim" data-stale={on || undefined} aria-busy={on}>{children}</div>
}

export function RemoveDialog({ repository, onConfirm, onClose }: { repository: Repository; onConfirm: () => unknown; onClose: () => void }) {
  return <ConfirmDialog title={RP.removeTitle(repository.name)} text={repository.onGithub === 'gone' ? RP.removeLast : RP.removeText} confirm={RP.remove} onConfirm={onConfirm} onClose={onClose} />
}

export function Loading({ failure, onRetry }: { failure: string | null; onRetry: () => void }) {
  return <Panel>{failure ? <Failed text={failure} onRetry={onRetry} /> : <div className="repo-wait" aria-busy />}</Panel>
}

export function Failed({ text, onRetry }: { text: string; onRetry: () => void }) {
  return <Empty title={text} action={<GlassButton size="md" onClick={onRetry}>{RP.tryAgain}</GlassButton>} />
}

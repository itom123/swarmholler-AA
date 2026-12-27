import { GlassButton } from '@/components/liquid-glass'
import { GlassSelect } from '@/components/liquid-glass/glass-select'
import { RP } from '@/copy/repositories'
import type { Branch, Spot } from '@/library/repositories'
import { RepositoryIcon } from '@/ui/icons'
import { Chip } from '@/ui/kit'

const MANY = 8

export type Place = { branch: Branch | null; commit: string | null; isLatest: boolean }

export function placeOf(branches: readonly Branch[], main: string, spot: Spot): Place {
  const here = branches.filter((branch) => branch.tip)
  const branch = here.find(({ name }) => name === spot.branch) ?? here.find(({ name }) => name === main) ?? here[0] ?? null
  return spot.at ? { branch: null, commit: spot.at, isLatest: false } : { branch, commit: branch?.tip ?? null, isLatest: true }
}

type Props = { place: Place; branches: Branch[]; onPick: (branch: string) => void; onLatest: () => void; onBranches: () => void }

export function VersionPicker({ place, branches, onPick, onLatest, onBranches }: Props) {
  if (!place.isLatest) {
    return (
      <div className="repo-pick">
        <GlassButton size="md" onClick={onLatest}>{RP.latest}</GlassButton>
        <Chip tone="accent"><span className="mono">{place.commit!.slice(0, 7)}</span></Chip>
      </div>
    )
  }
  const here = branches.filter((branch) => branch.tip)
  if (here.length < 2) return <GlassButton size="md" icon={<RepositoryIcon />} iconPosition="start" title={RP.branches} onClick={onBranches}>{place.branch!.name}</GlassButton>
  return (
    <GlassSelect
      className="repo-select"
      label={RP.branches}
      value={place.branch!.name}
      onValueChange={(name) => { if (name && name !== place.branch!.name) onPick(name) }}
      search={here.length > MANY ? RP.findBranch : undefined}
      empty={RP.noMatch}
      options={here.map(({ name }) => ({ value: name, label: name }))}
    />
  )
}

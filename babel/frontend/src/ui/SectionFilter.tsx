import { GlassButtonGroup, GlassButtonGroupItem } from '@/components/liquid-glass'
import { T } from '@/library/copy'
import type { SectionId } from '@/library/section-spy'
import { PlusIcon } from './icons'
import { SECTION_LOOK } from './section-look'
import { SourceOrb } from './SourceOrb'

type Props = { present: readonly SectionId[]; on: ReadonlySet<SectionId>; busy: ReadonlySet<SectionId>; onToggle: (id: SectionId) => void }

export function SectionFilter({ present, on, busy, onToggle }: Props) {
  return (
    <div className="section-filter">
      <GlassButtonGroup aria-label={T.filterSections} size="lg">
        {present.map((id) => {
          const look = SECTION_LOOK[id]
          const shown = on.has(id)
          return (
            <GlassButtonGroupItem key={id} aria-pressed={shown} aria-busy={busy.has(id) || undefined} disabled={shown && on.size === 1} aria-label={look.name} title={look.name} data-tone={look.tone} className="section-chip" onClick={() => onToggle(id)}>
              <span className="section-chip__orb" aria-hidden>
                <span className="section-chip__on"><SourceOrb tone={look.tone} icon={look.icon} /></span>
                <span className="section-chip__off"><PlusIcon className="section-chip__plus" /></span>
              </span>
              <span className="section-chip__word">{look.label}</span>
            </GlassButtonGroupItem>
          )
        })}
      </GlassButtonGroup>
    </div>
  )
}

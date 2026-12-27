import { GlassButtonGroup, GlassButtonGroupItem } from '@/components/liquid-glass'
import { T } from '@/library/copy'
import type { SectionId } from '@/library/section-spy'
import { PlusIcon } from './icons'
import { SECTION_LOOK } from './section-look'

type Props = { present: readonly SectionId[]; on: ReadonlySet<SectionId>; onToggle: (id: SectionId) => void; open: boolean }

export function SectionFilter({ present, on, onToggle, open }: Props) {
  return (
    <div className="section-filter" data-open={open}>
      <GlassButtonGroup aria-label={T.filterSections} size="md">
        {present.map((id) => {
          const look = SECTION_LOOK[id]
          const shown = on.has(id)
          return (
            <GlassButtonGroupItem key={id} aria-pressed={shown} disabled={shown && on.size === 1} aria-label={look.name} title={look.name} data-tone={look.tone} className="section-chip" onClick={() => onToggle(id)}>
              <span className="section-chip__orb" aria-hidden>{shown ? look.icon : <PlusIcon />}</span>
              {look.label}
            </GlassButtonGroupItem>
          )
        })}
      </GlassButtonGroup>
    </div>
  )
}

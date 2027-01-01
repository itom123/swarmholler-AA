import { GlassButtonGroup, GlassButtonGroupItem } from '@/components/liquid-glass'
import { T } from '@/library/copy'
import type { SectionId } from '@/library/section-spy'
import { PlusIcon } from './icons'
import { SECTION_LOOK } from './section-look'
import { SourceOrb } from './SourceOrb'

type Props = { present: readonly SectionId[]; on: ReadonlySet<SectionId>; busy: ReadonlySet<SectionId>; deepens: boolean; isDeep: boolean; isCopiesDeep?: boolean; onToggle: (id: SectionId) => void }

export function SectionFilter({ present, on, busy, deepens, isDeep, isCopiesDeep, onToggle }: Props) {
  return (
    <div className="section-filter">
      <GlassButtonGroup aria-label={T.filterSections} size="lg">
        {present.map((id) => {
          const look = SECTION_LOOK[id]
          const shown = on.has(id)
          const glows = isDeep && id === 'sec-index'
          const name = glows ? T.deepIndex : look.name
          const isHeld = shown && on.size === 1 && !(deepens && id === 'sec-index')
          return (
            <GlassButtonGroupItem key={id} aria-pressed={shown} aria-busy={busy.has(id) || undefined} disabled={isHeld} aria-label={name} title={name} data-tone={look.tone} data-deep={glows || undefined} data-copies-deep={isCopiesDeep && id === 'sec-copies' ? true : undefined} className="section-chip" onClick={() => onToggle(id)}>
              <span className="section-chip__orb" aria-hidden>
                <span className="section-chip__on"><SourceOrb tone={glows ? 'deep' : look.tone} icon={look.icon} /></span>
                <span className="section-chip__off"><PlusIcon className="section-chip__plus" /></span>
              </span>
              <span className="section-chip__word">{look.label}</span>
            </GlassButtonGroupItem>
          )
        })}
        {isDeep && <span className="section-filter__rim" aria-hidden />}
      </GlassButtonGroup>
    </div>
  )
}

import { useState } from 'react'
import { GlassButtonGroup, GlassButtonGroupItem } from '@/components/liquid-glass'
import { T } from '@/library/copy'
import type { SectionId } from '@/library/section-spy'
import { PlusIcon } from './icons'
import { orbOf, SECTION_LOOK } from './section-look'
import { SourceOrb } from './SourceOrb'

type Props = { present: readonly SectionId[]; on: ReadonlySet<SectionId>; busy: ReadonlySet<SectionId>; deepens: boolean; isDeep: boolean; copiesDeepen: boolean; isCopiesDeep: boolean; onToggle: (id: SectionId) => void }

export function SectionFilter({ present, on, busy, deepens, isDeep, copiesDeepen, isCopiesDeep, onToggle }: Props) {
  const [isCopiesPressed, setCopiesPressed] = useState(false)
  const copiesStage = !on.has('sec-copies') ? 'off' : isCopiesDeep ? 'deep' : 'on'
  const press = (id: SectionId) => {
    if (id === 'sec-copies') setCopiesPressed(true)
    onToggle(id)
  }
  return (
    <>
      <div className="section-filter">
        <GlassButtonGroup aria-label={T.filterSections} size="lg">
          {present.map((id) => {
            const look = SECTION_LOOK[id]
            const shown = on.has(id)
            const glows = isDeep && id === 'sec-index'
            const gleams = isCopiesDeep && id === 'sec-copies'
            const orb = orbOf(id, glows || gleams)
            const name = glows ? T.deepIndex : gleams ? T.copiesStage.deep : look.name
            const canDeepen = (deepens && id === 'sec-index') || (copiesDeepen && id === 'sec-copies')
            const isHeld = shown && on.size === 1 && !canDeepen
            return (
              <GlassButtonGroupItem key={id} aria-pressed={shown} aria-busy={busy.has(id) || undefined} disabled={isHeld} aria-label={name} title={name} data-tone={look.tone} data-deep={glows || undefined} data-copies-deep={gleams || undefined} className="section-chip" onClick={() => press(id)}>
                <span className="section-chip__orb" aria-hidden>
                  <span className="section-chip__on"><SourceOrb tone={orb.tone} icon={orb.icon} /></span>
                  <span className="section-chip__off"><PlusIcon className="section-chip__plus" /></span>
                </span>
                <span className="section-chip__word">{look.label}</span>
              </GlassButtonGroupItem>
            )
          })}
          {isCopiesDeep && <span className="section-filter__gleam" aria-hidden />}
          {isDeep && <span className="section-filter__rim" aria-hidden />}
        </GlassButtonGroup>
      </div>
      <p className="visually-hidden" role="status">{isCopiesPressed && T.copiesStage[copiesStage]}</p>
    </>
  )
}

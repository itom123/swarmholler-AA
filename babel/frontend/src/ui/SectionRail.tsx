import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { GlassLayer } from '@/components/liquid-glass'
import { T } from '@/library/copy'
import { currentSection, lensAt, pickSection, railStart, releasePick, seeSection, type SectionId } from '@/library/section-spy'
import { LensTabs } from './LensTabs'
import { orbOf, SECTION_LOOK } from './section-look'
import { SourceOrb } from './SourceOrb'
import { useMedia } from './use-wide'

export type RailSection = { id: SectionId; count: string; ready: boolean; deep?: boolean }

const SCROLL_KEYS = new Set(['PageUp', 'PageDown', 'Home', 'End', 'ArrowUp', 'ArrowDown', ' '])

const reduced = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches
const barHeight = () => document.querySelector<HTMLElement>('.bar')?.offsetHeight ?? 0
const reveal = (id: SectionId) => document.getElementById(id)?.scrollIntoView({ block: 'start', behavior: reduced() ? 'auto' : 'smooth' })

export function SectionRail({ sections, isHeaderHeld, children }: { sections: RailSection[]; isHeaderHeld: boolean; children?: ReactNode }) {
  const vertical = useMedia('(min-width: 1024px)')
  const [state, setState] = useState(() => railStart(sections[0].id))
  const { picked } = state
  const readyKey = sections.filter((section) => section.ready).map((section) => section.id).join(' ')
  const pickedReady = !!picked && readyKey.includes(picked)
  const wasReady = useRef(pickedReady)

  useEffect(() => {
    const bar = document.querySelector<HTMLElement>('.bar')
    if (!bar) return
    const measure = () => document.documentElement.style.setProperty('--bar-h', `${bar.offsetHeight}px`)
    const observer = new ResizeObserver(measure)
    observer.observe(bar)
    measure()
    return () => {
      observer.disconnect()
      document.documentElement.style.removeProperty('--bar-h')
    }
  }, [])

  useEffect(() => {
    let frame = 0
    const check = () => {
      frame = 0
      const tops = (readyKey ? (readyKey.split(' ') as SectionId[]) : [])
        .map((id) => ({ id, element: document.getElementById(id) }))
        .filter((entry) => entry.element)
        .map(({ id, element }) => ({ id, top: element!.getBoundingClientRect().top }))
      const atEnd = window.scrollY > 0 && window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 4
      const next = currentSection(tops, barHeight() + window.innerHeight * 0.25, atEnd)
      if (next) setState((current) => seeSection(current, next))
    }
    const schedule = () => { if (!frame) frame = requestAnimationFrame(check) }
    schedule()
    window.addEventListener('scroll', schedule, { passive: true })
    window.addEventListener('resize', schedule)
    return () => {
      window.removeEventListener('scroll', schedule)
      window.removeEventListener('resize', schedule)
      cancelAnimationFrame(frame)
    }
  }, [readyKey, sections])

  useEffect(() => {
    const release = () => setState(releasePick)
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null
      if (SCROLL_KEYS.has(event.key) && !target?.closest('input, textarea, button, a, [role="tablist"], [role="menu"]')) release()
    }
    const onPointer = (event: PointerEvent) => { if (event.target === document.documentElement) release() }
    window.addEventListener('wheel', release, { passive: true })
    window.addEventListener('touchmove', release, { passive: true })
    window.addEventListener('keydown', onKey)
    window.addEventListener('pointerdown', onPointer)
    return () => {
      window.removeEventListener('wheel', release)
      window.removeEventListener('touchmove', release)
      window.removeEventListener('keydown', onKey)
      window.removeEventListener('pointerdown', onPointer)
    }
  }, [])

  useEffect(() => {
    if (picked && pickedReady && !wasReady.current) reveal(picked)
    wasReady.current = pickedReady
  }, [picked, pickedReady])

  const select = useCallback((id: SectionId) => {
    wasReady.current = true
    setState((current) => pickSection(current, id))
    if (readyKey) reveal(id)
    else wasReady.current = false
  }, [readyKey])

  return (
    <div className="rail-slot">
      <div className="rail" data-shown={vertical || (isHeaderHeld && !!readyKey)}>
        <nav className="rail__glass" aria-label="Result sections" data-glass-host={vertical ? undefined : ''}>
          {!vertical && <GlassLayer swell={false} />}
          <LensTabs
            label="Result sections"
            vertical={vertical}
            value={lensAt(state)}
            onSelect={select}
            className="lens-tabs--orbs"
            tabs={sections.map((section) => {
              const look = SECTION_LOOK[section.id]
              const orb = orbOf(section.id, section.deep)
              const name = section.deep && section.id === 'sec-copies' ? T.copiesStage.deep : look.name
              return { value: section.id, label: look.label, icon: <SourceOrb tone={orb.tone} icon={orb.icon} />, tone: look.tone, count: section.count, controls: section.id, name: `${name}: ${section.count}` }
            })}
          />
        </nav>
        {children}
      </div>
    </div>
  )
}

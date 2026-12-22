import { useCallback, useEffect, useRef, useState } from 'react'
import { GlassLens } from '@/components/liquid-glass'
import { currentSection, type SectionId } from '@/library/section-spy'
import { BooksIcon, CheckIcon, GlobeIcon } from './icons'

export type RailSection = { id: SectionId; count: string; ready: boolean }

const LOOK: Record<SectionId, { label: string; full: string; icon: typeof BooksIcon; tone: string }> = {
  'sec-library': { label: 'Local', full: 'Local library', icon: CheckIcon, tone: 'local' },
  'sec-zlib': { label: 'ZLIB', full: 'Source Z live catalogue', icon: GlobeIcon, tone: 'zlib' },
  'sec-index': { label: 'Index', full: 'Torrent index', icon: BooksIcon, tone: 'index' },
}

const reduced = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false

function useVertical() {
  const [vertical, setVertical] = useState(() => window.matchMedia('(min-width: 1024px)').matches)
  useEffect(() => {
    const media = window.matchMedia('(min-width: 1024px)')
    const update = () => setVertical(media.matches)
    media.addEventListener('change', update)
    return () => media.removeEventListener('change', update)
  }, [])
  return vertical
}

const barHeight = () => document.querySelector<HTMLElement>('.bar')?.offsetHeight ?? 0

export function SectionRail({ sections }: { sections: RailSection[] }) {
  const vertical = useVertical()
  const [active, setActive] = useState<SectionId>('sec-index')
  const [top, setTop] = useState(0)
  const hold = useRef(0)
  const readyKey = sections.filter((s) => s.ready).map((s) => s.id).join(' ')

  useEffect(() => {
    const bar = document.querySelector<HTMLElement>('.bar')
    if (!bar) return
    const measure = () => {
      setTop(bar.offsetHeight)
      document.documentElement.style.setProperty('--bar-h', `${bar.offsetHeight}px`)
    }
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
      if (Date.now() < hold.current) return
      const tops = (readyKey ? (readyKey.split(' ') as SectionId[]) : [])
        .map((id) => ({ id, element: document.getElementById(id) }))
        .filter((entry) => entry.element)
        .map(({ id, element }) => ({ id, top: element!.getBoundingClientRect().top }))
      const atEnd = window.scrollY > 0 && window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 4
      const next = currentSection(tops, barHeight() + window.innerHeight * 0.25, atEnd)
      if (next) setActive(next)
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

  const go = useCallback((id: SectionId) => {
    const element = document.getElementById(id)
    if (!element) return
    hold.current = Date.now() + 800
    setActive(id)
    element.scrollIntoView({ block: 'start', behavior: reduced() ? 'auto' : 'smooth' })
  }, [])

  return (
    <div className="rail-slot">
      <nav className="rail" aria-label="Result sections" style={{ top: top + 12 }}>
        <div className="rail__list" role="tablist" aria-orientation={vertical ? 'vertical' : 'horizontal'} data-glass-host="">
          <GlassLens value={active} orientation={vertical ? 'vertical' : 'horizontal'} />
          {sections.map((section) => {
            const { label, full, icon: Icon, tone } = LOOK[section.id]
            const selected = section.id === active
            return (
              <button
                key={section.id}
                type="button"
                role="tab"
                aria-selected={selected}
                aria-controls={section.id}
                aria-label={`${full}: ${section.ready ? section.count : 'nothing to show'}`}
                aria-disabled={!section.ready || undefined}
                title={full}
                className="rail__item"
                data-tone={tone}
                onClick={() => { if (section.ready) go(section.id) }}
              >
                {selected && <span aria-hidden data-glass-highlight="" className="rail__highlight" />}
                <span className="rail__orb" aria-hidden><Icon /></span>
                <span className="rail__label">{label}</span>
                <span className="rail__count">{section.count}</span>
              </button>
            )
          })}
        </div>
      </nav>
    </div>
  )
}

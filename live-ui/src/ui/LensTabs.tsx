import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { GlassLens } from '@/components/liquid-glass'
import { A } from '@/app/router'
import { onceSeen } from './once-seen'

export type LensTab<T extends string> = {
  value: T
  label: string
  icon: ReactNode
  to?: string
  count?: string
  name?: string
  tone?: string
  controls?: string
}

type Props<T extends string> = {
  tabs: readonly LensTab<T>[]
  value: T | null
  onSelect?: (value: T) => void
  label: string
  vertical?: boolean
  className?: string
  tone?: string
}

const STEP: Record<string, number> = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }

function moveFocus(event: KeyboardEvent<HTMLElement>) {
  const step = STEP[event.key]
  const items = [...event.currentTarget.querySelectorAll<HTMLElement>('[role="tab"]')]
  const at = items.indexOf(document.activeElement as HTMLElement)
  if (!step || at < 0) return
  event.preventDefault()
  items[(at + step + items.length) % items.length].focus()
}

export function LensTabs<T extends string>({ tabs, value, onSelect, label, vertical = false, className = '', tone }: Props<T>) {
  const orientation = vertical ? 'vertical' : 'horizontal'
  const root = useRef<HTMLDivElement>(null)
  const lastTone = useRef(tone)
  const [lit, move] = useState(value)
  useEffect(() => {
    if (lastTone.current === tone) return move(value)
    return onceSeen(root.current!, () => {
      lastTone.current = tone
      move(value)
    })
  }, [value, tone])
  return (
    <div ref={root} className={`lens-tabs ${className}`} role="tablist" aria-label={label} aria-orientation={orientation} data-glass-host="" onKeyDown={moveFocus}>
      <GlassLens key={tone} value={lit} orientation={orientation} />
      {tabs.map((tab) => {
        const selected = tab.value === value
        const shared = {
          role: 'tab',
          'aria-selected': selected,
          'aria-controls': tab.controls,
          'aria-label': tab.name,
          title: tab.name,
          className: 'lens-tab',
          'data-tone': tab.tone,
          onClick: () => onSelect?.(tab.value),
        } as const
        const content = (
          <>
            {tab.value === lit && <span aria-hidden data-glass-highlight="" className="lens-tab__highlight" />}
            <span className="lens-tab__icon" aria-hidden>{tab.icon}</span>
            <span className="lens-tab__label">{tab.label}</span>
            {tab.count !== undefined && <span className="lens-tab__count">{tab.count}</span>}
          </>
        )
        return tab.to
          ? <A key={tab.value} to={tab.to} aria-current={selected ? 'page' : undefined} {...shared}>{content}</A>
          : <button key={tab.value} type="button" {...shared}>{content}</button>
      })}
    </div>
  )
}

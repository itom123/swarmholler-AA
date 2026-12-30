import type { ReactNode } from 'react'
import { pad } from '@/library/copy'
import { SourceOrb, type SourceIcon, type SourceTone } from './SourceOrb'

type Props = { tone: SourceTone; icon: SourceIcon; title: string; from?: number; count?: number; id?: string; children?: ReactNode }

export function SectionHead({ tone, icon, title, from = 0, count = 0, id, children }: Props) {
  const width = from + count > 99 ? 3 : 2
  return (
    <header className="lane-head">
      <SourceOrb tone={tone} icon={icon} />
      <h3 id={id} className="lane-head__title">{title}</h3>
      {count > 0 && <span className="count">{`[ ${pad(from + 1, width)}–${pad(from + count, width)} ]`}</span>}
      {children && <div className="lane-head__end">{children}</div>}
    </header>
  )
}

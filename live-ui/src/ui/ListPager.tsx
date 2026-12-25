import type { MouseEvent } from 'react'
import { T, fill } from '@/library/copy'
import { Pager } from './Results'

type Props = { page: number; pages: number; step: (dir: number) => void; label: string; className?: string; pagerClassName?: string }

export function revealSection(from: HTMLElement) {
  const section = from.closest<HTMLElement>('[data-paged]')
  if (!section) return
  const margin = parseFloat(getComputedStyle(section).scrollMarginTop) || 0
  if (section.getBoundingClientRect().top < margin) section.scrollIntoView({ block: 'start' })
}

export function ListPager({ page, pages, step, label, className = 'paged__foot', pagerClassName }: Props) {
  if (pages <= 1) return null
  const remember = (e: MouseEvent<HTMLElement>) => {
    const node = e.currentTarget
    requestAnimationFrame(() => revealSection(node))
  }
  return (
    <footer className={className} onClickCapture={remember}>
      <Pager label={fill(T.pageOfTotal, { p: page, n: pages })} ariaLabel={label} className={pagerClassName} canPrev={page > 1} canNext={page < pages} busy={false} onPrev={() => step(-1)} onNext={() => step(1)} />
    </footer>
  )
}

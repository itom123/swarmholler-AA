import { memo, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import { NOTEBOOK } from '@/copy/notebook'
import { draw, drawingOf } from '@/library/ink'
import { layOut, type Laid } from '@/library/notebook-layout'
import { smallOf, type SheetPage } from '@/library/notebooks'
import { paintSoon } from '@/library/paint-soon'
import { isStill } from './motion'

const DEAL: KeyframeAnimationOptions = { duration: 620, easing: 'cubic-bezier(0.2, 0.86, 0.26, 1)', fill: 'backwards' }
const EACH_MS = 16
const LAST_DEALT = 34
const SHARPEST = 2

function Page({ page, box, isDark, isAway, onOpen }: { page: SheetPage; box: Laid; isDark: boolean; isAway: boolean; onOpen: () => void }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const { width, height } = box
  useEffect(() => {
    let over = false
    let stop = () => {}
    smallOf(page.revision).then((said) => {
      if (over || !said) return
      stop = paintSoon(() => {
        const { current: sheet } = canvas
        if (!sheet) return
        const sharp = Math.min(SHARPEST, window.devicePixelRatio || 1)
        sheet.width = Math.round(width * sharp)
        sheet.height = Math.round(height * sharp)
        draw(sheet, page, drawingOf(said), page.top, page.top + (height / width) * page.wide, isDark)
        sheet.dataset.drawn = ''
      })
    }, () => {})
    return () => { over = true; stop() }
  }, [page, width, height, isDark])
  return (
    <button
      type="button"
      className="leaf"
      data-revision={page.revision}
      data-folded={box.isFolded || undefined}
      data-away={isAway || undefined}
      style={{ left: box.left, top: box.top, width, height } as CSSProperties}
      aria-label={NOTEBOOK.page(page.number)}
      onClick={onOpen}
    >
      <canvas ref={canvas} aria-hidden />
    </button>
  )
}

const STEP: Record<string, [across: number, down: number]> = { ArrowRight: [1, 0], ArrowLeft: [-1, 0], ArrowDown: [0, 1], ArrowUp: [0, -1] }

export const Table = memo(function Table({ pages, isDark, away, from, onOpen }: { pages: readonly SheetPage[]; isDark: boolean; away: string | null; from: DOMRect | null; onOpen: (page: SheetPage) => void }) {
  const table = useRef<HTMLDivElement>(null)
  const [room, setRoom] = useState(0)
  useLayoutEffect(() => {
    const { current: place } = table
    if (!place) return
    const watch = new ResizeObserver(() => setRoom(place.clientWidth))
    watch.observe(place)
    setRoom(place.clientWidth)
    return () => watch.disconnect()
  }, [])
  const { boxes, height } = useMemo(() => layOut(pages, room || 1), [pages, room])
  const isLaid = room > 0

  const dealt = useRef(false)
  useLayoutEffect(() => {
    if (!isLaid || dealt.current) return
    dealt.current = true
    if (away || isStill()) return
    const sheets = [...table.current!.children] as HTMLElement[]
    const start = from ?? new DOMRect(window.innerWidth / 2 - 60, window.innerHeight * 0.62, 120, 160)
    sheets.slice(0, LAST_DEALT * 2).forEach((sheet, k) => {
      const to = sheet.getBoundingClientRect()
      if (to.top > window.innerHeight) return
      const move = `perspective(1400px) translate3d(${start.left - to.left}px, ${start.top - to.top}px, 0) rotateX(26deg) rotateZ(${k % 2 ? 3 : -3}deg) scale(${start.width / to.width})`
      const lift = `perspective(1400px) translate3d(${(start.left - to.left) * 0.3}px, ${(start.top - to.top) * 0.3}px, 90px) rotateX(12deg)`
      sheet.animate([{ transform: move, transformOrigin: '0 0' }, { transform: lift, transformOrigin: '0 0', offset: 0.5 }, { transform: 'perspective(1400px)', transformOrigin: '0 0' }], { ...DEAL, delay: Math.min(k, LAST_DEALT) * EACH_MS })
    })
  }, [isLaid, away, from])

  const onKeyDown = (event: React.KeyboardEvent<HTMLElement>) => {
    const step = STEP[event.key]
    const at = [...table.current!.children].indexOf(event.target as HTMLElement)
    if (!step || at < 0 || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return
    const columns = boxes.filter(({ top }) => top === 0).length
    const next = table.current!.children[at + step[0] + step[1] * columns] as HTMLElement | undefined
    if (!next) return
    event.preventDefault()
    next.focus()
  }

  return (
    <div className="desk__room">
      <div ref={table} className="desk__table" role="group" aria-label={NOTEBOOK.pages} style={{ height }} onKeyDown={onKeyDown}>
        {isLaid && pages.map((page, k) => <Page key={page.number} page={page} box={boxes[k]!} isDark={isDark} isAway={away === page.revision} onOpen={() => onOpen(page)} />)}
      </div>
    </div>
  )
})

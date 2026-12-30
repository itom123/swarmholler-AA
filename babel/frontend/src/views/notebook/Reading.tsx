import { memo, useCallback, useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent, type RefObject } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { NOTEBOOK } from '@/copy/notebook'
import { draw, drawingOf, TYPE, type Drawing } from '@/library/ink'
import { readingIn, sheetWidth, type Reading as View } from '@/library/notebook-layout'
import { smallOf, wholeOf, type Row, type SheetPage } from '@/library/notebooks'
import { paintSoon } from '@/library/paint-soon'
import { ArrowLeftIcon, ArrowRightIcon } from '@/ui/icons'
import { isStill } from './motion'
import { useZoom } from './useZoom'

const TILE = 720
const NEAR = 1
const [HEAD, FOOT] = [84, 56]
const [SHARPEST, MOST_PIXELS] = [3, 2400]
const FLIGHT: KeyframeAnimationOptions = { duration: 440, easing: 'cubic-bezier(0.22, 0.9, 0.24, 1)' }
const AWAY: KeyframeAnimationOptions = { duration: 340, easing: 'cubic-bezier(0.4, 0, 0.2, 1)' }
const MOVING_MS = 180
const MINI = { high: 0.7, wide: 46 }
const LINE = 90
const REST_MS = 1400
const ROOM = 92
const NUMBER = 50

const heightOf = (page: SheetPage, view: View, zoom = 1) => (sheetWidth(page, view) * zoom * page.high) / page.wide
const headOf = (page: SheetPage, view: View, zoom = 1) => Math.max(HEAD, (view.tall - heightOf(page, view, zoom)) / 2)

function useDrawing(page: SheetPage, isNear: boolean): { drawing: Drawing | null; isLost: boolean } {
  const [drawing, setDrawing] = useState<Drawing | null>(null)
  const [isLost, setLost] = useState(false)
  useEffect(() => {
    if (!isNear) return
    let over = false
    let isWhole = false
    setLost(false)
    smallOf(page.revision).then((said) => { if (!over && !isWhole && said) setDrawing(drawingOf(said)) }, () => {})
    wholeOf(page.revision).then((said) => {
      if (over) return
      if (!said) return setLost(true)
      isWhole = true
      setDrawing(drawingOf(said))
    }, () => { if (!over) setLost(true) })
    return () => { over = true }
  }, [page, isNear])
  return { drawing, isLost }
}

function Tile({ page, drawing, isDark, width, top, height }: { page: SheetPage; drawing: Drawing; isDark: boolean; width: number; top: number; height: number }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  useLayoutEffect(() => paintSoon(() => {
    const { current: tile } = canvas
    if (!tile) return
    const sharp = Math.min(SHARPEST, window.devicePixelRatio || 1, MOST_PIXELS / width)
    tile.width = Math.round(width * sharp)
    tile.height = Math.round(height * sharp)
    const units = page.wide / width
    draw(tile, page, drawing, page.top + top * units, page.top + (top + height) * units, isDark)
  }), [page, drawing, isDark, width, top, height])
  return <canvas ref={canvas} className="sheet__tile" style={{ top, height }} aria-hidden />
}

function Words({ rows, page, width }: { rows: readonly Row[]; page: SheetPage; width: number }) {
  const place = useRef<HTMLDivElement>(null)
  const scale = width / page.wide
  useLayoutEffect(() => {
    for (const line of place.current!.children as unknown as HTMLElement[]) {
      line.style.transform = ''
      const own = line.offsetWidth
      if (own) line.style.transform = `scaleX(${(Number(line.dataset.wide) * scale) / own})`
    }
  }, [rows, scale])
  return (
    <div ref={place} className="sheet__words" style={{ fontFamily: TYPE }}>
      {rows.map(([x, y, size, , text, wide], k) => <p key={k} data-wide={wide} style={{ left: (x - page.left) * scale, top: (y - size - page.top) * scale, fontSize: size * scale }}>{text}</p>)}
    </div>
  )
}

type LeafProps = { page: SheetPage; view: View; isDark: boolean; isHere: boolean; isNear: boolean; isHidden: boolean; at: number; onChoose: (at: number) => void; onMove: (at: number, top: number) => void; onZoom: (zoom: number) => void }

const Leaf = memo(function Leaf({ page, view, isDark, isHere, isNear, isHidden, at: place, onChoose, onMove, onZoom }: LeafProps) {
  const leaf = useRef<HTMLDivElement>(null)
  const sheet = useRef<HTMLDivElement>(null)
  const zoom = useZoom(leaf, sheet, isHere, (step) => onChoose(place + step))
  useEffect(() => { if (isHere) onZoom(zoom) }, [isHere, zoom])
  const { drawing, isLost } = useDrawing(page, isNear)
  const [at, setAt] = useState(0)
  const { tall } = view
  const width = sheetWidth(page, view) * zoom
  const height = heightOf(page, view, zoom)
  const tiles = Math.ceil(height / TILE)
  const beyond = isHere ? 1 : 0
  const seen = [Math.max(0, at - beyond), Math.min(tiles - 1, at + Math.ceil((tall - (at ? 0 : headOf(page, view, zoom))) / TILE) - 1 + beyond + (at ? 1 : 0))] as const
  return (
    <div
      ref={leaf}
      className="read__leaf"
      data-here={isHere || undefined}
      data-zoomed={zoom > 1 || undefined}
      style={{ width: view.width }}
      tabIndex={isHere ? 0 : -1}
      role="group"
      aria-label={NOTEBOOK.page(page.number)}
      aria-hidden={!isHere}
      onClick={isHere ? undefined : () => onChoose(place)}
      onScroll={({ currentTarget: { scrollTop } }) => {
        setAt(Math.max(0, Math.floor((scrollTop - HEAD) / TILE)))
        onMove(place, scrollTop)
      }}
    >
      <div ref={sheet} className="sheet3" style={{ width, height, marginTop: headOf(page, view, zoom), marginBottom: FOOT, visibility: isHidden ? 'hidden' : undefined }}>
        {isNear && drawing && Array.from({ length: seen[1] - seen[0] + 1 }, (_, k) => seen[0] + k).map((k) => (
          <Tile key={k} page={page} drawing={drawing} isDark={isDark} width={width} top={k * TILE} height={Math.min(TILE, height - k * TILE)} />
        ))}
        {isHere && drawing && drawing.rows.length > 0 && <Words rows={drawing.rows} page={page} width={width} />}
        {isLost && !drawing && <p className="sheet__lost" role="alert">{NOTEBOOK.lost}</p>}
      </div>
    </div>
  )
})

type Scroll = { top: number; tell: Set<(top: number) => void> }

function Mini({ page, view, isDark, scroll, zoom, isFloating, move }: { page: SheetPage; view: View; isDark: boolean; scroll: Scroll; zoom: number; isFloating: boolean; move: (top: number) => void }) {
  const [isHeld, setHeld] = useState(false)
  const [isMoving, setMoving] = useState(true)
  const bar = useRef<HTMLDivElement>(null)
  const mark = useRef<HTMLSpanElement>(null)
  const canvas = useRef<HTMLCanvasElement>(null)
  const ratio = page.high / page.wide
  const high = Math.min(view.tall * MINI.high, MINI.wide * ratio)
  const wide = high / ratio
  const height = heightOf(page, view, zoom)
  const share = high / height
  useEffect(() => {
    let over = false
    smallOf(page.revision).then((said) => {
      const { current: mini } = canvas
      if (over || !said || !mini) return
      const sharp = Math.max(2, window.devicePixelRatio || 1)
      mini.width = Math.round(wide * sharp)
      mini.height = Math.round(high * sharp)
      draw(mini, page, drawingOf(said), page.top, page.top + page.high, isDark)
    }, () => {})
    return () => { over = true }
  }, [page, wide, high, isDark])
  const most = height + HEAD + FOOT - view.tall
  const go = (event: PointerEvent<HTMLElement>) => {
    const { top: edge } = event.currentTarget.getBoundingClientRect()
    move(Math.min(most, Math.max(0, (event.clientY - edge) / share + HEAD - view.tall / 2)))
  }
  useLayoutEffect(() => {
    let timer = 0
    const show = (top: number) => {
      const from = Math.max(0, top - HEAD) * share
      const to = Math.min(high, (top - HEAD + view.tall) * share)
      Object.assign(mark.current!.style, { transform: `translateY(${from}px)`, height: `${Math.max(8, to - from)}px` })
      window.clearTimeout(timer)
      setMoving(true)
      timer = window.setTimeout(() => {
        setMoving(false)
        bar.current?.setAttribute('aria-valuenow', `${Math.round((100 * top) / most)}`)
      }, REST_MS)
    }
    show(scroll.top)
    scroll.tell.add(show)
    return () => { window.clearTimeout(timer); scroll.tell.delete(show) }
  }, [scroll, share, high, most, view.tall])
  return (
    <div
      ref={bar}
      className="mini"
      data-floating={isFloating || undefined}
      data-shown={isHeld || isMoving || undefined}
      role="scrollbar"
      aria-label={NOTEBOOK.place}
      aria-orientation="vertical"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round((100 * scroll.top) / most)}
      style={{ width: wide, height: high }}
      onPointerDown={(event) => {
        event.preventDefault()
        event.currentTarget.setPointerCapture(event.pointerId)
        setHeld(true)
        go(event)
      }}
      onLostPointerCapture={() => setHeld(false)}
      onPointerMove={(event) => { if (event.currentTarget.hasPointerCapture(event.pointerId)) go(event) }}
    >
      <canvas ref={canvas} aria-hidden />
      <span ref={mark} className="mini__here" />
    </div>
  )
}

const tableSheet = (revision: string) => document.querySelector<HTMLElement>(`.desk__table [data-revision="${revision}"]`)

function useView(place: RefObject<HTMLElement | null>): View | null {
  const [view, setView] = useState<View | null>(null)
  useLayoutEffect(() => {
    const { current } = place
    if (!current) return
    const look = () => {
      const { clientWidth: room, clientHeight: tall } = current
      setView((now) => (now?.room === room && now.tall === tall ? now : readingIn(room, tall)))
    }
    const watch = new ResizeObserver(look)
    watch.observe(current)
    look()
    return () => watch.disconnect()
  }, [place])
  return view
}

export type Closing = { close: () => Promise<void> }

export const Reading = memo(function Reading({ pages, isDark, at, onAt, onClose, closing }: { pages: readonly SheetPage[]; isDark: boolean; at: number; onAt: (at: number) => void; onClose: () => void; closing: RefObject<Closing | null> }) {
  const place = useRef<HTMLDivElement>(null)
  const strip = useRef<HTMLDivElement>(null)
  const flyer = useRef<HTMLDivElement>(null)
  const veil = useRef<HTMLElement>(null)
  const view = useView(place)
  const [isFlying, setFlying] = useState(() => !isStill())
  const scroll = useRef<Scroll>({ top: 0, tell: new Set() }).current
  const number = useRef<HTMLParagraphElement>(null)
  const [zoom, setZoom] = useState(1)
  const now = useRef(at)
  const step = view ? view.width + view.gap : 0
  const page = pages[at]!
  const leafAt = useCallback((k: number) => strip.current?.children[k] as HTMLElement | undefined, [])

  const head = view ? headOf(page, view, zoom) - NUMBER : 0
  const moved = useCallback((k: number, top: number) => {
    if (k !== now.current) return
    scroll.top = top
    number.current?.toggleAttribute('data-away', top > head)
    for (const tell of scroll.tell) tell(top)
  }, [scroll, head])

  useLayoutEffect(() => {
    if (!view || !strip.current) return
    strip.current.scrollLeft = now.current * step
  }, [view, step])

  useEffect(() => {
    if (!view || now.current === at) return
    now.current = at
    strip.current?.scrollTo({ left: at * step, behavior: isStill() ? 'auto' : 'smooth' })
  }, [at, view, step])

  useEffect(() => {
    moved(at, leafAt(at)?.scrollTop ?? 0)
    if (!isFlying) leafAt(at)?.focus({ preventScroll: true })
  }, [at, isFlying, leafAt, moved])

  const fly = useCallback(async (isOpening: boolean) => {
    const { current: sheet } = flyer
    const leaf = leafAt(now.current)
    const target = pages[now.current]!
    const spot = tableSheet(target.revision)
    if (!isOpening) spot?.scrollIntoView({ block: 'nearest' })
    const small = await Promise.race([smallOf(target.revision).catch(() => null), new Promise<null>((done) => setTimeout(done, 250, null))])
    const there = spot?.getBoundingClientRect()
    if (!view || !sheet || !leaf || !there?.width || !small || isStill() || leaf.scrollTop > view.tall * 0.6 || leaf.dataset.zoomed !== undefined) return
    const { tall, room } = view
    const width = sheetWidth(target, view)
    const height = Math.min(heightOf(target, view), tall * 1.4)
    const left = (room - width) / 2
    const head = headOf(target, view) - leaf.scrollTop
    const canvas = sheet.firstElementChild as HTMLCanvasElement
    const sharp = Math.min(2, window.devicePixelRatio || 1)
    canvas.width = Math.round(width * sharp)
    canvas.height = Math.round(height * sharp)
    draw(canvas, target, drawingOf(small), target.top, target.top + (height / width) * target.wide, isDark)
    Object.assign(sheet.style, { left: `${left}px`, top: `${head}px`, width: `${width}px`, height: `${height}px`, display: 'block' })
    const scale = there.width / width
    const cut = Math.max(0, height - there.height / scale)
    const far = { transform: `perspective(1600px) translate3d(${there.left - left}px, ${there.top - head}px, 0) scale(${scale})`, clipPath: `inset(-40px -40px ${cut ? cut : -40}px -40px)` }
    const mid = { transform: `perspective(1600px) translate3d(${(there.left - left) * 0.42}px, ${(there.top - head) * 0.42}px, 0) scale(${1 - (1 - scale) * 0.42}) rotateX(${isOpening ? 7 : -7}deg)`, offset: 0.42 }
    const near = { transform: 'perspective(1600px)', clipPath: 'inset(-40px)' }
    const frames = isOpening ? [far, mid, near] : [near, { ...mid, offset: 0.58 }, far]
    place.current!.animate([{ '--veil': isOpening ? 0 : 1 }, { '--veil': isOpening ? 1 : 0 }] as unknown as Keyframe[], { ...(isOpening ? FLIGHT : AWAY), fill: 'both' })
    await sheet.animate(frames, isOpening ? FLIGHT : AWAY).finished.catch(() => {})
  }, [leafAt, pages, view, isDark])

  useLayoutEffect(() => { veil.current!.style.backgroundColor = document.querySelector<HTMLElement>('.desk')?.style.backgroundColor ?? '' }, [])

  const began = useRef(false)
  useLayoutEffect(() => {
    if (!view || began.current) return
    began.current = true
    if (!isFlying) return
    void fly(true).finally(() => {
      setFlying(false)
      if (flyer.current) requestAnimationFrame(() => { if (flyer.current) flyer.current.style.display = 'none' })
    })
  }, [view, isFlying, fly])

  useEffect(() => {
    closing.current = { close: async () => { place.current!.dataset.flying = ''; setFlying(true); await fly(false) } }
    return () => { closing.current = null }
  }, [closing, fly])

  const settle = useRef(0)
  const resting = useRef(0)
  const onStrip = () => {
    if (!view || isFlying) return
    window.clearTimeout(settle.current)
    window.clearTimeout(resting.current)
    place.current!.dataset.moving = ''
    const rest = () => {
      const { current: row } = strip
      if (row && Math.abs(row.scrollLeft - Math.round(row.scrollLeft / step) * step) < 2) delete place.current?.dataset.moving
    }
    resting.current = window.setTimeout(rest, MOVING_MS)
    const next = Math.min(pages.length - 1, Math.max(0, Math.round(strip.current!.scrollLeft / step)))
    settle.current = window.setTimeout(() => {
      if (next === now.current) return
      now.current = next
      onAt(next)
    }, 60)
  }
  useEffect(() => () => { window.clearTimeout(settle.current); window.clearTimeout(resting.current) }, [])

  const go = useCallback((to: number) => { if (to >= 0 && to < pages.length && to !== now.current) onAt(to) }, [pages, onAt])
  const scrollBy = (by: number) => leafAt(at)?.scrollBy({ top: by, behavior: isStill() ? 'auto' : 'smooth' })
  const onKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    if (event.altKey || event.ctrlKey || event.metaKey) return
    const { tall = 0 } = view ?? {}
    const act: Record<string, () => void> = {
      ArrowRight: () => go(at + 1), ArrowLeft: () => go(at - 1), ArrowDown: () => scrollBy(LINE), ArrowUp: () => scrollBy(-LINE),
      PageDown: () => scrollBy(tall * 0.85), PageUp: () => scrollBy(-tall * 0.85), Home: () => leafAt(at)?.scrollTo({ top: 0 }), End: () => leafAt(at)?.scrollTo({ top: 1e6 }), Escape: onClose,
    }
    if (['+', '=', '-', '0'].includes(event.key)) {
      event.preventDefault()
      leafAt(at)?.dispatchEvent(new CustomEvent('zoom', { detail: event.key === '0' ? 0 : event.key === '-' ? 1 / 1.25 : 1.25 }))
      return
    }
    if (!act[event.key] || event.key !== 'Escape' && (event.target as HTMLElement).closest('button')) return
    event.preventDefault()
    act[event.key]!()
  }

  const isTight = !!view && view.gap < ROOM
  const hasMini = view && heightOf(page, view, zoom) + HEAD > view.tall * (isTight ? 1.5 : 1.15)
  const spots = view && { '--edge': `${view.edge}px`, '--gap': `${view.gap}px`, '--beside': `${view.edge + (view.width - sheetWidth(page, view)) / 2}px` }
  return (
    <div ref={place} className="read" data-flying={isFlying || undefined} data-narrow={(view && view.edge < 190) || undefined} style={spots as CSSProperties} onKeyDown={onKeyDown}>
      <i ref={veil} className="read__veil" aria-hidden />
      <div ref={strip} className="read__strip" onScroll={onStrip}>
        {view && pages.map((one, k) => (
          <Leaf key={one.number} page={one} view={view} isDark={isDark} isHere={k === at} isNear={Math.abs(k - at) <= NEAR} isHidden={isFlying && k === at} at={k} onChoose={go} onMove={moved} onZoom={setZoom} />
        ))}
      </div>
      {at > 0 && <GlassButton size="lg" className="read__go w-12 !px-0" data-side="before" aria-label={NOTEBOOK.before} title={NOTEBOOK.before} onClick={() => go(at - 1)}><ArrowLeftIcon /></GlassButton>}
      {at < pages.length - 1 && <GlassButton size="lg" className="read__go w-12 !px-0" data-side="next" aria-label={NOTEBOOK.next} title={NOTEBOOK.next} onClick={() => go(at + 1)}><ArrowRightIcon /></GlassButton>}
      {hasMini && !isFlying && <Mini key={page.revision} page={page} view={view} isDark={isDark} scroll={scroll} zoom={zoom} isFloating={isTight || zoom > 1} move={(next) => leafAt(at)?.scrollTo({ top: next })} />}
      <p ref={number} className="read__number" aria-live="polite">{page.number}</p>
      <div ref={flyer} className="read__flyer sheet3" aria-hidden><canvas /></div>
    </div>
  )
})

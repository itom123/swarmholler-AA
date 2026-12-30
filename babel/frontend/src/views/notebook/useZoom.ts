import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from 'react'
import { ZOOM_CLOSE, zoomed } from '@/library/notebook-layout'

type Point = { x: number; y: number }
type Held = Point & { across: number; down: number }

const TWICE_MS = 340
const AFTER_TOUCH_MS = 700
const TWICE_PX = 28
const SWIPE_PX = 64
const LEAN_PX = 4
const EDGE_PX = 2
const WHEEL = 0.011
const WHEEL_REST_MS = 130

const middle = ([a, b]: TouchList | Touch[]): Point => ({ x: (a!.clientX + b!.clientX) / 2, y: (a!.clientY + b!.clientY) / 2 })
const apart = ([a, b]: TouchList | Touch[]): number => Math.hypot(a!.clientX - b!.clientX, a!.clientY - b!.clientY)

export function useZoom(leaf: RefObject<HTMLElement | null>, sheet: RefObject<HTMLElement | null>, isHere: boolean, onEdge: (step: number) => void): number {
  const [zoom, setZoom] = useState(1)
  const now = useRef(1)
  const held = useRef<Held | null>(null)
  const edge = useRef(onEdge)
  edge.current = onEdge

  useLayoutEffect(() => {
    now.current = zoom
    const { current: spot } = held
    held.current = null
    if (!spot || !leaf.current || !sheet.current) return
    sheet.current.style.transform = ''
    const { left, top, width, height } = sheet.current.getBoundingClientRect()
    leaf.current.scrollLeft += left + spot.across * width - spot.x
    leaf.current.scrollTop += top + spot.down * height - spot.y
  }, [zoom])

  useEffect(() => {
    const { current: place } = leaf
    const { current: paper } = sheet
    if (!isHere || !place || !paper) return setZoom(1)
    let spot: Held | null = null
    let scale = 1
    let start = 0
    let rest = 0
    let last = { x: 0, y: 0, at: 0 }
    let touched = -AFTER_TOUCH_MS
    let drag: (Point & { before: boolean; next: boolean }) | null = null

    const hold = ({ x, y }: Point) => {
      const { left, top, width, height } = paper.getBoundingClientRect()
      const share = (value: number) => Math.min(1, Math.max(0, value))
      spot = { x, y, across: share((x - left) / width), down: share((y - top) / height) }
      paper.style.transformOrigin = `${100 * spot.across}% ${100 * spot.down}%`
    }
    const show = (by: number, at: Point = spot!) => {
      scale = zoomed(now.current * by) / now.current
      paper.style.transform = `translate(${at.x - spot!.x}px, ${at.y - spot!.y}px) scale(${scale})`
      held.current = { ...spot!, x: at.x, y: at.y }
    }
    const settle = () => {
      const next = zoomed(now.current * scale)
      spot = null
      scale = 1
      if (next !== now.current) return setZoom(next)
      held.current = null
      paper.style.transform = ''
    }
    const jump = (at: Point, by: number) => {
      hold(at)
      show(by)
      settle()
    }

    const onStart = (event: TouchEvent) => {
      const [touch] = event.touches
      const { scrollLeft, scrollWidth, clientWidth } = place
      drag = event.touches.length === 1 && now.current > 1
        ? { x: touch!.clientX, y: touch!.clientY, before: scrollLeft <= EDGE_PX, next: scrollLeft >= scrollWidth - clientWidth - EDGE_PX }
        : null
      if (event.touches.length !== 2) return
      event.preventDefault()
      hold(middle(event.touches))
      start = apart(event.touches)
    }
    const turnOf = ({ x, y }: Point, least: number): number => {
      const [across, down] = drag ? [x - drag.x, y - drag.y] : [0, 0]
      if (Math.abs(across) < least || Math.abs(across) < 1.5 * Math.abs(down)) return 0
      return across < 0 ? Number(drag!.next) : -Number(drag!.before)
    }
    const onMove = (event: TouchEvent) => {
      const [touch] = event.touches
      if (event.touches.length === 1 && turnOf({ x: touch!.clientX, y: touch!.clientY }, LEAN_PX)) return event.preventDefault()
      if (!start || event.touches.length !== 2) return
      event.preventDefault()
      show(apart(event.touches) / start, middle(event.touches))
    }
    const onEnd = (event: TouchEvent) => {
      touched = event.timeStamp
      if (start && event.touches.length < 2) {
        start = 0
        last = { x: 0, y: 0, at: 0 }
        return settle()
      }
      const [touch] = event.changedTouches
      if (!touch || event.touches.length) return
      const at = { x: touch.clientX, y: touch.clientY }
      const turn = turnOf(at, SWIPE_PX)
      if (turn) return edge.current(turn)
      if (event.timeStamp - last.at < TWICE_MS && Math.hypot(at.x - last.x, at.y - last.y) < TWICE_PX) {
        event.preventDefault()
        last = { x: 0, y: 0, at: 0 }
        return jump(at, now.current > 1 ? 1 / now.current : ZOOM_CLOSE)
      }
      last = { ...at, at: event.timeStamp }
    }
    const onWheel = (event: WheelEvent) => {
      if (!event.ctrlKey) return
      event.preventDefault()
      if (!spot) hold({ x: event.clientX, y: event.clientY })
      show(scale * Math.exp(-event.deltaY * WHEEL))
      window.clearTimeout(rest)
      rest = window.setTimeout(settle, WHEEL_REST_MS)
    }
    const onTwice = (event: MouseEvent) => {
      if (event.timeStamp - touched < AFTER_TOUCH_MS || (event.target as HTMLElement).closest('.sheet__words p')) return
      jump({ x: event.clientX, y: event.clientY }, now.current > 1 ? 1 / now.current : ZOOM_CLOSE)
    }
    const onKeys = (event: Event) => {
      const by = (event as CustomEvent<number>).detail
      const { left, top, width, height } = place.getBoundingClientRect()
      jump({ x: left + width / 2, y: top + height / 2 }, by || 1 / now.current)
    }

    place.addEventListener('touchstart', onStart, { passive: false })
    place.addEventListener('touchmove', onMove, { passive: false })
    place.addEventListener('touchend', onEnd, { passive: false })
    place.addEventListener('touchcancel', onEnd, { passive: false })
    place.addEventListener('wheel', onWheel, { passive: false })
    place.addEventListener('dblclick', onTwice)
    place.addEventListener('zoom', onKeys)
    return () => {
      window.clearTimeout(rest)
      paper.style.transform = ''
      place.removeEventListener('touchstart', onStart)
      place.removeEventListener('touchmove', onMove)
      place.removeEventListener('touchend', onEnd)
      place.removeEventListener('touchcancel', onEnd)
      place.removeEventListener('wheel', onWheel)
      place.removeEventListener('dblclick', onTwice)
      place.removeEventListener('zoom', onKeys)
    }
  }, [isHere, leaf, sheet])

  return zoom
}

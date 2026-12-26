import { memo, useEffect, useLayoutEffect, useMemo, useReducer, useRef, useState, type PointerEvent } from 'react'
import { Checkbox } from '@/components/liquid-glass/controls/Checkbox'
import { RangeSlider } from '@/components/liquid-glass/controls/RangeSlider'
import { Switch } from '@/components/liquid-glass/controls/Switch'
import { Adopted, type Grip } from './adopt'
import { written } from './track'

const BLUE = '#0a6cff'
const CLICK_MS = 500
const HALF_KNOB = 24.75

const nothing = () => {}
const isOn = (control: HTMLElement) => control.getAttribute('aria-checked') === 'true'

export const Toggle = memo(function Toggle({ at, on, off }: { at: HTMLElement; on: boolean; off: boolean }) {
  const [asked, setAsked] = useState<boolean | null>(null)
  const answered = useRef(-CLICK_MS)
  const place = useMemo(() => ({ control: at }), [at])

  useEffect(() => {
    const swallow = (event: MouseEvent) => {
      if (!event.isTrusted || !at.contains(event.target as Node) || performance.now() - answered.current > CLICK_MS) return
      answered.current = -CLICK_MS
      event.preventDefault()
      event.stopImmediatePropagation()
    }
    addEventListener('click', swallow, true)
    return () => removeEventListener('click', swallow, true)
  }, [at])

  const change = (next: boolean) => {
    answered.current = performance.now()
    setAsked(next)
    if (next !== isOn(at)) at.click()
    requestAnimationFrame(() => requestAnimationFrame(() => setAsked(null)))
  }
  return <Adopted value={place}><Switch checked={asked ?? on} onChange={change} label="" color={BLUE} disabled={off} /></Adopted>
})

export const Tick = memo(function Tick({ at, on }: { at: HTMLElement; on: boolean }) {
  const [, redraw] = useReducer((turn: number) => turn + 1, 0)
  const place = useMemo(() => ({ control: at, pressed: at.closest<HTMLElement>('button, label') ?? at }), [at])
  useEffect(() => {
    const { pressed } = place
    const types = ['pointerdown', 'pointerup', 'pointerleave', 'pointercancel']
    for (const type of types) pressed.addEventListener(type, redraw)
    return () => { for (const type of types) pressed.removeEventListener(type, redraw) }
  }, [place])
  return <Adopted value={place}><Checkbox checked={on} label="" size="sm" color={BLUE} /></Adopted>
})

function shareOf({ value, min, max }: HTMLInputElement): number {
  const [low, high] = [Number(min), Number(max)]
  return high > low ? (Number(value) - low) / (high - low) : 0
}

function useRail(range: HTMLInputElement, rail: HTMLElement) {
  const [state, setState] = useState(() => ({ share: shareOf(range), width: rail.offsetWidth }))
  useLayoutEffect(() => {
    const read = () => setState((was) => {
      const now = { share: shareOf(range), width: rail.offsetWidth }
      return now.share === was.share && now.width === was.width ? was : now
    })
    const values = new MutationObserver(read)
    const sizes = new ResizeObserver(read)
    values.observe(range, { attributes: true, attributeFilter: ['style', 'value', 'min', 'max'] })
    sizes.observe(rail)
    range.addEventListener('input', read)
    read()
    return () => {
      values.disconnect()
      sizes.disconnect()
      range.removeEventListener('input', read)
    }
  }, [range, rail])
  return state
}

function useMarks(rail: HTMLElement) {
  useLayoutEffect(() => {
    const marks = [...rail.children].filter(({ tagName }) => tagName === 'I')
    if (!marks.length) return
    const row = document.createElement('span')
    row.className = 'marks'
    row.append(...marks)
    rail.append(row)
  }, [rail])
}

const colorOf = (range: HTMLInputElement) => range.style.getPropertyValue('--tr').trim() || BLUE

export const Slider = memo(function Slider({ at }: { at: HTMLInputElement }) {
  const rail = at.parentElement!
  const { share, width } = useRail(at, rail)
  const [isHeld, setHeld] = useState(false)
  const grip = useRef<Grip>({}).current
  const place = useMemo(() => ({ control: rail, grip }), [rail, grip])
  const knob = HALF_KNOB + share * Math.max(0, width - 2 * HALF_KNOB)
  const latest = useRef(knob)
  latest.current = knob
  useMarks(rail)

  useEffect(() => {
    const press = (type: 'pointerdown' | 'pointerup', { timeStamp }: Event) => {
      const box = rail.getBoundingClientRect()
      const hand = { getBoundingClientRect: () => box, setPointerCapture: nothing }
      return { type, button: 0, pointerId: 1, clientX: box.left + latest.current, timeStamp, currentTarget: hand, preventDefault: nothing } as unknown as PointerEvent<never>
    }
    const take = (event: globalThis.PointerEvent) => {
      if (event.button !== 0 || at.disabled) return
      grip.take?.(press('pointerdown', event))
      setHeld(true)
    }
    const leave = (event: globalThis.PointerEvent) => {
      grip.leave?.(press('pointerup', event))
      setHeld(false)
    }
    at.addEventListener('pointerdown', take)
    addEventListener('pointerup', leave)
    addEventListener('pointercancel', leave)
    return () => {
      at.removeEventListener('pointerdown', take)
      removeEventListener('pointerup', leave)
      removeEventListener('pointercancel', leave)
    }
  }, [at, rail, grip])

  const paint = written({ color: colorOf(at), isWedge: rail.matches('.wedge'), isHeld })
  return <Adopted value={place}><RangeSlider value={width ? knob / width : 0} min={0} max={1} step={0.0001} label="" showValue={false} color={paint} /></Adopted>
})

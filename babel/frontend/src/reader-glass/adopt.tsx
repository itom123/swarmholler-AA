import { Fragment, createContext, isValidElement, useContext, useEffect, useLayoutEffect, useRef, type PointerEvent, type ReactElement, type ReactNode, type RefObject } from 'react'
import { createPortal } from 'react-dom'

type Listener = (event: PointerEvent<never>) => void
type Listeners = { onPointerDown?: Listener; onPointerMove?: Listener; onPointerUp?: Listener; onPointerLeave?: Listener; onPointerCancel?: Listener }
type Drawing = ReactElement<{ ref: RefObject<HTMLCanvasElement | null> }>

export type Grip = { take?: Listener; leave?: Listener }
type Place = { control: HTMLElement; pressed?: HTMLElement; grip?: Grip }

const LISTENERS = { pointerdown: 'onPointerDown', pointermove: 'onPointerMove', pointerup: 'onPointerUp', pointerleave: 'onPointerLeave', pointercancel: 'onPointerCancel' } as const

export const Adopted = createContext<Place>(null!)

function useListeners(on: HTMLElement, listeners: Listeners) {
  const latest = useRef(listeners)
  latest.current = listeners
  useEffect(() => {
    const pass = (event: Event) => latest.current[LISTENERS[event.type as keyof typeof LISTENERS]]?.(event as unknown as PointerEvent<never>)
    const types = Object.keys(LISTENERS)
    for (const type of types) on.addEventListener(type, pass)
    return () => { for (const type of types) on.removeEventListener(type, pass) }
  }, [on])
}

function Drawn({ into, children }: { into: HTMLElement; children: ReactNode }) {
  const inside = isValidElement<{ children: ReactNode }>(children) && children.type === Fragment ? children.props.children : children
  const [canvas, plain] = inside as [Drawing, ReactNode]
  const { ref } = canvas.props
  const failed = !!plain
  useEffect(() => {
    const surface = ref.current
    if (!surface || failed) return
    let frame = 0
    const mark = () => {
      if (surface.hasAttribute('width')) frame ||= requestAnimationFrame(() => { frame = requestAnimationFrame(() => { into.dataset.drawn = '' }) })
    }
    const watch = new MutationObserver(mark)
    watch.observe(surface, { attributes: true, attributeFilter: ['width'] })
    mark()
    return () => {
      watch.disconnect()
      cancelAnimationFrame(frame)
      delete into.dataset.drawn
    }
  }, [into, ref, failed])
  return createPortal(canvas, into)
}

function Pressed({ children, ...listeners }: Listeners & { children: ReactNode }) {
  const { control, pressed = control } = useContext(Adopted)
  useListeners(pressed, listeners)
  return <Drawn into={control}>{children}</Drawn>
}

function Track({ ref, onPointerDown, onPointerUp, children }: Listeners & { ref: RefObject<HTMLElement | null>; children: ReactNode }) {
  const { control, grip = {} } = useContext(Adopted)
  useLayoutEffect(() => {
    ref.current = control
    return () => { ref.current = null }
  }, [ref, control])
  useEffect(() => { Object.assign(grip, { take: onPointerDown, leave: onPointerUp }) })
  return <Drawn into={control}>{children}</Drawn>
}

const Inside = ({ children }: { children?: ReactNode }) => <>{children}</>
const Nothing = () => null

export { Pressed as Switch, Pressed as Checkbox, Track as SliderTrack, Inside as Slider, Inside as Field, Nothing as FieldLabel, Nothing as SliderThumb, Nothing as GlassCounter }

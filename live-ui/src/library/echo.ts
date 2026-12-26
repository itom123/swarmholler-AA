const ECHO_MS = 500
const ECHO_PX = 12
const CONTROL = 'button, a, [role^="menuitem"]'
const GUARDED = '.rec, .job, [role="dialog"], [role="alertdialog"], [role="menu"]'

export type Click = { control: unknown; at: number; x: number; y: number }

export const isEcho = (last: Click | null, next: Click) =>
  last !== null && last.control !== next.control && next.at - last.at < ECHO_MS && Math.hypot(next.x - last.x, next.y - last.y) < ECHO_PX

export function guardEchoes(): () => void {
  let last: Click | null = null
  const onClick = (event: MouseEvent) => {
    const control = event.target instanceof Element ? event.target.closest(CONTROL) : null
    if (!control || !event.isTrusted || !event.detail) return
    const next = { control, at: event.timeStamp, x: event.clientX, y: event.clientY }
    if (!isEcho(last, next) || !control.closest(GUARDED)) {
      last = next
      return
    }
    last = { ...last!, at: next.at }
    event.preventDefault()
    event.stopImmediatePropagation()
  }
  window.addEventListener('click', onClick, true)
  return () => window.removeEventListener('click', onClick, true)
}

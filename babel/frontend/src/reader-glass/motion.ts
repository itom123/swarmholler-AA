const LEAVE: KeyframeAnimationOptions = { duration: 180, easing: 'ease-out' }

export const isStill = () => matchMedia('(prefers-reduced-motion: reduce)').matches
const curveOf = (el: Element, name: string) => getComputedStyle(el).getPropertyValue(name).trim() || 'ease-out'
export const springOf = (el: Element) => curveOf(el, '--spring')
export const glideOf = (el: Element) => curveOf(el, '--glide')

export function fadeFrom(host: HTMLElement, gone: HTMLElement | null, to: Keyframe) {
  if (!gone || !host.isConnected || isStill()) return
  const last = gone.cloneNode(true) as HTMLElement
  last.dataset.leaving = ''
  for (const mark of last.querySelectorAll('[data-glass-highlight]')) mark.removeAttribute('data-glass-highlight')
  host.append(last)
  last.animate([{ opacity: 1 }, { opacity: 0, ...to }], LEAVE).finished.catch(() => {}).finally(() => last.remove())
}

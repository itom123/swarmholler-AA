const LEAVE: KeyframeAnimationOptions = { duration: 180, easing: 'ease-out' }

export const isStill = () => matchMedia('(prefers-reduced-motion: reduce)').matches
export const springOf = (el: Element) => getComputedStyle(el).getPropertyValue('--spring').trim() || 'ease-out'

export function fadeFrom(host: HTMLElement, gone: HTMLElement | null, to: Keyframe) {
  if (!gone || !host.isConnected || isStill()) return
  const last = gone.cloneNode(true) as HTMLElement
  last.dataset.leaving = ''
  for (const mark of last.querySelectorAll('[data-glass-highlight]')) mark.removeAttribute('data-glass-highlight')
  host.append(last)
  last.animate([{ opacity: 1 }, { opacity: 0, ...to }], LEAVE).finished.catch(() => {}).finally(() => last.remove())
}

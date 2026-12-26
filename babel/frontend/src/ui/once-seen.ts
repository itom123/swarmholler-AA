import { flushSync } from 'react-dom'

export function onceSeen(element: Element, act: () => void) {
  let timer = 0
  const watch = new IntersectionObserver(() => {
    watch.disconnect()
    timer = window.setTimeout(() => flushSync(act))
  })
  watch.observe(element)
  return () => {
    watch.disconnect()
    clearTimeout(timer)
  }
}

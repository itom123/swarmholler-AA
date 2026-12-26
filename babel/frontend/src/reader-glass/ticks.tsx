import { useEffect, useRef, useState } from 'react'
import { Tick } from './controls'
import { idOf } from './look'

const AHEAD = '160px'

export function Ticks({ all }: { all: { at: HTMLElement; on: boolean }[] }) {
  const [near, setNear] = useState<ReadonlySet<Element>>(new Set())
  const watch = useRef<IntersectionObserver>(null)
  const watched = useRef(new Set<Element>())
  useEffect(() => {
    watch.current ??= new IntersectionObserver((seen) => setNear((was) => {
      const now = new Set([...was].filter((tick) => tick.isConnected))
      for (const { target, isIntersecting } of seen) {
        if (isIntersecting) now.add(target)
        else now.delete(target)
      }
      return now
    }), { root: document.getElementById('panel-body'), rootMargin: AHEAD })
    const wanted = new Set<Element>(all.map(({ at }) => at))
    for (const tick of wanted) if (!watched.current.has(tick)) watch.current.observe(tick)
    for (const tick of watched.current) if (!wanted.has(tick)) watch.current.unobserve(tick)
    watched.current = wanted
  }, [all])
  useEffect(() => () => watch.current?.disconnect(), [])
  return all.filter(({ at }) => near.has(at)).map(({ at, on }) => <Tick key={idOf(at)} at={at} on={on} />)
}

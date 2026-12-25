import { useSyncExternalStore, type AnchorHTMLAttributes, type MouseEvent } from 'react'

export type Route = {
  path: string
  parts: string[]
  query: URLSearchParams
}

function read(): Route {
  const parts = location.pathname.split('/').filter(Boolean)
  return { path: '/' + parts.join('/'), parts, query: new URLSearchParams(location.search) }
}

let current = read()
let entry: number = history.state?.entry ?? 0
const depths = new Map<number, number>()
const listeners = new Set<() => void>()

function emit() {
  current = read()
  listeners.forEach((listener) => listener())
}

history.scrollRestoration = 'manual'
window.addEventListener('popstate', (event) => {
  if (!event.state && location.hash) return
  depths.set(entry, window.scrollY)
  entry = event.state?.entry ?? 0
  emit()
  requestAnimationFrame(() => window.scrollTo(0, depths.get(entry) ?? 0))
})

export const canGoBack = () => !!history.state?.entry

export function useRoute(): Route {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
    () => current,
  )
}

export function navigate(to: string, { replace = false, keep = false } = {}) {
  const target = to.startsWith('/') ? to : '/' + to
  if (replace) history.replaceState({ entry }, '', target)
  else {
    depths.set(entry, window.scrollY)
    entry = Date.now()
    history.pushState({ entry }, '', target)
  }
  emit()
  if (!keep) window.scrollTo(0, 0)
}

export function safeNext(next: string | null, fallback: string): string {
  if (!next || !next.startsWith('/') || next.startsWith('//') || /[\\:]/.test(next)) return fallback
  return next
}

export function A({ to, onClick, ...rest }: { to: string } & AnchorHTMLAttributes<HTMLAnchorElement>) {
  return (
    <a
      href={to}
      onClick={(event: MouseEvent<HTMLAnchorElement>) => {
        onClick?.(event)
        if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return
        event.preventDefault()
        navigate(to)
      }}
      {...rest}
    />
  )
}

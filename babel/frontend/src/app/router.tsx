/**
 * Hash routing, so the single-file prototype works when opened from disk: `index.html#/me`.
 * The real service uses the same paths without the `#` (see 03-experience-map.md §1).
 */
import { useSyncExternalStore, type AnchorHTMLAttributes, type MouseEvent } from 'react'

export type Route = {
  /** e.g. `/admin/waitlist` */
  path: string
  /** Path segments, e.g. ['admin', 'waitlist'] */
  parts: string[]
  query: URLSearchParams
}

function read(): Route {
  // Production uses real paths: `/me`, `/admin/waitlist`, `/register?token=...`.
  const p = location.pathname || '/'
  const path = '/' + p.split('/').filter(Boolean).join('/')
  return { path: path === '/' ? '/' : path, parts: path.split('/').filter(Boolean), query: new URLSearchParams(location.search) }
}

let current = read()
const listeners = new Set<() => void>()
const emit = () => { current = read(); listeners.forEach((l) => l()) }
window.addEventListener('popstate', emit)

export function useRoute(): Route {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l)
      return () => listeners.delete(l)
    },
    () => current,
  )
}

/** Go to an app path such as `/me` or `/login?next=/me`. `replace` keeps history clean for redirects. */
export function navigate(to: string, opts: { replace?: boolean } = {}) {
  const target = to.startsWith('/') ? to : '/' + to
  if (opts.replace) history.replaceState(null, '', target)
  else history.pushState(null, '', target)
  emit()
  window.scrollTo(0, 0)
}

/** Only same-app relative paths are accepted as `next` targets (R1 safe redirect). */
export function safeNext(next: string | null, fallback: string): string {
  if (!next || !next.startsWith('/') || next.startsWith('//') || /[\\:]/.test(next)) return fallback
  return next
}

export const href = (to: string) => '#' + (to.startsWith('/') ? to : '/' + to)

/** An in-app link: `<A to="/me">Profile</A>`. Uses real paths in the live build. */
export function A({ to, onClick, ...rest }: { to: string } & AnchorHTMLAttributes<HTMLAnchorElement>) {
  return (
    <a
      href={to.startsWith('/') ? to : '/' + to}
      onClick={(e: MouseEvent<HTMLAnchorElement>) => {
        onClick?.(e)
        if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return
        e.preventDefault()
        navigate(to)
        window.scrollTo(0, 0)
      }}
      {...rest}
    />
  )
}

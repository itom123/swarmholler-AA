/**
 * PROTOTYPE ONLY · the Prototype controls (bottom left) and the box labels.
 * Rendered only with the prototype's simulated service; the live build never shows or bundles it.
 * Deep links: ?as=visitor|member|new|admin&mail=off&worker=offline&llm=off&empty=1&theme=dark#/route
 * Legacy search previews (the frozen baseline): ?preview=<name>&boxes=1&d7=1 (see README.md).
 */
import { useEffect, useState } from 'react'
import { navigate } from '@/app/router'
import { PREVIEWS, type PreviewPlan } from '@/library/preview'
import { actions, useStore, viewerRole, getState } from '@/proto/store'

function go(changes: Record<string, string | null>) {
  const params = new URLSearchParams(location.search)
  for (const [k, v] of Object.entries(changes)) {
    if (v === null) params.delete(k)
    else params.set(k, v)
  }
  location.search = params.toString()
}

function replace(changes: Record<string, string | null>) {
  const params = new URLSearchParams(location.search)
  for (const [k, v] of Object.entries(changes)) {
    if (v === null) params.delete(k)
    else params.set(k, v)
  }
  history.replaceState(null, '', `${location.pathname}?${params}${location.hash}`)
}

const DOCK = {
  summary: 'Prototype controls',
  note: 'Demo switches only. They disappear in the live build. Everything shown is synthetic.',
  persona: 'View as',
  screens: 'Screens',
  scenarios: 'Scenarios (reloads)',
  legacy: 'Search page previews (members)',
  clear: 'Clear jobs',
  boxes: 'Show box labels (B1–B11)',
  d7: 'Enable optional 8th pill (D7)',
  dark: 'Dark theme',
}

const PERSONAS = [
  { v: 'visitor', label: 'Visitor' },
  { v: 'member', label: 'Member' },
  { v: 'new', label: 'New member' },
  { v: 'admin', label: 'Admin' },
] as const

const SCREENS: { to: string; label: string }[] = [
  { to: '/', label: 'Home / search' },
  { to: '/waitlist', label: 'Waiting list' },
  { to: '/login', label: 'Sign in' },
  { to: '/forgot-password', label: 'Forgot password' },
  { to: '/reset-password?token=demo-reset-valid', label: 'Reset password' },
  { to: '/register?token=demo-invite-valid', label: 'Register (valid)' },
  { to: '/register?token=demo-invite-expired', label: 'Register (expired)' },
  { to: '/me', label: 'Profile home' },
  { to: '/me/upload?kind=book', label: 'Upload book' },
  { to: '/me/upload?kind=journal', label: 'Upload journal' },
  { to: '/me/items/itm-c41d07aa', label: 'Edit item (review)' },
  { to: '/item/itm-7f3a91c2', label: 'Public book' },
  { to: '/item/itm-51aa3e60', label: 'Public journal' },
  { to: '/item/itm-2b8e44d0', label: 'Private item' },
  { to: '/u/sample_member', label: 'Public shelf' },
  { to: '/admin', label: 'Admin overview' },
  { to: '/admin/waitlist', label: 'Admin waiting list' },
  { to: '/admin/users', label: 'Admin members' },
  { to: '/admin/items', label: 'Admin items' },
  { to: '/admin/database', label: 'Database studio' },
  { to: '/admin/worker', label: 'Worker' },
  { to: '/admin/settings', label: 'Settings' },
  { to: '/nothing-here', label: '404' },
]

const SCENARIOS = [
  { k: 'mail', v: 'off', label: 'Mail not configured' },
  { k: 'worker', v: 'offline', label: 'Worker offline' },
  { k: 'llm', v: 'off', label: 'No model key (local only)' },
  { k: 'empty', v: '1', label: 'Empty lists' },
  { k: 'fail', v: 'visibility', label: 'Visibility save fails' },
]

export function ProtoDock({ plan, onClearJobs }: { plan: PreviewPlan; onClearJobs: () => void }) {
  const [boxes, setBoxes] = useState(plan.boxes)
  const [dark, setDark] = useState(() => document.documentElement.getAttribute('data-theme') === 'dark')
  const role = useStore(viewerRole)
  const persona = useStore((s) => (s.viewerId === 5 ? 'new' : viewerRole(s)))
  useEffect(() => {
    document.body.classList.toggle('annotate', boxes)
  }, [boxes])
  const params = new URLSearchParams(location.search)
  return (
    <details className="dock" aria-label={DOCK.summary}>
      <summary>{DOCK.summary}</summary>
      <div className="dock__body" style={{ maxHeight: 'min(70vh, 640px)', overflowY: 'auto' }}>
        <p className="dock__note">{DOCK.note}</p>

        <p className="dock__note" style={{ marginTop: 6, fontWeight: 600, color: 'var(--ink)' }}>{DOCK.persona}</p>
        <div className="dock__grid">
          {PERSONAS.map((p) => (
            <button
              key={p.v}
              type="button"
              className="dock__btn"
              aria-pressed={persona === p.v}
              onClick={() => {
                actions.becomeViewer(p.v)
                replace({ as: p.v === 'visitor' ? null : p.v })
                // Re-run the route's access rules for the new persona.
                const h = location.hash.replace(/^#/, '') || '/'
                navigate(h, { replace: true })
              }}
            >
              {p.label}
            </button>
          ))}
        </div>

        <p className="dock__note" style={{ marginTop: 12, fontWeight: 600, color: 'var(--ink)' }}>{DOCK.screens}</p>
        <div className="dock__grid">
          {SCREENS.map((s) => (
            <button key={s.to} type="button" className="dock__btn" onClick={() => navigate(s.to)}>
              {s.label}
            </button>
          ))}
        </div>

        <p className="dock__note" style={{ marginTop: 12, fontWeight: 600, color: 'var(--ink)' }}>{DOCK.scenarios}</p>
        <div className="dock__grid">
          {SCENARIOS.map((s) => (
            <button key={s.k} type="button" className="dock__btn" aria-pressed={params.get(s.k) === s.v} onClick={() => go({ [s.k]: params.get(s.k) === s.v ? null : s.v, as: getState().viewerId === null ? null : persona })}>
              {s.label}
            </button>
          ))}
        </div>

        {role !== 'visitor' && (
          <>
            <p className="dock__note" style={{ marginTop: 12, fontWeight: 600, color: 'var(--ink)' }}>{DOCK.legacy}</p>
            <div className="dock__grid">
              {PREVIEWS.map((p) => (
                <button key={p.name} type="button" className="dock__btn" data-pack={p.pack ? '' : undefined} aria-pressed={plan.name === p.name} onClick={() => go({ preview: p.name, as: persona })}>
                  {p.label}
                </button>
              ))}
              <button type="button" className="dock__btn" onClick={onClearJobs}>
                {DOCK.clear}
              </button>
            </div>
            <label className="dock__check">
              <input
                type="checkbox"
                checked={boxes}
                onChange={(e) => {
                  setBoxes(e.target.checked)
                  replace({ boxes: e.target.checked ? '1' : null })
                }}
              />
              {DOCK.boxes}
            </label>
            <label className="dock__check">
              <input type="checkbox" checked={plan.d7} onChange={(e) => go({ d7: e.target.checked ? '1' : null, as: persona })} />
              {DOCK.d7}
            </label>
          </>
        )}
        <label className="dock__check">
          <input
            type="checkbox"
            checked={dark}
            onChange={(e) => {
              setDark(e.target.checked)
              document.documentElement.setAttribute('data-theme', e.target.checked ? 'dark' : 'light')
              replace({ theme: e.target.checked ? 'dark' : 'light' })
            }}
          />
          {DOCK.dark}
        </label>
      </div>
    </details>
  )
}

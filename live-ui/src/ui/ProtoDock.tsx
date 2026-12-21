/**
 * PROTOTYPE ONLY · the Prototype controls (bottom left) and the box labels.
 * Rendered only with the prototype's simulated service; the live build never shows or bundles it.
 * Deep links: ?preview=<name>&boxes=1&d7=1&theme=dark (see README.md).
 */
import { useEffect, useState } from 'react'
import { PREVIEWS, type PreviewPlan } from '@/library/preview'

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
  history.replaceState(null, '', `${location.pathname}?${params}`)
}

const DOCK = {
  summary: 'Prototype controls',
  note: 'Demo switches only. They disappear in the live build. No result on this page is real.',
  clear: 'Clear jobs',
  boxes: 'Show box labels (B1–B11)',
  d7: 'Enable optional 8th pill (D7)',
  dark: 'Dark theme',
}

export function ProtoDock({ plan, onClearJobs }: { plan: PreviewPlan; onClearJobs: () => void }) {
  const [boxes, setBoxes] = useState(plan.boxes)
  const [dark, setDark] = useState(() => document.documentElement.getAttribute('data-theme') === 'dark')
  useEffect(() => {
    document.body.classList.toggle('annotate', boxes)
  }, [boxes])
  return (
    <details className="dock" aria-label={DOCK.summary}>
      <summary>{DOCK.summary}</summary>
      <div className="dock__body">
        <p className="dock__note">{DOCK.note}</p>
        <div className="dock__grid">
          {PREVIEWS.map((p) => (
            <button key={p.name} type="button" className="dock__btn" data-pack={p.pack ? '' : undefined} aria-pressed={plan.name === p.name} onClick={() => go({ preview: p.name })}>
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
          <input type="checkbox" checked={plan.d7} onChange={(e) => go({ d7: e.target.checked ? '1' : null })} />
          {DOCK.d7}
        </label>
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

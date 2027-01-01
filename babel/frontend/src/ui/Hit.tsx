import type { ReactNode } from 'react'
import type { FoundLine } from '@/library/types'

export function wordsOf(terms: { q: string; title: string; author: string } | null): string[] {
  const words = terms ? [terms.q, terms.title, terms.author].join(' ').toLowerCase().split(/\s+/) : []
  return [...new Set(words.map((word) => word.replace(/\*$/, '')).filter(Boolean))]
}

export function Quote({ line: { before, hit, after, marks = [[0, hit.length]] } }: { line: FoundLine }) {
  return (
    <blockquote className="rec__quote">
      {before}
      {marks.map(([from, to], k) => <span key={from}>{hit.slice(marks[k - 1]?.[1] ?? 0, from)}<b>{hit.slice(from, to)}</b></span>)}
      {hit.slice(marks.at(-1)?.[1] ?? 0)}{after}
    </blockquote>
  )
}

export function Hit({ text, words }: { text: string; words: string[] }) {
  const lower = text.toLowerCase()
  if (!words.length || lower.length !== text.length) return <>{text}</>
  const marks: [number, number][] = []
  for (const w of words) {
    let i = 0
    while ((i = lower.indexOf(w, i)) !== -1) {
      marks.push([i, i + w.length])
      i += w.length
    }
  }
  if (!marks.length) return <>{text}</>
  marks.sort((a, b) => a[0] - b[0] || b[1] - a[1])
  const merged: [number, number][] = []
  for (const m of marks) {
    const last = merged[merged.length - 1]
    if (last && m[0] <= last[1]) last[1] = Math.max(last[1], m[1])
    else merged.push([m[0], m[1]])
  }
  const out: ReactNode[] = []
  let at = 0
  merged.forEach(([a, b], k) => {
    if (a > at) out.push(text.slice(at, a))
    out.push(
      <mark key={k} className="hit">
        {text.slice(a, b)}
      </mark>,
    )
    at = b
  })
  if (at < text.length) out.push(text.slice(at))
  return <>{out}</>
}

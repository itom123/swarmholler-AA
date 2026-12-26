import { useCallback, useEffect, useRef, useState } from 'react'
import type { Job } from './types'

const PENDING_KEY = 'swarmholler.pending'
const GAP_MS = 1000

function readPending(): string[] {
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(PENDING_KEY) ?? '[]')
    return Array.isArray(stored) ? stored.filter((id): id is string => typeof id === 'string' && /^[0-9a-f]{32}$/.test(id)) : []
  } catch { return [] }
}

export function saveFile(address: string, name = '') {
  const link = document.createElement('a')
  link.href = address
  link.download = name
  link.rel = 'noopener'
  document.body.append(link)
  link.click()
  link.remove()
}

export function useHandoff(jobs: readonly Job[]): (jobId: string) => void {
  const [pending] = useState(() => new Set(readPending()))
  const line = useRef<Job[]>([])
  const timer = useRef(0)

  const store = useCallback(() => {
    try { localStorage.setItem(PENDING_KEY, JSON.stringify([...pending])) } catch { }
  }, [pending])

  const advance = useCallback(() => {
    const next = timer.current ? undefined : line.current.shift()
    if (!next) return
    saveFile(next.file_url!, next.filename)
    timer.current = window.setTimeout(() => { timer.current = 0; advance() }, GAP_MS)
  }, [])

  useEffect(() => {
    let changed = false
    for (const job of jobs) {
      if (!pending.has(job.id)) continue
      const ready = job.status === 'ready' && !!job.file_url?.startsWith('/api/jobs/')
      if (!ready && job.status !== 'failed' && job.status !== 'expired') continue
      pending.delete(job.id)
      changed = true
      if (ready) line.current.push(job)
    }
    if (changed) store()
    advance()
  }, [jobs, pending, store, advance])

  return useCallback((jobId: string) => {
    pending.add(jobId)
    store()
  }, [pending, store])
}

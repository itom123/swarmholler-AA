import type { Job } from './types'

const ACTIVE_MS = 700
const IDLE_MS = 5000
const LONGEST_WAIT_MS = 15_000
const FULL_EVERY = 10

export const isActive = (job: Job) => job.status !== 'ready' && job.status !== 'failed' && job.status !== 'expired'

export type JobPoll = { poll: (full?: boolean) => Promise<void>; start: () => void; stop: () => void }

export function createJobPoll(load: (full: boolean) => Promise<Job[]>, show: (jobs: Job[]) => void, setOnline: (online: boolean) => void): JobPoll {
  let jobs: Job[] = []
  let timer: ReturnType<typeof setTimeout> | undefined
  let alive = false
  let running = false
  let again: 'no' | 'changes' | 'full' = 'no'
  let sinceFull = FULL_EVERY
  let failures = 0

  const wait = () => {
    if (failures) return Math.min(LONGEST_WAIT_MS, ACTIVE_MS * 2 ** (failures - 1))
    return jobs.some(isActive) && !document.hidden ? ACTIVE_MS : IDLE_MS
  }

  async function poll(full = false): Promise<void> {
    clearTimeout(timer)
    if (!alive) return
    if (running) {
      again = full || again === 'full' ? 'full' : 'changes'
      return
    }
    running = true
    const whole = full || sinceFull >= FULL_EVERY
    try {
      const next = await load(whole)
      sinceFull = whole ? 0 : sinceFull + 1
      failures = 0
      if (JSON.stringify(next) !== JSON.stringify(jobs)) {
        jobs = next
        show(next)
      }
      setOnline(true)
    } catch {
      failures = Math.min(failures + 1, 12)
      if (whole) sinceFull = FULL_EVERY
      setOnline(false)
    }
    running = false
    if (again !== 'no') {
      const whole = again === 'full'
      again = 'no'
      return poll(whole)
    }
    if (alive && (!document.hidden || jobs.some(isActive))) timer = setTimeout(poll, wait())
  }

  const onShow = () => { if (!document.hidden) void poll(true) }
  return {
    poll,
    start() {
      alive = true
      document.addEventListener('visibilitychange', onShow)
      void poll(true)
    },
    stop() {
      alive = false
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', onShow)
    },
  }
}

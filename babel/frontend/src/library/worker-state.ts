import type { WorkerState } from '@/proto/store'

type Look = { label: string; tone: 'neutral' | 'accent' | 'good' | 'warn' | 'crit' }

export const WORKER_LOOK: Record<WorkerState, Look> = {
  queued: { label: 'Queued', tone: 'neutral' },
  extracting: { label: 'Reading', tone: 'accent' },
  enriching: { label: 'Enriching', tone: 'accent' },
  succeeded: { label: 'Ready', tone: 'good' },
  needs_review: { label: 'Needs review', tone: 'warn' },
  failed: { label: 'Failed', tone: 'crit' },
}

export const isBusy = (state: WorkerState) => state === 'queued' || state === 'extracting' || state === 'enriching'

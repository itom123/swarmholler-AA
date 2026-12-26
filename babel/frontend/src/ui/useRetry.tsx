import { useState, type ReactElement } from 'react'
import { T } from '@/library/copy'
import { retryArrival } from '@/library/file-actions'
import { asksFirst, keepsFile, zlibWaiting } from '@/library/found'
import { createLiveApi } from '@/library/live-api'
import { LZ } from '@/library/live-copy'
import { current, type Arrival } from '@/proto/store'
import { ConfirmDialog } from './ConfirmDialog'

const { status } = createLiveApi()
const COST = LZ.last.replace(/^./, (first) => first.toUpperCase())

export function useRetry(): { retry: (arrival: Arrival) => Promise<void>; question: ReactElement | null } {
  const [last, setLast] = useState<Arrival | null>(null)
  const retry = async (arrival: Arrival) => {
    const free = !arrival.found.startsWith('zlive:') || keepsFile(arrival)
    const allowance = free ? null : await status().then((now) => now.allowance, () => null)
    if (asksFirst(free, allowance, zlibWaiting([], current().arrivals))) setLast(arrival)
    else retryArrival(arrival)
  }
  return {
    retry,
    question: last && (
      <ConfirmDialog
        title={LZ.confirmTitle.add(last.title)}
        text={COST}
        confirm={T.vault.add}
        onConfirm={() => retryArrival(last)}
        onClose={() => setLast(null)}
        back={`li:has([data-cover="${last.id}"]) [role="progressbar"]`}
      />
    ),
  }
}

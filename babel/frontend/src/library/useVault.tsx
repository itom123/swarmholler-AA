import { useCallback, useEffect, useMemo, useState } from 'react'
import { toast } from '@/app/toast'
import { ARRIVAL } from '@/copy/arrival'
import { actions, current, FORMATS, lookNow, useStore, type Arrival, type Item } from '@/proto/store'
import { ReadLink } from '@/ui/ReadLink'
import { T } from './copy'
import { downloadPath } from './file-actions'
import { isHere, keepsFile, spotOfJob, spotOfNames, stockOf, zlibWaiting, type Place, type Spot, type Vault } from './found'
import { foundAs, type FoundDetails, type FoundResult } from './found-name'
import { openArrival, openAtLine, openBook, READABLE, startReader, useReaderVersion } from './reader'

const SAME_CLICK_MS = 500

type Wish = 'read' | 'add'
type Asked = Record<string, { why: string | null; wish: Wish }>

const jobName = (jobId: string) => `job:${jobId}`
const sayWhy = (failure: Error) => { toast.error(failure.message) }
const whyOf = ({ error }: Arrival) => ARRIVAL[error ?? 'unavailable']
const itemOf = ({ itemId }: Arrival) => current().items.find(({ id, deletedAt }) => id === itemId && deletedAt === null)

export function useVault(): Vault {
  const items = useStore((s) => s.items)
  const arrivals = useStore((s) => s.arrivals)
  const version = useReaderVersion()
  const viewerId = useStore((s) => s.viewerId)
  const stock = useMemo(() => stockOf(items, arrivals, viewerId), [items, arrivals, viewerId])
  const [asked, setAsked] = useState<Asked>({})
  const [mine] = useState(() => new Map<string, string>())
  const [doing] = useState(() => ({ read: 0, movedAt: 0 }))
  const reads = useCallback((format: string) => version !== null && READABLE.has(format), [version])

  const tell = useCallback(() => {
    for (const arrival of current().arrivals) {
      const { id, state, title, jobId } = arrival
      const notice = mine.get(id)
      if (!notice) continue
      if (state !== 'ready' && state !== 'failed') {
        mine.set(id, jobId ?? notice)
        continue
      }
      mine.delete(id)
      const item = itemOf(arrival)
      if (state === 'failed') toast.error(whyOf(arrival), { id: notice, description: title })
      else toast.success(T.vault.added, { description: title, ...(item && reads(item.file.ext) && { action: { label: T.vault.read, onAction: () => openBook(item) } }) })
    }
  }, [mine, reads])
  useEffect(tell, [arrivals, tell])
  useEffect(() => () => { if (location.pathname !== '/') mine.clear() }, [mine])
  useEffect(() => {
    const onMove = () => { doing.movedAt = performance.now() }
    const moves = ['pointerdown', 'keydown'] as const
    for (const move of moves) window.addEventListener(move, onMove, true)
    return () => { for (const move of moves) window.removeEventListener(move, onMove, true) }
  }, [doing])

  const ask = useCallback(async (name: string, work: () => Promise<Arrival>, wish: Wish = 'add'): Promise<Arrival | string> => {
    const note = (why?: string | null) => setAsked(({ [name]: _, ...rest }) => (why === undefined ? rest : { ...rest, [name]: { why, wish } }))
    note(null)
    try {
      const arrival = await work()
      note()
      return arrival
    } catch (failure) {
      const why = (failure as Error).message
      note(why)
      return why
    }
  }, [])

  const keep = useCallback((answer: Arrival | string): string | null => {
    if (typeof answer === 'string') return answer
    if (answer.state === 'failed') return whyOf(answer)
    mine.set(answer.id, answer.jobId ?? answer.id)
    tell()
    return null
  }, [mine, tell])

  return useMemo(() => {
    const linkOf = (item: Item) => (reads(item.file.ext) ? <ReadLink item={item}>{T.vault.read}</ReadLink> : null)

    const placeOf = (spot: Spot<Item, Arrival>, names: readonly string[]): Place => {
      if (spot.at === 'here') return { at: 'here', file: downloadPath(spot.item), link: linkOf(spot.item), open: (line) => (line ? openAtLine(spot.item, line) : openBook(spot.item)) }
      if (spot.at === 'coming') return { at: 'coming', share: spot.arrival.share, stop: () => void actions.dropArrival(spot.arrival.id).catch(sayWhy) }
      const name = names.find((known) => known in asked)
      if (name !== undefined) {
        const { why, wish } = asked[name]
        return why === null ? { at: 'coming', share: null } : { at: 'failed', why, found: name, kept: false, again: wish }
      }
      if (spot.at === 'failed') return { at: 'failed', why: whyOf(spot.arrival), found: spot.arrival.found, kept: keepsFile(spot.arrival), again: 'add' }
      return { at: 'nowhere', jobId: spot.at === 'offered' ? spot.arrival.jobId : null }
    }

    const send = (result: FoundResult, details: FoundDetails, wish?: Wish) => ask(foundAs(result), () => actions.addFound(result, details), wish)

    return {
      reads,
      takes: (format, kind) => FORMATS[kind].includes(format),
      place: (names) => placeOf(spotOfNames(names, stock), names.own),
      here: (names, details) => isHere(names, details, stock),
      placeOfJob: (jobId) => placeOf(spotOfJob(jobId, stock), [jobName(jobId)]),
      waiting: (jobs) => zlibWaiting(jobs, arrivals),
      read: (result, details) => {
        const from = location.href
        const askedAt = performance.now()
        const turn = ++doing.read
        startReader()
        return send(result, details, 'read').then((arrival) => {
          if (typeof arrival === 'string' || arrival.state === 'failed' || location.href !== from) return
          if (turn !== doing.read || doing.movedAt > askedAt + SAME_CLICK_MS) return void keep(arrival)
          const item = itemOf(arrival)
          if (item) openBook(item)
          else openArrival(arrival)
        })
      },
      add: (result, details) => send(result, details).then((answer) => void keep(answer)),
      addJob: (jobId) => ask(jobName(jobId), () => actions.addJob(jobId)).then(keep),
      look: () => {
        setAsked((all) => Object.fromEntries(Object.entries(all).filter(([, { why }]) => why === null)))
        void lookNow()
      },
      warm: startReader,
    }
  }, [arrivals, ask, asked, doing, keep, reads, stock])
}

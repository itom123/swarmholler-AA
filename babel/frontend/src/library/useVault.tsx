import { useCallback, useEffect, useMemo, useState } from 'react'
import { toast } from '@/app/toast'
import { ARRIVAL } from '@/copy/arrival'
import { actions, current, FORMATS, lookNow, useStore, type Arrival, type Item } from '@/proto/store'
import { ReadLink } from '@/ui/ReadLink'
import { T } from './copy'
import { downloadPath } from './file-actions'
import { keepsFile, spotOfJob, spotOfNames, stockOf, type Place, type Spot, type Vault } from './found'
import { foundAs, type FoundDetails, type FoundResult } from './found-name'
import { openArrival, openBook, READABLE, startReader, useReaderVersion } from './reader'

type Asked = Record<string, string | null>

const jobName = (jobId: string) => `job:${jobId}`
const sayWhy = (failure: Error) => { toast.error(failure.message) }
const whyOf = ({ error }: Arrival) => ARRIVAL[error ?? 'unavailable']
const itemOf = ({ itemId }: Arrival) => current().items.find(({ id, deletedAt }) => id === itemId && deletedAt === null)

export function useVault(): Vault {
  const items = useStore((s) => s.items)
  const arrivals = useStore((s) => s.arrivals)
  const version = useReaderVersion()
  const stock = useMemo(() => stockOf(items, arrivals), [items, arrivals])
  const [asked, setAsked] = useState<Asked>({})
  const [mine] = useState(() => new Set<string>())
  const reads = useCallback((format: string) => version !== null && READABLE.has(format), [version])

  const tell = useCallback(() => {
    for (const arrival of current().arrivals) {
      const { id, state, title } = arrival
      if ((state !== 'ready' && state !== 'failed') || !mine.delete(id)) continue
      const item = itemOf(arrival)
      if (state === 'failed') toast.error(whyOf(arrival), { description: title })
      else toast.success(T.vault.added, { description: title, ...(item && reads(item.file.ext) && { action: { label: T.vault.read, onAction: () => openBook(item) } }) })
    }
  }, [mine, reads])
  useEffect(tell, [arrivals, tell])
  useEffect(() => () => { if (location.pathname !== '/') mine.clear() }, [mine])

  const ask = useCallback(async (name: string, work: () => Promise<Arrival>): Promise<Arrival | string> => {
    const note = (state?: string | null) => setAsked(({ [name]: _, ...rest }) => (state === undefined ? rest : { ...rest, [name]: state }))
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
    mine.add(answer.id)
    tell()
    return null
  }, [mine, tell])

  return useMemo(() => {
    const linkOf = (item: Item) => (reads(item.file.ext) ? <ReadLink item={item}>{T.vault.read}</ReadLink> : null)

    const placeOf = (spot: Spot<Item, Arrival>, names: readonly string[]): Place => {
      if (spot.at === 'here') return { at: 'here', file: downloadPath(spot.item), link: linkOf(spot.item), open: () => openBook(spot.item) }
      if (spot.at === 'coming') return { at: 'coming', share: spot.arrival.share, stop: () => void actions.dropArrival(spot.arrival.id).catch(sayWhy) }
      const name = names.find((known) => known in asked)
      const answer = name === undefined ? undefined : asked[name]
      if (answer === null) return { at: 'coming', share: null }
      if (answer) return { at: 'failed', why: answer, found: name!, kept: false }
      if (spot.at === 'failed') return { at: 'failed', why: whyOf(spot.arrival), found: spot.arrival.found, kept: keepsFile(spot.arrival) }
      return { at: 'nowhere', jobId: spot.at === 'offered' ? spot.arrival.jobId : null }
    }

    const send = (result: FoundResult, details: FoundDetails) => ask(foundAs(result), () => actions.addFound(result, details))

    return {
      reads,
      takes: (format, kind) => FORMATS[kind].includes(format),
      place: (names) => placeOf(spotOfNames(names, stock), names.own),
      placeOfJob: (jobId) => placeOf(spotOfJob(jobId, stock), [jobName(jobId)]),
      read: (result, details) => {
        const from = location.href
        startReader()
        return send(result, details).then((arrival) => {
          if (typeof arrival === 'string' || arrival.state === 'failed' || location.href !== from) return
          const item = itemOf(arrival)
          if (item) openBook(item)
          else openArrival(arrival)
        })
      },
      add: (result, details) => send(result, details).then((answer) => void keep(answer)),
      addJob: (jobId) => ask(jobName(jobId), () => actions.addJob(jobId)).then(keep),
      look: () => void lookNow(),
      warm: startReader,
    }
  }, [ask, asked, keep, reads, stock])
}

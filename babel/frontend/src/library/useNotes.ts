import { useCallback, useEffect, useRef, useState } from 'react'
import { toast } from '@/app/toast'
import { NOTES } from '@/copy/notes'
import { current, lookNow, send } from '@/proto/store'
import { LONGEST_QUERY, NOTES_ON_A_PAGE, queryOf, withShare, type NotesAnswer, type WholePage } from './notes'

const API = '/api/v2/paper'
const PAUSE_MS = 250

export type Failure = Error & { status?: number; code?: string }
export type Trouble = { text: string; canRetry: boolean; isGone?: boolean }
type Known = { query: string; page: number; tries: number; answer: NotesAnswer }

export const isOut = ({ status, code }: Failure) => status === 401 || code === 'other_account'
const isOff = ({ code }: Failure) => code === 'disabled'

export function troubleOf({ message, status }: Failure): Trouble {
  if (status === 404) return { text: NOTES.gone, canRetry: false, isGone: true }
  return { text: message || NOTES.failed, canRetry: status !== 400 }
}

export async function ask<T>(what: 'search' | 'page' | 'share' | 'notebooks' | 'notebook' | 'sheets' | 'picture', body: object): Promise<T> {
  const { viewerId } = current()
  try {
    const answer = await send(`${API}/${what}`, 'POST', body, { 'X-Library-Account': String(viewerId) })
    if (current().viewerId !== viewerId) throw Object.assign(new Error(), { code: 'other_account' })
    return answer as T
  } catch (failure) {
    if (isOut(failure as Failure) || isOff(failure as Failure)) void lookNow()
    throw failure
  }
}

export function useNotes() {
  const [typed, setTyped] = useState('')
  const [page, setPage] = useState(1)
  const [known, setKnown] = useState<Known | null>(null)
  const [trouble, setTrouble] = useState<Trouble | null>(null)
  const [isOn, setOn] = useState(true)
  const [isComposing, setComposing] = useState(false)
  const [tries, setTries] = useState(0)
  const pause = useRef(PAUSE_MS)
  const shown = useRef<Known | null>(null)
  shown.current = known
  const query = queryOf(typed)
  const isTooLong = query.length > LONGEST_QUERY
  const isShown = known?.query === query && known.page === page && known.tries === tries

  const forget = useCallback(() => {
    setTyped('')
    setPage(1)
    setKnown(null)
    setTrouble(null)
  }, [])

  const change = (next: string) => {
    pause.current = PAUSE_MS
    setTyped(next)
    setPage(1)
    setTrouble(null)
    if (!queryOf(next)) setKnown(null)
  }

  const go = (by: number) => {
    pause.current = 0
    setPage((now) => now + by)
  }

  const again = useCallback(() => {
    pause.current = 0
    setTrouble(null)
    setTries((n) => n + 1)
  }, [])

  useEffect(() => {
    if (!query || isTooLong || isComposing || isShown) return
    let over = false
    const fail = (failure: Failure) => {
      if (over) return
      if (isOut(failure)) return forget()
      if (isOff(failure)) setOn(false)
      const before = shown.current
      if (before?.query === query) {
        toast.error(NOTES.failed, { description: failure.message })
        setKnown({ ...before, tries })
        return setPage(before.page)
      }
      setKnown(null)
      setTrouble(troubleOf(failure))
    }
    const timer = window.setTimeout(() => {
      ask<NotesAnswer>('search', { q: query, offset: (page - 1) * NOTES_ON_A_PAGE, limit: NOTES_ON_A_PAGE }).then((answer) => {
        if (over) return
        setOn(answer.enabled)
        if (!answer.enabled) void lookNow()
        if (page > 1 && !answer.hits.length) return setPage(1)
        setKnown({ query, page, tries, answer })
      }, fail)
    }, pause.current)
    return () => {
      over = true
      window.clearTimeout(timer)
    }
  }, [query, page, isTooLong, isComposing, isShown, tries, forget])

  return {
    typed,
    change,
    query: known?.query ?? '',
    answer: known?.answer ?? null,
    isOn,
    trouble: isTooLong ? { text: NOTES.tooLong, canRetry: false } : trouble,
    isWaiting: !!query && !isTooLong && !trouble && !isShown,
    page,
    go,
    again,
    forget,
    composing: { onCompositionStart: () => setComposing(true), onCompositionEnd: () => setComposing(false) },
    markShared: (revision: string, shared: boolean) => setKnown((now) => now && { ...now, answer: withShare(now.answer, revision, shared) }),
  }
}

export function useWholePage(revision: string, onOut: () => void, onGone: () => void) {
  const [whole, setWhole] = useState<WholePage | null>(null)
  const [trouble, setTrouble] = useState<Trouble | null>(null)
  const [tries, setTries] = useState(0)
  const ends = useRef({ onOut, onGone })
  ends.current = { onOut, onGone }
  useEffect(() => {
    let over = false
    ask<WholePage>('page', { revision }).then(
      (page) => { if (!over) setWhole(page) },
      (failure: Failure) => {
        if (over) return
        if (isOut(failure)) return ends.current.onOut()
        const found = troubleOf(failure)
        setTrouble(found)
        if (found.isGone) ends.current.onGone()
      },
    )
    return () => { over = true }
  }, [revision, tries])
  const load = () => {
    setWhole(null)
    setTrouble(null)
    setTries((n) => n + 1)
  }
  return { whole, trouble, load }
}

export type Outcome = 'shared' | 'stopped' | 'changed'

export async function sharePage(revision: string, digest: string): Promise<Outcome> {
  try {
    await ask('share', { revision, shared: true, digest })
    return 'shared'
  } catch (failure) {
    if ((failure as Failure).code === 'changed') return 'changed'
    throw failure
  }
}

export async function stopSharing(revision: string): Promise<Outcome> {
  await ask('share', { revision, shared: false })
  return 'stopped'
}

import { useCallback, useEffect, useRef, useState } from 'react'
import { toast } from '@/app/toast'
import { send } from '@/proto/store'

const QUICK_MS = 1500
const CALM_MS = 5000
const MOST_KEPT = 60

type Polled<T> = { value: T | null; failure: string | null; change: (guess: (value: T) => T, work: () => Promise<unknown>) => Promise<boolean>; retry: () => void }

export function usePolled<T extends { cursor: string }>(address: string, isQuick: (value: T) => boolean): Polled<T> {
  const [value, setValue] = useState<T | null>(null)
  const [failure, setFailure] = useState<string | null>(null)
  const saved = useRef<T | null>(null)
  const writes = useRef(0)
  const look = useRef<() => void>(() => {})
  const quick = useRef(isQuick)
  quick.current = isQuick

  useEffect(() => {
    let timer = 0
    let over = false
    let round = 0
    const ask = async () => {
      window.clearTimeout(timer)
      const mine = ++round
      if (document.hidden) return
      try {
        const known = saved.current?.cursor
        const answer = (await send(known ? `${address}?since=${known}` : address, 'GET')) as T
        if (over || mine !== round) return
        if (answer.cursor) saved.current = answer
        setFailure(null)
        if (!writes.current) setValue(saved.current)
      } catch (problem) {
        if (over || mine !== round) return
        setFailure((problem as Error).message)
      }
      timer = window.setTimeout(ask, saved.current && quick.current(saved.current) ? QUICK_MS : CALM_MS)
    }
    const onShow = () => { if (!document.hidden) void ask() }
    look.current = () => void ask()
    void ask()
    document.addEventListener('visibilitychange', onShow)
    return () => {
      over = true
      window.clearTimeout(timer)
      document.removeEventListener('visibilitychange', onShow)
    }
  }, [address])

  const change = useCallback(async (guess: (value: T) => T, work: () => Promise<unknown>) => {
    writes.current += 1
    setValue((now) => now && guess(now))
    try {
      await work()
      return true
    } catch (problem) {
      toast.error((problem as Error).message)
      return false
    } finally {
      writes.current -= 1
      look.current()
    }
  }, [])
  return { value, failure, change, retry: useCallback(() => look.current(), []) }
}

type Loaded<T> = { value: T | null; address: string | null; failure: string | null }
const remembered = new Map<string, unknown>()

export function useLoaded<T>(address: string | null): Loaded<T> & { stale: boolean; retry: () => void } {
  const [state, setState] = useState<Loaded<T>>({ value: null, address: null, failure: null })
  const [tries, setTries] = useState(0)
  const known = address ? (remembered.get(address) as T | undefined) : undefined
  useEffect(() => {
    if (!address || remembered.has(address)) return
    let over = false
    send(address, 'GET').then(
      (value: T) => {
        remembered.set(address, value)
        if (remembered.size > MOST_KEPT) remembered.delete(remembered.keys().next().value!)
        if (!over) setState({ value, address, failure: null })
      },
      (problem: Error) => { if (!over) setState((before) => ({ ...before, address, failure: problem.message })) },
    )
    return () => { over = true }
  }, [address, tries])
  const retry = useCallback(() => { setState((before) => ({ ...before, failure: null })); setTries((n) => n + 1) }, [])
  if (known !== undefined) return { value: known, address, failure: null, stale: false, retry }
  return { ...state, failure: state.address === address ? state.failure : null, stale: state.address !== address, retry }
}

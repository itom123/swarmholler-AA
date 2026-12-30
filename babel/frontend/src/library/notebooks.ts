import { useEffect, useRef, useState } from 'react'
import { placed, type Placed } from './pictures'
import { ask, troubleOf, isOut, type Failure, type Trouble } from './useNotes'

export type SheetSize = { template: string; left: number; top: number; wide: number; high: number; screen: number }
export type SheetPage = SheetSize & { revision: string; number: number }
export type Notebook = { id: string; title: string; format: 'notebook' | 'pdf'; pages: number; changedAt: number; first: SheetPage }
export type OpenNotebook = { id: string; title: string; format: 'notebook' | 'pdf'; pages: SheetPage[] }
export type Row = [x: number, y: number, size: number, style: string, text: string, wide: number]
export type Lit = [colour: string, text: string, boxes: [number, number, number, number][]]
export type Hung = [name: string, corners: [number, number, number, number, number, number], part: [number, number, number, number]]
type WithPictures = { pictures?: Hung[]; placed?: Placed[] }
export type Small = WithPictures & { rows: Row[]; strokes: [tool: number, paint: string, width: number, moves: number[]][]; lit: Lit[] }
export type Whole = WithPictures & { old: boolean; rows: Row[]; strokes: [tool: number, paint: string, moves: number[]][]; lit: Lit[] }

const AT_ONCE = 24
const LANES = 2
const MOST_WHOLE = 10
const AGAIN_MS = 60_000
const SOON_MS = 5000

export const notebookPath = (id: string, revision?: string) => `/notes/${id}${revision ? `/${revision}` : ''}`

const small = new Map<string, Promise<Small | null>>()
const whole = new Map<string, Promise<Whole | null>>()
let queue: { revision: string; done: (drawing: Small | null) => void; fail: (failure: unknown) => void }[] = []
let lanes = 0

function pump() {
  while (queue.length && lanes < LANES) {
    const part = queue.splice(0, AT_ONCE)
    lanes += 1
    ask<{ sheets: Record<string, Small> }>('sheets', { revisions: part.map(({ revision }) => revision) })
      .then(({ sheets }) => part.forEach(({ revision, done }) => done(sheets[revision] ?? null)), (failure) => part.forEach(({ fail }) => fail(failure)))
      .finally(() => { lanes -= 1; pump() })
  }
}

function kept<T>(store: Map<string, Promise<T>>, revision: string, get: () => Promise<T>): Promise<T> {
  const held = store.get(revision) ?? get()
  store.delete(revision)
  store.set(revision, held)
  held.catch(() => store.delete(revision))
  return held
}

async function hung<T extends WithPictures>(revision: string, asked: Promise<T | null>): Promise<T | null> {
  const said = await asked
  return said?.pictures?.length ? { ...said, placed: await placed(revision, said.pictures) } : said
}

export function smallOf(revision: string): Promise<Small | null> {
  return kept(small, revision, () => hung(revision, new Promise((done, fail) => {
    queue.push({ revision, done, fail })
    queueMicrotask(pump)
  })))
}

export function wholeOf(revision: string): Promise<Whole | null> {
  const held = kept(whole, revision, () => hung(revision, ask<{ sheets: Record<string, Whole> }>('sheets', { revisions: [revision], whole: true }).then(({ sheets }) => sheets[revision] ?? null)))
  for (const name of whole.keys()) {
    if (whole.size <= MOST_WHOLE) break
    whole.delete(name)
  }
  return held
}

export function forgetNotebooks() {
  small.clear()
  whole.clear()
  queue = []
}

function useAsked<T>(what: 'notebooks' | 'notebook', body: object, key: string) {
  const [answer, setAnswer] = useState<T | null>(null)
  const [trouble, setTrouble] = useState<Trouble | null>(null)
  const [tries, setTries] = useState(0)
  const told = useRef('')
  useEffect(() => {
    let over = false
    let asked = 0
    told.current = ''
    const look = (isFirst: boolean) => {
      asked = performance.now()
      ask<T>(what, body).then(
        (found) => {
          const text = JSON.stringify(found)
          if (over || text === told.current) return
          told.current = text
          setTrouble(null)
          setAnswer(found)
        },
        (failure: Failure) => {
          if (over) return
          if (isOut(failure)) return forgetNotebooks()
          const found = troubleOf(failure)
          if (found.isGone) setAnswer(null)
          if (isFirst || found.isGone) setTrouble(found)
        },
      )
    }
    const again = () => { if (!document.hidden && performance.now() - asked > SOON_MS) look(false) }
    setTrouble(null)
    look(true)
    const clock = window.setInterval(again, AGAIN_MS)
    document.addEventListener('visibilitychange', again)
    return () => {
      over = true
      window.clearInterval(clock)
      document.removeEventListener('visibilitychange', again)
    }
  }, [what, key, tries])
  return { answer, trouble, again: () => setTries((n) => n + 1) }
}

export const useNotebooks = (key: string) => useAsked<{ notebooks: Notebook[] }>('notebooks', {}, key)
export const useNotebook = (id: string) => useAsked<OpenNotebook>('notebook', { id }, id)

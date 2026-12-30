import { useEffect, useState } from 'react'
import { ask, troubleOf, isOut, type Failure, type Trouble } from './useNotes'

export type SheetSize = { template: string; left: number; top: number; wide: number; high: number; screen: number }
export type SheetPage = SheetSize & { revision: string; number: number }
export type Notebook = { id: string; title: string; format: 'notebook' | 'pdf'; pages: number; changedAt: number; first: SheetPage }
export type OpenNotebook = { id: string; title: string; format: 'notebook' | 'pdf'; pages: SheetPage[] }
export type Row = [x: number, y: number, size: number, style: string, text: string, wide: number]
export type Lit = [colour: string, text: string, boxes: [number, number, number, number][]]
export type Small = { rows: Row[]; strokes: [tool: number, paint: string, width: number, moves: number[]][]; lit: Lit[] }
export type Whole = { old: boolean; rows: Row[]; strokes: [tool: number, paint: string, moves: number[]][]; lit: Lit[] }

const AT_ONCE = 24
const LANES = 2
const MOST_WHOLE = 10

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

export function smallOf(revision: string): Promise<Small | null> {
  return kept(small, revision, () => new Promise((done, fail) => {
    queue.push({ revision, done, fail })
    queueMicrotask(pump)
  }))
}

export function wholeOf(revision: string): Promise<Whole | null> {
  const held = kept(whole, revision, () => ask<{ sheets: Record<string, Whole> }>('sheets', { revisions: [revision], whole: true }).then(({ sheets }) => sheets[revision] ?? null))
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
  useEffect(() => {
    let over = false
    setTrouble(null)
    ask<T>(what, body).then(
      (found) => { if (!over) setAnswer(found) },
      (failure: Failure) => {
        if (over) return
        if (isOut(failure)) return forgetNotebooks()
        setTrouble(troubleOf(failure))
      },
    )
    return () => { over = true }
  }, [what, key, tries])
  return { answer, trouble, again: () => setTries((n) => n + 1) }
}

export const useNotebooks = (key: string) => useAsked<{ notebooks: Notebook[] }>('notebooks', {}, key)
export const useNotebook = (id: string) => useAsked<OpenNotebook>('notebook', { id }, id)

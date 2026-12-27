import { useSyncExternalStore } from 'react'
import { toast } from '@/app/toast'
import { SHELF } from '@/copy/shelf'
import { awake, type Engine } from './reader'
import type { ShelfName, Stock } from './shelf-list'

const UNDO_MS = 8000
const NOBODY: ReadonlySet<string> = new Set()

type Shelf = { stock: Stock | null; leaving: ReadonlySet<string> }

let owner: number | null = null
let shelf: Shelf = { stock: null, leaving: NOBODY }
const removals = new Set<() => Promise<unknown>>()
const listeners = new Set<() => void>()

function set(patch: Partial<Shelf>) {
  shelf = { ...shelf, ...patch }
  listeners.forEach((listener) => listener())
}

function remembered(viewerId: number): Stock | null {
  try { return JSON.parse(localStorage.getItem(`library.shelf@${viewerId}`) ?? 'null') } catch { return null }
}

export function forgetShelf() {
  owner = null
  removals.clear()
  shelf = { stock: null, leaving: NOBODY }
}

function belongTo(viewerId: number | null) {
  if (owner === viewerId) return
  forgetShelf()
  owner = viewerId
  if (viewerId !== null) shelf = { ...shelf, stock: remembered(viewerId) }
}

export function takeStock(viewerId: number, stock: Stock) {
  belongTo(viewerId)
  set({ stock })
}

export function useShelf(viewerId: number | null): Shelf {
  belongTo(viewerId)
  return useSyncExternalStore((listener) => { listeners.add(listener); return () => { listeners.delete(listener) } }, () => shelf)
}

async function withReader<T>(job: (engine: Engine) => Promise<T>): Promise<T | undefined> {
  try {
    const engine = await awake()
    if (!engine) throw new Error('The reader did not start.')
    return await job(engine)
  } catch (failure) {
    console.error(failure)
    toast.error(SHELF.failed)
    return undefined
  }
}

function without(names: readonly string[]) {
  set({ leaving: new Set([...shelf.leaving].filter((name) => !names.includes(name))) })
}

export function keepOnShelf(name: string) {
  if (shelf.leaving.has(name)) without([name])
}

export function removeBooks(names: readonly string[]) {
  set({ leaving: new Set([...shelf.leaving, ...names]) })
  const finish = async () => {
    if (!removals.delete(finish)) return
    const gone = names.filter((name) => shelf.leaving.has(name))
    if (gone.length) await withReader((engine) => engine.remove(gone)).finally(() => without(gone))
  }
  removals.add(finish)
  toast(SHELF.removed(names.length), {
    duration: UNDO_MS,
    action: { label: SHELF.undo, onAction: () => { removals.delete(finish); without(names) } },
    onDismiss: ({ reason }) => { if (reason !== 'action') void finish() },
  })
}

export const finishRemovals = () => Promise.all([...removals].map((finish) => finish()))

window.addEventListener('pagehide', () => void finishRemovals())

export const moveToShelf = (names: readonly string[], to: string | null) => withReader((engine) => engine.shelve(names, to))
export const arrangeShelves = (wanted: readonly Partial<ShelfName>[]) => withReader((engine) => engine.arrange(wanted))
export const lightLamp = (lamp: Parameters<Engine['lamp']>[0]) => withReader(async (engine) => engine.lamp(lamp))
export const paintTheWall = (wall: Parameters<Engine['wall']>[0]) => withReader(async (engine) => engine.wall(wall))

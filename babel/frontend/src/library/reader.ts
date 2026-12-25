import { useSyncExternalStore } from 'react'
import { canGoBack, navigate } from '@/app/router'
import { toast } from '@/app/toast'
import { READER } from '@/copy/reader'
import { current, useStore, type Arrival, type Item } from '@/proto/store'
import { CLOTHS, clothOf } from './cloth'
import { indexed } from './user-library'

type Theme = 'light' | 'dark'
type Guest = {
  id: string
  title: string
  author: string
  ext: string
  name: string
  size: number
  cloth: string
  rtl: boolean
  designed: boolean | null
  pages: boolean
  asText?: boolean
  ahead?: Promise<Response>
}
type Trip = { step: (share: number) => void; waits: (on: boolean) => void; signal: AbortSignal }

type Engine = {
  read(guest: Guest, trip: Trip): Promise<void>
  shelf(): void
  putAway(): void
  show(on: boolean): void
  theme(name: Theme): void
  leave(): Promise<boolean>
}

type Host = {
  account: number
  theme: Theme
  item(id: string): Guest | null
  connect(engine: Engine): void
  failed(error: Error & { unable?: boolean }): void
  opened(id: string | null): void
  choose(id: string): void
  leave(): void
  details(id: string): void
  wall(paint: string, ink: string): void
  count(books: number): void
  drawn(): void
  tooMuch(): void
}

declare global {
  interface Window { libraryReader?: Host }
}

export type ReaderView = {
  address: string | null
  ready: boolean
  failed: boolean
  arriving: string | null
  share: number
  making: boolean
  trouble: 'lost' | 'unreadable' | null
  count: number | null
  drawn: boolean
}

export const READABLE: ReadonlySet<string> = new Set(['pdf', 'epub', 'txt'])
const IN_PIECES = 6e6
const RIGHT_TO_LEFT = /^(?:ar|arabic|he|hebrew|fa|persian|farsi|ur|urdu|yi|yiddish)\b/i
const START_MS = 45_000
const LAST_MS = 2500
const WAKE_MS = 5000
const REST_MS = 10 * 60_000
const SHUT: ReaderView = { address: null, ready: false, failed: false, arriving: null, share: 0, making: false, trouble: null, count: null, drawn: false }

let view = SHUT
let engine: Engine | null = null
let trip: AbortController | null = null
let openId: string | null = null
let place: { shown: boolean; item: Item | null } = { shown: false, item: null }
let able: boolean | null = null
let account: number | null = null
let resting = 0
let starting = 0
let ahead: { id: string; answer: Promise<Response> } | null = null
const listeners = new Set<() => void>()
const origins = new Map<string, DOMRect>()

function set(patch: Partial<ReaderView>) {
  view = { ...view, ...patch }
  listeners.forEach((listener) => listener())
}

export const useReader = () => useSyncExternalStore((listener) => { listeners.add(listener); return () => { listeners.delete(listener) } }, () => view)

function browserIsAble(): boolean {
  if (able !== null) return able
  const gl = document.createElement('canvas').getContext('webgl2')
  gl?.getExtension('WEBGL_lose_context')?.loseContext()
  able = !!gl && 'CompressionStream' in window && !!HTMLScriptElement.supports?.('importmap')
  return able
}

export const useReaderVersion = () => useStore((s) => (s.settings.reader && browserIsAble() ? s.settings.reader : null))
export const readPath = (item: Item) => `/read/${item.id}`

export function useCanRead(): (item: Item) => boolean {
  const version = useReaderVersion()
  return (item) => !!version && item.deletedAt === null && READABLE.has(item.file.ext)
}

export function byline(authors: readonly string[]): string {
  return authors.length > 2 ? `${authors[0]} et al.` : authors.join(' and ')
}

function guestOf(item: Item): Guest {
  const { meta, name } = indexed(item)
  const { ext, size, designed = null } = item.file
  return {
    id: item.id, title: name, author: byline(meta.authors), ext, name: item.file.name, size, cloth: CLOTHS[clothOf(item.coverHue)], rtl: RIGHT_TO_LEFT.test(meta.language.trim()),
    designed, pages: ext === 'epub' && (designed === true || !!current().settings.originalPages),
  }
}

const LAST = (viewerId: number) => `library.last@${viewerId}`

function keepLast(viewerId: number, id: string) {
  try { localStorage.setItem(LAST(viewerId), id) } catch { }
}

function isOpen(id: string | null) {
  openId = id
  if (id && account !== null) keepLast(account, id)
}

export function lastRead(): Item | null {
  const { items, viewerId } = current()
  const id = viewerId === null ? null : localStorage.getItem(LAST(viewerId))
  return items.find((item) => item.id === id && item.deletedAt === null) ?? null
}

const kept = (name: string) => localStorage.getItem(`library.${name}@${current().viewerId}`)
const booksHere = (): string[] => { try { return JSON.parse(kept('here') ?? '[]') } catch { return [] } }
const opensInPages = ({ id, file }: Item) => !!file.designed || kept(`reading.${id}.pages`) !== null

function fetchAhead(item: Item) {
  const { id, file } = item
  if (ahead?.id === id || file.ext === 'pdf' && file.size > IN_PIECES || opensInPages(item) || booksHere().includes(id)) return
  const answer = fetch(`/api/v2/items/${id}/download`, { credentials: 'same-origin' })
  answer.catch(() => {})
  ahead = { id, answer }
}

function takeAhead(id: string): Promise<Response> | undefined {
  const answer = ahead?.id === id ? ahead.answer : undefined
  ahead = null
  return answer
}

const themeNow = (): Theme => (document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light')

function hostFor(account: number): Host {
  return {
    account,
    theme: themeNow(),
    item: (id) => {
      const item = current().items.find((entry) => entry.id === id && entry.deletedAt === null)
      return item ? guestOf(item) : null
    },
    connect: (made) => {
      clearTimeout(starting)
      engine = made
      set({ ready: true })
      engine.theme(themeNow())
      go(place)
    },
    failed: ({ unable }) => (unable ? set({ failed: true, arriving: null }) : didNotStart()),
    opened: (id) => {
      isOpen(id)
      if (!place.shown || (place.item?.id ?? null) === id || !id && view.arriving) return
      navigate(id ? `/read/${id}` : '/read', { replace: !id || !!place.item })
    },
    choose: (id) => navigate(`/read/${id}`, { replace: !!place.item }),
    leave: () => {
      if (canGoBack()) history.back()
      else navigate(place.item ? `/item/${place.item.id}` : '/', { replace: true })
    },
    details: (id) => navigate(`/item/${id}`),
    wall: (paint, ink) => {
      document.documentElement.style.setProperty('--wall', paint)
      document.documentElement.style.setProperty('--wall-ink', ink)
    },
    count: (count) => set({ count }),
    drawn: () => set({ drawn: true }),
    tooMuch: () => { toast.error(READER.tooMuch) },
  }
}

function didNotStart() {
  putReaderDown()
  set({ trouble: 'lost' })
}

function putReaderDown() {
  clearTimeout(resting)
  clearTimeout(starting)
  trip?.abort()
  engine = trip = openId = account = null
  delete window.libraryReader
  set(SHUT)
}

export function readerBelongsTo(viewerId: number | null) {
  if (account !== null && account !== viewerId) putReaderDown()
}

export function startReader() {
  const { settings, viewerId } = current()
  if (!settings.reader || viewerId === null || !browserIsAble()) return
  const address = `/reader/${settings.reader}/`
  readerBelongsTo(viewerId)
  if (view.address && view.address !== address && !openId) putReaderDown()
  if (view.address) return
  account = viewerId
  window.libraryReader = hostFor(viewerId)
  starting = window.setTimeout(didNotStart, START_MS)
  set({ address, trouble: null })
}

new MutationObserver(() => engine?.theme(themeNow())).observe(document.documentElement, { attributeFilter: ['data-theme'] })

export function go(next: { shown: boolean; item: Item | null }) {
  place = next
  clearTimeout(resting)
  if (!engine) {
    if (next.shown && next.item) fetchAhead(next.item)
    return
  }
  trip?.abort()
  trip = null
  if (!next.shown) {
    engine.putAway()
    engine.show(false)
    openId = null
    resting = window.setTimeout(putReaderDown, REST_MS)
    if (view.arriving || view.trouble) set({ arriving: null, trouble: null })
    return
  }
  engine.show(true)
  if (!next.item) {
    openId = null
    set({ arriving: null, trouble: null })
    engine.shelf()
    return
  }
  if (openId !== next.item.id) fetchBook(next.item)
}

function fetchBook(item: Item, asText = false) {
  const { id } = item
  trip?.abort()
  const journey = new AbortController()
  trip = journey
  const tell = (patch: Partial<ReaderView>) => { if (trip === journey) set(patch) }
  set({ arriving: id, share: 0, making: false, trouble: null })
  engine?.read({ ...guestOf(item), asText, ahead: takeAhead(id) }, { step: (share) => tell({ share }), waits: (making) => tell({ making }), signal: journey.signal }).then(
    () => {
      if (trip !== journey) return
      isOpen(id)
      set({ arriving: null, making: false })
    },
    (failure: Error & { unreadable?: boolean }) => {
      if (trip !== journey) return
      console.error(failure)
      set({ arriving: null, making: false, trouble: failure.unreadable ? 'unreadable' : 'lost' })
    },
  )
}

export function readAsText() {
  if (engine && place.item) fetchBook(place.item, true)
}

export function tryAgain() {
  startReader()
  go(place)
}

export function noteCover(id: string) {
  const cover = document.querySelector(`[data-cover="${CSS.escape(id)}"]`)
  if (cover) origins.set(id, cover.getBoundingClientRect())
}

export function takeCover(id: string): DOMRect | undefined {
  const origin = origins.get(id)
  origins.clear()
  return origin
}

export function openBook(item: Item) {
  noteCover(item.id)
  navigate(readPath(item))
}

export function openArrival(arrival: Arrival) {
  startReader()
  noteCover(arrival.id)
  navigate(`/read/${arrival.id}`)
}

function hasEverything(account: number): boolean {
  const at = (name: string) => localStorage.getItem(`library.${name}@${account}`)
  return at('noted') === at('settled')
}

function awake(): Promise<Engine | null> {
  startReader()
  return new Promise((done) => {
    const look = () => {
      if (!engine && view.address) return
      clearTimeout(timer)
      listeners.delete(look)
      done(engine)
    }
    const timer = window.setTimeout(() => { listeners.delete(look); done(null) }, WAKE_MS)
    listeners.add(look)
    look()
  })
}

async function sentEverything(viewerId: number): Promise<boolean> {
  if (!engine && hasEverything(viewerId)) return true
  const reader = await awake()
  if (!reader) return false
  const late = new Promise<boolean>((done) => { setTimeout(done, LAST_MS, false) })
  return Promise.race([reader.leave().catch(() => false), late])
}

export async function endReading() {
  const { viewerId } = current()
  if (viewerId === null) return
  const safe = await sentEverything(viewerId)
  place = { shown: false, item: null }
  putReaderDown()
  if (!safe) return
  for (const name of ['library', 'pages', 'text']) indexedDB.deleteDatabase(`folio-${name}@${viewerId}`)
  for (const key of Object.keys(localStorage)) if (/^(?:folio|library)\./.test(key) && key.endsWith(`@${viewerId}`)) localStorage.removeItem(key)
}

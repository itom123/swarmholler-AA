import { useSyncExternalStore } from 'react'
import lend from 'virtual:lent-glass'
import { canGoBack, navigate } from '@/app/router'
import { toast } from '@/app/toast'
import { READER } from '@/copy/reader'
import { current, useStore, type Arrival, type Item } from '@/proto/store'
import { cardsOf, mayLookBeyond, take, watchFinds, type Find, type FindCard, type Row } from './beyond'
import { jacketOf } from './cloth'
import { doorJacket, doorOf, doorPicture, doorSpine, enter, fetchDoor, volumesOf, type DoorCard, type Volume } from './doors'
import { printJacket } from './jacket'
import { noteOf, type Citation } from './citation'
import type { Place } from './agent-desk'
import { openOwn, ownCards, ownPicture, type OwnCard } from './own-books'
import type { PageFind, Spot } from './book-pages'
import { artOf, coverPath, LARGEST } from './covers'
import { fillScreen } from './full-screen'
import { journey } from './journey'
import { clearRoom, lightRoom, paintWall, recallRoom, type Lamp, type Room, type Theme, type Wall } from './room'
import { finishRemovals, forgetShelf, keepOnShelf, takeStock } from './shelf'
import type { ShelfName, Stock } from './shelf-list'
import { indexed, isArrival, isMine, itemNamed, readingName, type Book } from './user-library'

type Guest = {
  id: string
  title: string
  author: string
  ext: string
  name: string
  size: number
  file: string
  cloth: string
  cover: { url: string; cloth: string } | { print: (aspect: number) => Promise<Blob | null>; cloth: string } | null
  rtl: boolean
  designed: boolean | null
  pages: boolean
  asText?: boolean
  at?: number
  line?: string
  words?: string
  ahead?: Promise<Response>
}
type Trip = { step: (share: number) => void; waits: (on: boolean) => void; signal: AbortSignal }

export type LightId = Lamp
export type Span = [min: number, max: number, value: number]
export type LightState = {
  on: LightId[]
  lamp: LightId | null
  rows: Partial<Record<'brightness' | 'warmth' | 'time' | 'liveliness', Span>>
  clock: boolean
  side: number
  minutes: number
  left: number | null
  day: Span
  dark: boolean
  wall: 'light' | 'dark'
}
export type LightActs = {
  tell(): void
  tap(id: LightId): void
  set(name: string, value: number | boolean): void
  burn(minutes: number): void
  more(minutes: number): void
  dark(on: boolean): void
  wall(name: 'light' | 'dark'): void
}
export type Desk = {
  light: HTMLCanvasElement
  shown(isLit: boolean, ground: string): void
}

export type Engine = {
  read(guest: Guest, trip: Trip): Promise<void>
  putAway(): void
  news?(): Promise<void>
  show(on: boolean): void
  theme(name: Theme): void
  leave(): Promise<boolean>
  lamp(lamp: Lamp | null): void
  wall(name: Wall): void
  remove(names: readonly string[]): Promise<void>
  shelve(names: readonly string[], shelf: string | null): Promise<void>
  arrange(shelves: readonly Partial<ShelfName>[]): Promise<string[]>
  desk?: { open(desk: Desk): void; close(): void; turn(step: number): void }
  lights?: LightActs
}

type Beyond = {
  isFor(name: string): boolean
  cards(finds: readonly Find[]): FindCard[]
  take(find: Find): void
  watch(listener: () => void): void
}

type Own = {
  cards(finds: readonly PageFind[], open: string): OwnCard[]
  picture(id: string): HTMLElement
  open(find: PageFind, isLine: boolean): void
}

type Doors = {
  books(ids: readonly string[]): Volume[]
  picture(id: string): HTMLElement
  spine(id: string): HTMLElement
  enter(id: string): void
  of(rows: readonly Row[], isFar: boolean): DoorCard | null
  jacket(card: DoorCard): HTMLElement
  take(row: Row, isFar: boolean): void
}

type Host = {
  beyond: Beyond
  doors: Doors
  own: Own
  account: number
  police: boolean
  theme: Theme
  item(name: string): Guest | null
  quote(name: string, page: string): Citation | null
  holds(file: string | null): boolean
  connect(engine: Engine): void
  failed(error: Error & { unable?: boolean }): void
  opened(name: string | null): void
  choose(name: string): void
  leave(): void
  details(name: string): void
  wall(...walls: Parameters<typeof paintWall>): void
  light(room: Room): void
  shelf(stock: Stock): void
  tooMuch(): void
  outside(address: string | null, stage?: HTMLCanvasElement): void
  say(text: string): void
  lights(state: LightState): void
  glass(page: Window): ReturnType<typeof lend>
}

declare global {
  interface Window { libraryReader?: Host }
}

export type Leaving = { address: URL; behind: HTMLCanvasElement | null }

export type ReaderView = {
  address: string | null
  ready: boolean
  failed: boolean
  open: string | null
  arriving: string | null
  way: { walk: number; of: string | null; share: number | null }
  making: boolean
  trouble: 'lost' | 'unreadable' | null
  room: Room | null
  settled: Theme | null
  lights: LightState | null
  leaving: Leaving | null
}

export const READABLE: ReadonlySet<string> = new Set(['pdf', 'epub', 'txt'])
const IN_PIECES = 6e6
const RIGHT_TO_LEFT = /^(?:ar|arabic|he|hebrew|fa|persian|farsi|ur|urdu|yi|yiddish)\b/i
const START_MS = 45_000
const LAST_MS = 2500
const WAKE_MS = 5000
const REST_MS = 10 * 60_000
const OUTSIDE: ReadonlySet<string> = new Set(['http:', 'https:', 'mailto:'])
const NO_WAY = { walk: 0, of: null, share: 0 }
const SHUT: ReaderView = { address: null, ready: false, failed: false, open: null, arriving: null, way: NO_WAY, making: false, trouble: null, room: null, settled: null, lights: null, leaving: null }
const NOWHERE: Stand = { shown: false, id: null, book: null }

type Stand = { shown: boolean; id: string | null; book: Book | null }

let view = SHUT
let engine: Engine | null = null
let trip: { name: string; stop: AbortController } | null = null
let place = NOWHERE
let desk: Desk | null = null
let walk = journey(false)
let walks = 0
let able: boolean | null = null
let account: number | null = null
let resting = 0
let starting = 0
let ahead: { name: string; answer: Promise<Response> } | null = null
let wanted: { name: string } & Spot | null = null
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
export const readPath = (book: Book) => `/read/${book.id}`
const itemIn = (book: Book | null) => (book && !isArrival(book) ? book : null)

export function useCanRead(): (item: Item) => boolean {
  const version = useReaderVersion()
  return (item) => !!version && item.deletedAt === null && READABLE.has(item.file.ext)
}

export const isRightToLeft = (item: Item): boolean => RIGHT_TO_LEFT.test(indexed(item).meta.language.trim())

export function byline(authors: readonly string[]): string {
  return authors.length > 2 ? `${authors[0]} et al.` : authors.join(' and ')
}

function guestOf(item: Item): Guest {
  const { meta, name } = indexed(item)
  const { ext, size, sha256, designed = null } = item.file
  const { cloth } = jacketOf(item)
  const art = artOf(item)
  const fallback = item.kind === 'book' ? { cloth, print: (aspect: number) => printJacket(item, aspect) } : null
  return {
    id: readingName(item), title: name, author: byline(meta.authors), ext, name: item.file.name, size, file: sha256, cloth,
    cover: art ? { url: coverPath(item, LARGEST), cloth: `#${art.tint}` } : fallback, rtl: isRightToLeft(item),
    designed, pages: ext === 'epub' && (designed === true || !!current().settings.originalPages),
  }
}

function isOpen(name: string | null) {
  if (view.open !== name) set({ open: name })
}

const kept = (name: string) => localStorage.getItem(`library.${name}@${current().viewerId}`)
const booksHere = (): string[] => { try { return JSON.parse(kept('here') ?? '[]') } catch { return [] } }
const isHere = (name: string, { file }: Item) => booksHere().includes(name) && kept(`file.${name}`) === file.sha256
const opensInPages = (item: Item) => !!item.file.designed || kept(`reading.${readingName(item)}.pages`) !== null

function fetchAhead(item: Item) {
  const { id, file } = item
  const name = readingName(item)
  if (ahead?.name === name || file.ext === 'pdf' && file.size > IN_PIECES || opensInPages(item) || isHere(name, item)) return
  const answer = fetch(`/api/v2/items/${id}/download`, { credentials: 'same-origin' })
  answer.catch(() => {})
  ahead = { name, answer }
}

function takeAhead(name: string): Promise<Response> | undefined {
  const answer = ahead?.name === name ? ahead.answer : undefined
  ahead = null
  return answer
}

export const themeNow = (): Theme => (document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light')

const idOf = (name: string) => itemNamed(name, current())?.id ?? name

const sceneOf = (room: Room | null) => JSON.stringify(room && [room.tone, room.lamps, room.paint, room.glow])
const sameRoom = (one: Room, other: Room | null) => sceneOf(one) === sceneOf(other)

function hostFor(account: number): Host {
  return {
    account,
    police: current().settings.police?.enabled === true,
    theme: themeNow(),
    item: (name) => {
      const item = itemNamed(name, current())
      return item && guestOf(item)
    },
    quote: (name, page) => {
      const item = itemNamed(name, current())
      return item && noteOf({ kind: item.kind, ...indexed(item).meta, title: item.meta.title || item.file.name }, page)
    },
    holds: (file) => current().items.some((item) => item.file.sha256 === file && item.deletedAt === null && (item.visibility === 'public' || isMine(item, account))),
    connect: (made) => {
      clearTimeout(starting)
      engine = made
      set({ ready: true })
      engine.theme(themeNow())
      go(place)
      if (desk) lightDesk(desk)
    },
    failed: ({ unable }) => (unable ? set({ failed: true, arriving: null }) : didNotStart()),
    opened: (name) => {
      isOpen(name)
      const item = itemIn(place.book)
      if (!place.shown || (item && readingName(item)) === name || !name && view.arriving) return
      navigate(name ? `/read/${idOf(name)}` : '/read', { replace: !name || !!place.book })
    },
    choose: (name) => navigate(`/read/${idOf(name)}`, { replace: !!place.book }),
    leave: () => leaveBook(),
    details: (name) => navigate(`/item/${idOf(name)}`),
    wall: paintWall,
    light: (room) => {
      lightRoom(room)
      const settled = room.turned < 1 ? view.settled : room.tone
      if (!sameRoom(room, view.room) || settled !== view.settled) set({ room, settled })
    },
    shelf: (stock) => takeStock(account, stock),
    tooMuch: () => { toast.error(READER.tooMuch) },
    outside: askToLeave,
    say: (text) => { toast(text) },
    lights: (lights) => set({ lights }),
    glass: lend,
    beyond: {
      isFor: (name) => {
        const item = itemNamed(name, current())
        return !!item && mayLookBeyond(item)
      },
      cards: (finds) => cardsOf(finds),
      take: (find) => take(find, openAtLine),
      watch: watchFinds,
    },
    doors: {
      books: volumesOf,
      picture: doorPicture,
      spine: doorSpine,
      enter: (id) => enter(id, openBook),
      of: doorOf,
      jacket: doorJacket,
      take: (row, isFar) => fetchDoor(row, isFar, openBook),
    },
    own: {
      cards: ownCards,
      picture: ownPicture,
      open: (find, isLine) => openOwn(find, isLine, openAtLine),
    },
  }
}

function pictureOf(stage: HTMLCanvasElement | undefined): HTMLCanvasElement | null {
  if (!stage?.width) return null
  const picture = Object.assign(document.createElement('canvas'), { width: stage.width, height: stage.height })
  picture.getContext('2d')?.drawImage(stage, 0, 0)
  return picture
}

function askToLeave(text: string | null, stage?: HTMLCanvasElement) {
  const address = text && URL.canParse(text) ? new URL(text) : null
  if (address && OUTSIDE.has(address.protocol) && place.shown && view.open) set({ leaving: { address, behind: pictureOf(stage) } })
}

export const stay = () => set({ leaving: null })

export function goOutside(address: URL) {
  const isMail = address.protocol === 'mailto:'
  const link = Object.assign(document.createElement('a'), { href: address.href, rel: 'noopener noreferrer', target: isMail ? '' : '_blank' })
  document.body.append(link)
  link.click()
  link.remove()
}

const homeOf = (book: Book | null) => (!book ? '/' : isArrival(book) ? '/me?focus=vault' : `/item/${book.id}`)

export function leaveBook(home = homeOf(place.book)) {
  if (canGoBack()) history.back()
  else navigate(home, { replace: true })
}

function didNotStart() {
  putReaderDown()
  set({ trouble: 'lost' })
}

function putReaderDown() {
  clearTimeout(resting)
  clearTimeout(starting)
  trip?.stop.abort()
  engine = trip = account = null
  delete window.libraryReader
  set({ ...SHUT, room: view.room, settled: view.settled })
}

function leaveTheRoom() {
  clearRoom()
  set({ room: null, settled: null })
}

export function readerBelongsTo(viewerId: number | null) {
  if (account === null || account === viewerId) return
  putReaderDown()
  leaveTheRoom()
}

export function startReader() {
  const { settings, viewerId } = current()
  if (!settings.reader || viewerId === null || !browserIsAble()) return
  const address = `/reader/${settings.reader}/`
  readerBelongsTo(viewerId)
  if (view.address && view.address !== address && !view.open && !trip) putReaderDown()
  if (view.address) return
  account = viewerId
  window.libraryReader = hostFor(viewerId)
  starting = window.setTimeout(didNotStart, START_MS)
  enterRoom()
  set({ address, trouble: null })
}

export function enterRoom() {
  const { viewerId } = current()
  if (view.room || viewerId === null) return
  const room = recallRoom(viewerId, themeNow())
  set({ room, settled: room?.tone ?? null })
}

function followTheme() {
  if (engine) return engine.theme(themeNow())
  if (!view.room) return
  leaveTheRoom()
  enterRoom()
}

new MutationObserver(followTheme).observe(document.documentElement, { attributeFilter: ['data-theme'] })

function setOut(far: boolean) {
  walk = journey(far)
  walks += 1
}

function follow({ shown, id, book }: Stand) {
  if (!shown || !book) {
    if (view.way !== NO_WAY) set({ way: NO_WAY })
    return
  }
  const { of } = view.way
  const far = isArrival(book)
  const part = far && book.state === 'coming' ? book.share : null
  if (of !== id && of !== book.id || far && book.state === 'failed') setOut(far)
  const share = far ? walk.toLibrary(part) : walk.intoReader(0)
  set({ way: { walk: walks, of: book.id, share: far && part === null && !share ? null : share } })
}

export function go(next: Stand) {
  place = next
  clearTimeout(resting)
  const { shown, book } = next
  const item = itemIn(book)
  if (shown) startReader()
  follow(next)
  if (!engine) {
    if (shown && item) fetchAhead(item)
    return
  }
  if (shown) engine.show(true)
  const name = item && readingName(item)
  if (shown && name && (name === view.open || name === trip?.name)) return
  trip?.stop.abort()
  trip = null
  if (shown && item) return fetchBook(item)
  isOpen(null)
  set({ arriving: null, making: false, trouble: null, leaving: null })
  engine.putAway()
  if (!shown) rest()
}

function rest() {
  if (desk) return
  engine?.show(false)
  resting = window.setTimeout(putReaderDown, REST_MS)
}

function lightDesk(next: Desk) {
  clearTimeout(resting)
  engine?.show(true)
  engine?.desk?.open(next)
}

export function layDesk(next: Desk): () => void {
  desk = next
  startReader()
  if (engine) lightDesk(next)
  return () => {
    if (desk !== next) return
    desk = null
    engine?.desk?.close()
    if (engine && !place.shown) rest()
  }
}

export const lights = (): LightActs | undefined => engine?.lights
export const deskTurned = (step: number) => engine?.desk?.turn(step)

export const tellReader = () => void engine?.news?.()

function fetchBook(item: Item, asText = false) {
  const name = readingName(item)
  const { page: at, line, words }: Spot = wanted?.name === name ? wanted : {}
  wanted = null
  keepOnShelf(name)
  const mine = { name, stop: new AbortController() }
  trip?.stop.abort()
  trip = mine
  const tell = (patch: Partial<ReaderView>) => { if (trip === mine) set(patch) }
  const step = (share: number) => tell({ way: { ...view.way, walk: walks, share: walk.intoReader(share) } })
  isOpen(null)
  set({ arriving: name, making: false, trouble: null })
  step(0)
  engine?.read({ ...guestOf(item), asText, at, line, words, ahead: takeAhead(name) }, { step, waits: (making) => tell({ making }), signal: mine.stop.signal }).then(
    () => {
      if (trip !== mine) return
      trip = null
      isOpen(name)
      set({ arriving: null, making: false })
    },
    (failure: Error & { unreadable?: boolean }) => {
      if (trip !== mine) return
      trip = null
      console.error(failure)
      set({ arriving: null, making: false, trouble: failure.unreadable ? 'unreadable' : 'lost' })
    },
  )
}

export function readAsText() {
  const item = itemIn(place.book)
  if (!engine || !item) return
  setOut(false)
  fetchBook(item, true)
}

export function tryAgain() {
  setOut(false)
  go(place)
}

export function noteCover(id: string) {
  fillScreen()
  const cover = document.querySelector(`[data-cover="${CSS.escape(id)}"]`)
  if (cover) origins.set(id, cover.getBoundingClientRect())
}

export function takeCover(id: string): DOMRect | undefined {
  const origin = origins.get(id)
  origins.clear()
  return origin
}

export function openBook(book: Book) {
  noteCover(book.id)
  navigate(readPath(book))
}

export function openAt(item: Item, page: number) {
  wanted = { name: readingName(item), page }
  openBook(item)
}

export function openAtLine(item: Item, line: string, spot: Spot = {}) {
  wanted = { name: readingName(item), ...spot, line }
  openBook(item)
}

export function aimAt(item: Item, { page, line }: Place) {
  wanted = { name: readingName(item), page, line: line || undefined }
}

export function openArrival(arrival: Arrival) {
  startReader()
  openBook(arrival)
}

function hasEverything(account: number): boolean {
  const at = (name: string) => localStorage.getItem(`library.${name}@${account}`)
  return at('noted') === at('settled')
}

export function awake(): Promise<Engine | null> {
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
  await finishRemovals()
  const safe = await sentEverything(viewerId)
  place = NOWHERE
  putReaderDown()
  leaveTheRoom()
  forgetShelf()
  if (!safe) return
  for (const name of ['library', 'pages', 'text']) indexedDB.deleteDatabase(`folio-${name}@${viewerId}`)
  for (const key of Object.keys(localStorage)) if (/^(?:folio|library)\./.test(key) && key.endsWith(`@${viewerId}`)) localStorage.removeItem(key)
}

import { useDeferredValue, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent, type MouseEvent } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { GlassSelect } from '@/components/liquid-glass/glass-select'
import Checkbox from '@/components/liquid-glass/controls/Checkbox'
import { navigate } from '@/app/router'
import { READER } from '@/copy/reader'
import { SHELF } from '@/copy/shelf'
import { useSelection, type Selection } from '@/library/file-actions'
import { usePaged } from '@/library/paging'
import { byline, enterRoom, openAt, openBook, startReader, tellReader, themeNow, useReader } from '@/library/reader'
import { removeBooks, useShelf } from '@/library/shelf'
import { ANY_SHELF, filterBooks, NO_FILTER, NO_SHELF, shelvedIn, type Group, type Order, type Shelved, type ShelfFilter, type ShelfName } from '@/library/shelf-list'
import { indexed } from '@/library/user-library'
import { useStore } from '@/proto/store'
import { SearchField } from '@/ui/GlassField'
import { GlassStrip } from '@/ui/GlassStrip'
import { BooksIcon, CloseIcon, SlidersIcon } from '@/ui/icons'
import { Cover } from '@/ui/Cover'
import { Empty, PageHead } from '@/ui/kit'
import { ListPager } from '@/ui/ListPager'
import { MoreMenu, type MenuEntry } from '@/ui/MoreMenu'
import { ReadLink } from '@/ui/ReadLink'
import { INK } from '@/ui/tones'
import { MoveDialog, ShelvesDialog } from './dialogs'
import { LightMenu } from './LightMenu'
import './reading.css'

const GROUPS: readonly Group[] = ['all', 'reading', 'finished', 'bookmarked']
const ORDERS: readonly Order[] = ['recent', 'added', 'title', 'author']
const WARM_MS = 900
const WAITING = 6
const ON_A_PAGE = 24
const USUAL_ASPECT = 2 / 3
const [NARROWEST, WIDEST] = [0.58, 0.86]
const MOST_MARKS = 8
const NOW = '(max-width: 767px) 34vw, 232px'
const STAND = '(max-width: 767px) 44vw, 190px'
const CONTROLS = 'input,textarea,select,label,button'

type Moving = { names: string[]; from: string | null }
type Tools = { selection: Selection; move: (moving: Moving) => void }

const titleOf = ({ item }: Shelved) => indexed(item).name
const shapeOf = ({ aspect }: Shelved) => Math.min(WIDEST, Math.max(NARROWEST, aspect ?? USUAL_ASPECT))
const bindingOf = ({ cloth }: Shelved) => (cloth ? { '--cloth': cloth, '--cloth-deep': `color-mix(in srgb, ${cloth}, #000 34%)` } : {}) as CSSProperties

function entriesFor(book: Shelved, { selection, move }: Tools): MenuEntry[] {
  return [
    { label: book.status === 'unread' ? SHELF.start : SHELF.go, onSelect: () => openBook(book.item) },
    ...book.marks.slice(0, MOST_MARKS).map(({ page, label, name }) => ({ label: SHELF.markEntry(label, name), onSelect: () => openAt(book.item, page) })),
    '-',
    { label: SHELF.details, onSelect: () => navigate(`/item/${book.item.id}`) },
    { label: SHELF.move, onSelect: () => move({ names: [book.id], from: book.shelf }) },
    { label: SHELF.select, onSelect: () => selection.set([book.item], true) },
    '-',
    { label: SHELF.remove, onSelect: () => removeBooks([book.id]), destructive: true },
  ]
}

function Line({ book, open = false }: { book: Shelved; open?: boolean }) {
  const { page, last, share, marks, item } = book
  const at = (mark: { at: number }) => ({ '--at': mark.at }) as CSSProperties
  return (
    <div className="line" style={{ '--p': share } as CSSProperties}>
      <span className="line__track" role="img" aria-label={SHELF.line(page, last, marks.length)} />
      {marks.map((mark) => open
        ? <button key={mark.page} type="button" className="line__mark" style={at(mark)} title={SHELF.markEntry(mark.label, mark.name)} aria-label={SHELF.mark(mark.label, mark.name)} onClick={() => openAt(item, mark.page)} />
        : <i key={mark.page} className="line__mark" style={at(mark)} aria-hidden />)}
    </div>
  )
}

function Bound({ book, sizes, ...rest }: { book: Shelved; sizes: string; className?: string; tabIndex?: number; eager?: boolean; 'data-row'?: string }) {
  return <Cover as={ReadLink} item={book.item} book={book.item} sizes={sizes} shape={shapeOf(book)} style={bindingOf(book)} aria-label={SHELF.goOn(titleOf(book))} {...rest} />
}

function Now({ book, tools }: { book: Shelved; tools: Tools }) {
  const { meta, name } = indexed(book.item)
  return (
    <section className="now" aria-label={name}>
      <div className="now__stand"><Bound book={book} sizes={NOW} className="now__cover" eager tabIndex={-1} /></div>
      <div className="now__text">
        <h2 className="now__title">{name}</h2>
        {meta.authors.length > 0 && <p className="now__by">{byline(meta.authors)}</p>}
        <div className="now__place"><Line book={book} open /><span className="now__page">{SHELF.place(book.page, book.last)}</span></div>
        <div className="now__acts">
          <GlassButton asChild size="lg" material="tinted" className={`now__go ${INK}`}><ReadLink item={book.item}>{book.status === 'unread' ? SHELF.start : SHELF.go}</ReadLink></GlassButton>
          <MoreMenu label={SHELF.more(name)} entries={entriesFor(book, tools)} />
        </div>
      </div>
    </section>
  )
}

function Stand({ book, tools }: { book: Shelved; tools: Tools }) {
  const { selection } = tools
  const [open, setOpen] = useState(false)
  const range = useRef(false)
  const isPicking = selection.selected.length > 0
  const isPicked = selection.has(book.item.id)
  const { authors } = indexed(book.item).meta
  const pick = (on: boolean) => selection.pick(book.item, on, range.current)
  const onClickCapture = (event: MouseEvent<HTMLElement>) => {
    range.current = event.shiftKey
    if (!isPicking || !(event.target as HTMLElement).closest('.cover, .caption')) return
    event.preventDefault()
    event.stopPropagation()
    pick(!isPicked)
  }
  return (
    <li
      className="stand"
      data-selected={isPicked || undefined}
      onClickCapture={onClickCapture}
      onContextMenu={(event) => { if (!isPicking && !window.getSelection()?.toString()) { event.preventDefault(); setOpen(true) } }}
      onKeyDown={(event) => {
        if (event.key !== 'Delete' || (event.target as HTMLElement).closest(CONTROLS)) return
        event.preventDefault()
        removeBooks([book.id])
      }}
    >
      <div className="stand__book">
        <Bound book={book} sizes={STAND} data-row="" />
      </div>
      <ReadLink item={book.item} className="caption" tabIndex={-1} aria-hidden>
        <span className="caption__title">{titleOf(book)}</span>
        {authors.length > 0 && <span className="caption__by">{byline(authors)}</span>}
      </ReadLink>
      <div className="stand__foot">
        <Line book={book} />
        <span className="stand__page">{SHELF.place(book.page, book.last)}</span>
        {isPicking
          ? <span className="stand__pick"><Checkbox checked={isPicked} onChange={pick} label={SHELF.selectOne(titleOf(book))} size="sm" color="#0a6cff" /></span>
          : <MoreMenu label={SHELF.more(titleOf(book))} entries={entriesFor(book, tools)} open={open} onOpenChange={setOpen} />}
      </div>
    </li>
  )
}

const STEP: Record<string, (columns: number) => number> = { ArrowRight: () => 1, ArrowLeft: () => -1, ArrowDown: (columns) => columns, ArrowUp: (columns) => -columns }

function moveAlong(event: KeyboardEvent<HTMLElement>) {
  const covers = [...event.currentTarget.querySelectorAll<HTMLElement>('.cover')]
  const at = covers.indexOf(event.target as HTMLElement)
  const step = STEP[event.key]
  if (at < 0 || !step || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return
  const { top } = event.currentTarget.children[0]!.getBoundingClientRect()
  const columns = [...event.currentTarget.children].filter((stand) => stand.getBoundingClientRect().top === top).length
  const next = covers[at + step(columns)]
  if (!next) return
  event.preventDefault()
  next.focus()
}

function Finder({ filter, counts, shelves, change }: { filter: ShelfFilter; counts: Record<Group, number>; shelves: readonly ShelfName[]; change: (patch: Partial<ShelfFilter>) => void }) {
  const [open, setOpen] = useState(false)
  const groups = GROUPS.filter((group) => group === 'all' || group === filter.group || counts[group] > 0)
  return (
    <div className="finder" role="search" aria-label={SHELF.search}>
      <div className="finder__tabs">
        <GlassStrip aria-label={SHELF.groups} value={filter.group} onValueChange={(group) => change({ group })} size="md" highlightClassName="nook__pill" options={groups.map((value) => ({ value, label: <>{SHELF.group[value]}<span className="finder__n">{counts[value]}</span></> }))} />
      </div>
      <div className="finder__row" data-open={open ? 'true' : 'false'}>
        <div className="finder__field"><SearchField label={SHELF.search} name="shelf-search" value={filter.q} onChange={(q) => change({ q })} placeholder={SHELF.searchHint} /></div>
        <GlassButton size="lg" className="finder__toggle w-12 !px-0" aria-label={SHELF.filters} aria-expanded={open} onClick={() => setOpen((shown) => !shown)}><SlidersIcon /></GlassButton>
        <GlassSelect label={SHELF.groups} value={filter.group} onValueChange={(value) => value && change({ group: value as Group })} options={groups.map((value) => ({ value, label: `${SHELF.group[value]} (${counts[value]})` }))} className="finder__select finder__type" />
        {shelves.length > 0 && <GlassSelect label={SHELF.shelf} value={filter.shelf} onValueChange={(value) => change({ shelf: value ?? ANY_SHELF })} options={[{ value: ANY_SHELF, label: SHELF.anyShelf }, ...shelves.map(({ id, name }) => ({ value: id, label: name })), { value: NO_SHELF, label: SHELF.noShelf }]} className="finder__select" />}
        <GlassSelect label={SHELF.sort} value={filter.order} onValueChange={(value) => change({ order: (value ?? 'recent') as Order })} options={ORDERS.map((value) => ({ value, label: SHELF.order[value] }))} className="finder__select" />
      </div>
    </div>
  )
}

function Picked({ page, selection, move }: { page: readonly Shelved[]; selection: Selection; move: () => void }) {
  const { selected, clear, has, set } = selection
  const drop = useRef(clear)
  drop.current = clear
  useEffect(() => {
    const onKey = (event: globalThis.KeyboardEvent) => { if (event.key === 'Escape' && !event.defaultPrevented && !document.querySelector('[role="dialog"],[role="menu"]')) drop.current() }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [])
  const names = page.map(({ item }) => item)
  const gone = () => { removeBooks(selected.map((item) => item.readsAs ?? item.id)); clear() }
  return (
    <div className="file-bar">
      <Checkbox checked={names.every(({ id }) => has(id))} onChange={(on) => set(names, on)} label={SHELF.selected(selected.length)} size="sm" color="#0a6cff" />
      <div className="file-bar__actions" role="group" aria-label={SHELF.actions}>
        <MoreMenu label={SHELF.actions} entries={[{ label: SHELF.move, onSelect: move }, '-', { label: SHELF.remove, onSelect: gone, destructive: true }]} />
        <GlassButton size="md" className="more" aria-label={SHELF.clear} title={SHELF.clear} onClick={clear}><CloseIcon /></GlassButton>
      </div>
    </div>
  )
}

function Waiting() {
  return <ul className="stands" aria-busy="true" aria-label={SHELF.books}>{Array.from({ length: WAITING }, (_, k) => <li key={k} className="stand"><div className="stand__book"><span className="stand__waits sk" /></div><span className="sk stand__line" /><div className="stand__foot"><span className="sk stand__line" /></div></li>)}</ul>
}

export function ReadingPage() {
  const viewerId = useStore((s) => s.viewerId)
  const items = useStore((s) => s.items)
  const { room, trouble, failed, ready } = useReader()
  const { stock, leaving } = useShelf(viewerId)
  const [filter, setFilter] = useState<ShelfFilter>(NO_FILTER)
  const applied = useDeferredValue(filter)
  const [moving, setMoving] = useState<Moving | null>(null)
  const [arranging, setArranging] = useState(false)
  const books = useMemo(() => shelvedIn(stock, { items, viewerId }, leaving), [stock, items, viewerId, leaving])
  const shelves = stock?.shelves ?? []
  const known = applied.shelf === ANY_SHELF || applied.shelf === NO_SHELF || shelves.some(({ id }) => id === applied.shelf)
  const { counts, results } = useMemo(() => filterBooks(books, known ? applied : { ...applied, shelf: ANY_SHELF }), [books, applied, known])
  const paged = usePaged(results, JSON.stringify(applied), ON_A_PAGE)
  const selection = useSelection(useMemo(() => results.map(({ item }) => item), [results]))

  useLayoutEffect(() => {
    const root = document.documentElement
    root.dataset.reading = 'shelf'
    enterRoom()
    return () => { delete root.dataset.reading }
  }, [])
  useEffect(() => {
    const timer = window.setTimeout(startReader, WARM_MS)
    return () => clearTimeout(timer)
  }, [])
  useEffect(() => { if (ready) tellReader() }, [ready, items])

  const tools: Tools = { selection, move: setMoving }
  const [last] = books
  const lost = !stock && (failed || trouble !== null)
  const { glow } = room ?? {}
  const pick = selection.selected.length > 0
  return (
    <div className="nook" data-room="" data-theme={room?.tone ?? themeNow()}>
      {glow && <div className="nook__light" data-kind={glow.kind} style={{ '--glow': glow.color, '--from': glow.side } as CSSProperties} aria-hidden />}
      <PageHead
        title={SHELF.title}
        aside={books.length > 0 && (
          <div className="nook__tools">
            <LightMenu room={room} theme={themeNow()} />
            <MoreMenu label={SHELF.options} entries={[{ label: SHELF.shelves, onSelect: () => setArranging(true) }, { label: SHELF.selectAll, onSelect: () => selection.set(paged.items.map(({ item }) => item), true) }]} />
          </div>
        )}
      />
      {last && <Now book={last} tools={tools} />}
      {books.length > 1 && (
        <section className="rows-of-books" aria-label={SHELF.books} data-paged="">
          {pick ? <Picked page={paged.items} selection={selection} move={() => setMoving({ names: selection.selected.map((item) => item.readsAs ?? item.id), from: null })} /> : <Finder filter={filter} counts={counts} shelves={shelves} change={(patch) => setFilter((now) => ({ ...now, ...patch }))} />}
          {results.length > 0
            ? <ul className="stands" onKeyDown={moveAlong} data-picking={pick || undefined}>{paged.items.map((book) => <Stand key={book.id} book={book} tools={tools} />)}</ul>
            : <Empty title={SHELF.none} action={<GlassButton size="md" onClick={() => setFilter(({ order }) => ({ ...NO_FILTER, order }))}>{SHELF.showAll}</GlassButton>} />}
          <ListPager page={paged.page} pages={paged.pages} step={paged.step} label={SHELF.pages} />
        </section>
      )}
      {!stock && !lost && <Waiting />}
      {lost && <Empty icon={<BooksIcon className="size-6" />} title={failed ? READER.failed : SHELF.lost} action={!failed && <GlassButton size="lg" material="tinted" className={INK} onClick={startReader}>{SHELF.again}</GlassButton>} />}
      {stock && !books.length && <Empty icon={<BooksIcon className="size-6" />} title={SHELF.empty} action={<GlassButton size="lg" material="tinted" className={INK} onClick={() => navigate('/')}>{SHELF.find}</GlassButton>} />}
      {moving && <MoveDialog {...moving} shelves={shelves} onClose={() => setMoving(null)} onMoved={selection.clear} />}
      {arranging && <ShelvesDialog shelves={shelves} onClose={() => setArranging(false)} />}
    </div>
  )
}

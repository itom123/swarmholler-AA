import { useEffect, useMemo, useRef, useState, type MouseEvent, type ReactNode } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { navigate } from '@/app/router'
import { toast } from '@/app/toast'
import { NOTES } from '@/copy/notes'
import { copyWithToast } from '@/library/clipboard'
import { guardEchoes } from '@/library/echo'
import { answersOf, lanesOf, pagesOf, pageToRead, sheetOf, textOf, wordsIn, type InkPage, type NoteFormat, type NoteHit, type NotePage } from '@/library/notes'
import { notebookPath, useNotebooks } from '@/library/notebooks'
import { isRightToLeft, openAt, useCanRead } from '@/library/reader'
import { stopSharing, useNotes, type Outcome } from '@/library/useNotes'
import { bookAt, isArrival } from '@/library/user-library'
import { useStore, type Item } from '@/proto/store'
import { SearchField } from '@/ui/GlassField'
import { Hit } from '@/ui/Hit'
import { BookIcon, FileIcon, NotebookIcon, SearchEmptyIcon } from '@/ui/icons'
import { ListPager } from '@/ui/ListPager'
import { MoreMenu } from '@/ui/MoreMenu'
import { Chip, Empty, PageHead, Panel } from '@/ui/parts'
import { ReadLink } from '@/ui/ReadLink'
import { SectionHead } from '@/ui/SectionHead'
import { INK } from '@/ui/tones'
import { ScribbleIcon, TabletIcon } from './icons'
import { NotebookShelf } from './Notebooks'
import { LookDialog, ShareDialog } from './PageDialog'
import { nameOf, Passage, Sheet, type Leaf } from './parts'
import './notes.css'

const PASSAGES_ON_A_CARD = 3
const FEW_INK_PAGES = 6
const FEW_PAGES = 5
const LANE_ICON: Record<NoteFormat, typeof FileIcon> = { notebook: NotebookIcon, pdf: FileIcon, epub: TabletIcon }
const FAN: readonly Leaf[] = (['notebook', 'epub', 'pdf'] as const).map((format, k) => ({ revision: '', title: '', format, page: k + 1, sourcePage: k + 1 }))

type Opened = { leaf: Leaf; passages: readonly NoteHit[]; shares: boolean; shared: boolean }
type Open = (opened: Opened) => void

function ReadHere({ page, item }: { page: NotePage; item: Item }) {
  const at = isRightToLeft(item) ? null : pageToRead(page)
  const open = (event: MouseEvent) => {
    if (at === null || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return
    event.preventDefault()
    openAt(item, at)
  }
  return (
    <GlassButton asChild size="md" material="tinted" className={`note__read ${INK}`} icon={<BookIcon />} iconPosition="start">
      <ReadLink item={item} aria-label={NOTES.readAt(page.title, at)} {...(at !== null && { onClick: open })}>{NOTES.read}</ReadLink>
    </GlassButton>
  )
}

function PageCard({ page, words, onOpen }: { page: NotePage; words: string[]; onOpen: Open }) {
  const { title, passages, owner, ownerName, shared } = page
  const book = useStore((s) => (page.itemId ? bookAt(page.itemId, s) : null))
  const item = book && !isArrival(book) ? book : null
  const canRead = useCanRead()
  const { look, tablet } = sheetOf(page)
  const show = () => (page.notebook ? navigate(notebookPath(page.notebook, page.revision)) : onOpen({ leaf: page, passages, shares: false, shared }))
  return (
    <li className="rec note">
      <Sheet leaf={page} />
      <div className="note__head">
        <h4 className="rec__title"><button type="button" className="rec__open" data-row="" onClick={show}><Hit text={title} words={words} /><span className="visually-hidden">, {nameOf(page)}</span></button></h4>
        {(tablet !== null || look === 'added' || shared || !owner) && (
          <div className="chips">
            {look === 'added' && <Chip>{NOTES.addedPage}</Chip>}
            {tablet !== null && <Chip>{NOTES.onTablet(tablet)}</Chip>}
            {owner ? shared && <Chip tone="accent">{NOTES.shared}</Chip> : <Chip tone="accent">{NOTES.sharedBy(ownerName)}</Chip>}
          </div>
        )}
      </div>
      <div className="note__text">
        <ul className="passages">{passages.slice(0, PASSAGES_ON_A_CARD).map((hit) => <Passage key={hit.id} hit={hit} words={words} />)}</ul>
        {passages.length > PASSAGES_ON_A_CARD && <button type="button" className="note__more quiet-link" onClick={show}>{NOTES.moreHere}</button>}
      </div>
      {item && canRead(item) && <ReadHere page={page} item={item} />}
      <MoreMenu
        label={NOTES.more(title)}
        entries={[
          { label: NOTES.show, onSelect: show },
          { label: NOTES.copy, onSelect: () => void copyWithToast(textOf(passages), NOTES.copied) },
          item && { label: NOTES.details, onSelect: () => navigate(`/item/${item.id}`) },
          '-',
          owner && { label: shared ? NOTES.stop : NOTES.share, onSelect: () => onOpen({ leaf: page, passages, shares: true, shared }) },
        ]}
      />
    </li>
  )
}

function PossibleInk({ pages, onOpen }: { pages: readonly InkPage[]; onOpen: Open }) {
  const [all, setAll] = useState(false)
  const shown = all ? pages : pages.slice(0, FEW_INK_PAGES)
  return (
    <section className="lane" aria-labelledby="notes-possible">
      <SectionHead tone="index" icon={<ScribbleIcon />} title={NOTES.possible} id="notes-possible">
        {pages.length > FEW_INK_PAGES && <GlassButton size="md" aria-expanded={all} onClick={() => setAll(!all)}>{all ? NOTES.showFewer : NOTES.showAll(pages.length)}</GlassButton>}
      </SectionHead>
      <ul className="ink-pages">
        {shown.map((leaf) => (
          <li key={leaf.revision} className="ink-page">
            <Sheet leaf={leaf} possible />
            <div>
              <h4 className="rec__title"><button type="button" className="rec__open" data-row="" onClick={() => (leaf.notebook ? navigate(notebookPath(leaf.notebook, leaf.revision)) : onOpen({ leaf, passages: [], shares: false, shared: false }))}>{leaf.title}</button></h4>
              <p className="rec__by">{nameOf(leaf)}</p>
            </div>
          </li>
        ))}
      </ul>
    </section>
  )
}

function Waiting() {
  return (
    <ol className="recs" aria-hidden>
      {[0, 1, 2].map((k) => <li key={k} className="rec note"><span className="sk note__blank" /><div className="note__head"><span className="sk sk--title" /></div><div className="note__text"><span className="sk sk--by" /></div></li>)}
    </ol>
  )
}

type Notes = ReturnType<typeof useNotes>

function useOpened(notes: Notes, words: string[]): { open: Open; dialog: ReactNode } {
  const { forget } = notes
  const [opened, setOpened] = useState<Opened | null>(null)
  useEffect(() => () => setOpened(null), [])

  const close = () => setOpened(null)
  const out = () => {
    close()
    forget()
  }
  const tell = (leaf: Leaf, outcome: Outcome) => {
    const description = leaf.title
    if (outcome === 'changed') {
      notes.again()
      return void toast.error(NOTES.changed, { description })
    }
    notes.markShared(leaf.revision, outcome === 'shared')
    if (outcome === 'stopped') return void toast(NOTES.stopped, { description })
    const undo = () => stopSharing(leaf.revision).then((next) => tell(leaf, next), (failure: Error) => { toast.error(failure.message) })
    toast.success(NOTES.sharedNow, { description, action: { label: NOTES.undo, onAction: undo } })
  }
  const dialog = opened && (opened.shares
    ? <ShareDialog leaf={opened.leaf} shared={opened.shared} onOut={out} onGone={notes.again} onClose={close} onEnd={(outcome) => tell(opened.leaf, outcome)} />
    : <LookDialog leaf={opened.leaf} passages={opened.passages} words={words} onOut={out} onGone={notes.again} onClose={close} />)
  return { open: setOpened, dialog }
}

export function NotesFound({ notes }: { notes: Notes }) {
  const { answer, query, isWaiting } = notes
  const words = useMemo(() => wordsIn(query), [query])
  const pages = useMemo(() => pagesOf(answer?.hits ?? []), [answer])
  const { open, dialog } = useOpened(notes, words)
  const [all, setAll] = useState('')
  const showsAll = all === query
  const ink = answer?.possibleInk ?? []
  return (
    <div data-stale={isWaiting || undefined} aria-busy={isWaiting}>
      {pages.length > 0 && (
        <section className="lane" aria-labelledby="notes-title">
          <SectionHead tone="notes" icon={<NotebookIcon />} title={NOTES.title} id="notes-title">
            {pages.length > FEW_PAGES && <GlassButton size="md" aria-expanded={showsAll} onClick={() => setAll(showsAll ? '' : query)}>{showsAll ? NOTES.showFewer : NOTES.showAll(pages.length)}</GlassButton>}
          </SectionHead>
          <ol className="recs">{pages.slice(0, showsAll ? undefined : FEW_PAGES).map((entry) => <PageCard key={entry.revision} page={entry} words={words} onOpen={open} />)}</ol>
        </section>
      )}
      {ink.length > 0 && <PossibleInk key={query} pages={ink} onOpen={open} />}
      {dialog}
    </div>
  )
}

export function NotesPage({ shown = true }: { shown?: boolean }) {
  const notes = useNotes()
  const [visits, setVisits] = useState(0)
  useEffect(() => { if (shown) setVisits((n) => n + 1) }, [shown])
  const { notebooks = [] } = useNotebooks(`visit ${visits}`).answer ?? {}
  const { answer, query, trouble, isOn, isWaiting, page } = notes
  const words = useMemo(() => wordsIn(query), [query])
  const { open, dialog } = useOpened(notes, words)
  const lanes = useMemo(() => lanesOf(answer?.hits ?? []), [answer])
  const field = useRef<HTMLDivElement>(null)
  const wasFocused = useRef(false)
  const ink = answer?.possibleInk ?? []
  const pages = answersOf(answer?.total ?? 0)

  useEffect(guardEchoes, [])
  useEffect(() => {
    if (wasFocused.current || !window.matchMedia('(pointer: fine)').matches) return
    wasFocused.current = true
    field.current?.querySelector('input')?.focus({ preventScroll: true })
  }, [])

  return (
    <>
      <PageHead title={NOTES.title} />
      <Panel className="notes">
        <div ref={field} role="search" aria-label={NOTES.search} {...notes.composing}>
          <SearchField label={NOTES.search} name="notes-search" value={notes.typed} onChange={notes.change} placeholder={NOTES.hint} short={NOTES.search} />
        </div>
        <p className="visually-hidden" role="status">{isWaiting ? NOTES.searching : answer ? NOTES.matches(answer.total, ink.length) : ''}</p>
        {!isOn ? <Empty icon={<NotebookIcon className="size-6" />} title={NOTES.off} />
          : trouble ? <div role="alert"><Empty title={trouble.text} action={trouble.canRetry && <GlassButton size="md" onClick={notes.again}>{NOTES.again}</GlassButton>} /></div>
          : answer ? (
            <div className="notes__found" data-paged="" data-stale={isWaiting || undefined} aria-busy={isWaiting}>
              <h2 className="visually-hidden">{NOTES.results}</h2>
              {lanes.map(({ format, pages: shown }) => {
                const Icon = LANE_ICON[format]
                return (
                  <section key={format} className="lane" aria-labelledby={`notes-${format}`}>
                    <SectionHead tone="index" icon={<Icon />} title={NOTES.lane[format]} id={`notes-${format}`} count={pages === 1 ? shown.length : 0} />
                    <ol className="recs">{shown.map((entry) => <PageCard key={entry.revision} page={entry} words={words} onOpen={open} />)}</ol>
                  </section>
                )
              })}
              {!lanes.length && <Empty icon={<SearchEmptyIcon className="size-6" />} title={NOTES.none} />}
              <ListPager page={page} pages={pages} step={notes.go} label={NOTES.pages} />
              {ink.length > 0 && <PossibleInk key={query} pages={ink} onOpen={open} />}
            </div>
          ) : isWaiting ? <div className="notes__found"><Waiting /></div>
          : notebooks.length > 0 ? <NotebookShelf notebooks={notebooks} />
          : <div className="sheet-fan" aria-hidden>{FAN.map((leaf) => <Sheet key={leaf.format} leaf={leaf} />)}</div>}
      </Panel>
      {dialog}
    </>
  )
}

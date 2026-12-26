import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type Ref } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { navigate } from '@/app/router'
import { ARRIVAL } from '@/copy/arrival'
import { READER } from '@/copy/reader'
import { clothOf } from '@/library/cloth'
import { canPreview, downloadPath, offerVault, previewPath } from '@/library/file-actions'
import { byline, go, lastRead, leaveBook, READABLE, readAsText, readPath, startReader, takeCover, tellReader, tryAgain, useReader, type ReaderView } from '@/library/reader'
import { bookAt, isArrival, labelOf, readingName, type Book } from '@/library/user-library'
import { useStore } from '@/proto/store'
import { BooksIcon, ChevronRightIcon, DownloadIcon } from './icons'
import { Empty, useTitle } from './kit'
import { INK } from './tones'
import { useRetry } from './useRetry'
import './reader.css'

const EASING = 'cubic-bezier(0.22, 0.9, 0.24, 1)'
const FLIGHT: KeyframeAnimationOptions = { duration: 460, easing: EASING }
const RISE: KeyframeAnimationOptions = { duration: 340, easing: EASING }

export function Reader({ shown, id }: { shown: boolean; id: string | null }) {
  const view = useReader()
  const book = useStore((s) => (id ? bookAt(id, s) : null))
  const items = useStore((s) => s.items)
  const frame = useRef<HTMLIFrameElement>(null)
  const latest = useRef(book)
  latest.current = book
  const came = useRef<string | null>(null)
  if (book && isArrival(book)) came.current = id
  const name = book && !isArrival(book) ? readingName(book) : null
  const stage = book && isArrival(book) ? `${book.state} ${book.share}` : name
  const open = name !== null && view.open === name

  useEffect(() => {
    const { current: book } = latest
    const item = shown && book && !isArrival(book) ? book : null
    if (item && came.current === id && !READABLE.has(item.file.ext)) return navigate(`/item/${item.id}`, { replace: true })
    go({ shown, id, book })
    if (item && item.id !== id) navigate(readPath(item), { replace: true, keep: true })
  }, [shown, id, book?.id, stage])
  useEffect(() => { if (shown && view.ready) tellReader() }, [shown, view.ready, items])
  useLayoutEffect(() => {
    if (!shown) return
    startReader()
    const root = document.documentElement
    if (!root.dataset.reading) root.style.setProperty('--gutter-width', `${window.innerWidth - root.clientWidth}px`)
    root.dataset.reading = id ? 'book' : 'shelf'
    return () => { delete root.dataset.reading }
  }, [shown, id])
  useEffect(() => { if (shown && view.ready && (open || !id)) frame.current?.contentWindow?.focus() }, [shown, view.ready, open, id])

  return (
    <section className="reader" data-view={id ? 'book' : 'shelf'} data-shown={shown || undefined} data-room="" data-theme={view.tone ?? undefined} inert={!shown}>
      {view.address && <iframe ref={frame} className="reader__frame" title={READER.title} src={view.address} allow="fullscreen; clipboard-write; web-share" inert={!!id && !open} />}
      {shown && book && <Opening book={book} view={view} open={open} />}
      {shown && !id && <Shelf view={view} />}
    </section>
  )
}

function Cover({ book, className = '', ref }: { book: Book; className?: string; ref?: Ref<HTMLDivElement> }) {
  const { title, authors } = labelOf(book)
  return (
    <div ref={ref} className={`cover reader__cover ${className}`} data-kind="book" data-cloth={clothOf(book.coverHue)}>
      <span className="cover__title">{title}</span>
      {authors.length > 0 && <span className="cover__by">{byline(authors)}</span>}
    </div>
  )
}

function Shelf({ view }: { view: ReaderView }) {
  const [last] = useState(lastRead)
  useTitle(READER.shelf)
  if (!view.failed && !view.trouble && view.count !== 0) {
    return <div className="reader__arrival" data-gone={view.drawn || undefined} role="status" aria-label={READER.shelf}>{last && <Cover book={last} className="reader__cover--shelf" />}</div>
  }
  return (
    <div className="reader__note">
      <Empty
        icon={<BooksIcon className="size-6" />}
        title={view.failed ? READER.failed : view.trouble ? READER.shelfLost : READER.empty}
        action={!view.failed && <GlassButton size="lg" material="tinted" className={INK} onClick={view.trouble ? tryAgain : () => navigate('/')}>{view.trouble ? READER.again : READER.find}</GlassButton>}
      />
    </div>
  )
}

function troubleWith(book: Book, view: ReaderView): string | null {
  if (view.failed) return READER.failed
  if (!isArrival(book)) return view.trouble && READER[view.trouble]
  return book.state === 'failed' ? ARRIVAL[book.error ?? 'unavailable'] ?? READER.lost : null
}

function Opening({ book, view, open }: { book: Book; view: ReaderView; open: boolean }) {
  const { title } = labelOf(book)
  const item = isArrival(book) ? null : book
  const { retry, question } = useRetry()
  const cover = useRef<HTMLDivElement>(null)
  const fresh = useRef(!open)
  useTitle(title)

  useLayoutEffect(() => {
    const from = takeCover(book.id)
    const to = cover.current?.getBoundingClientRect()
    const rises = fresh.current
    fresh.current = false
    if (!to?.width || matchMedia('(prefers-reduced-motion: reduce)').matches) return
    if (from?.width) {
      const move = `translate(${from.left - to.left}px, ${from.top - to.top}px) scale(${from.width / to.width}, ${from.height / to.height})`
      cover.current?.animate([{ transform: move }, { transform: 'none' }], FLIGHT)
    } else if (rises) cover.current?.animate([{ opacity: 0, transform: 'scale(0.94)', transformOrigin: '50% 50%' }, { opacity: 1, transform: 'none', transformOrigin: '50% 50%' }], RISE)
  }, [book.id])

  useEffect(() => {
    if (open) return
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape' && !event.defaultPrevented) leaveBook() }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [open])

  const trouble = troubleWith(book, view)
  const { walk, of, share } = view.way
  const known = of === book.id ? share : item ? 0 : null
  return (
    <div className="reader__arrival" data-gone={open || undefined} inert={open} role="status" aria-label={trouble || READER.arriving(title)}>
      <GlassButton size="md" className="more reader__back" aria-label={READER.back} title={READER.back} onClick={() => leaveBook()}><ChevronRightIcon className="size-6 rotate-180" /></GlassButton>
      <div className="reader__book">
        <Cover ref={cover} book={book} />
        <div className="reader__status">
          {trouble ? (
            <>
              <p className="reader__trouble">{trouble}</p>
              <div className="reader__acts">
                {!view.failed && (!item || view.trouble === 'lost') && <GlassButton size="lg" material="tinted" className={INK} onClick={() => (isArrival(book) ? retry(book) : tryAgain())}>{READER.again}</GlassButton>}
                {question}
                {item && view.trouble !== 'lost' && canPreview(item) && <GlassButton asChild size="lg" material="tinted" className={INK}><a href={previewPath(item)} target="_blank" rel="noopener">{READER.open}</a></GlassButton>}
                {item && <GlassButton asChild size="lg" icon={<DownloadIcon />} iconPosition="start"><a href={downloadPath(item)} onClick={() => offerVault([item])}>{READER.download}</a></GlassButton>}
              </div>
            </>
          ) : (
            <span
              key={`${walk} ${known === null}`}
              className="reader__meter"
              role="progressbar"
              aria-label={READER.arriving(title)}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={known === null ? undefined : Math.round(known * 100)}
              data-mode={known === null ? 'indeterminate' : undefined}
              data-far={!item || undefined}
              style={{ '--p': known ?? 0 } as CSSProperties}
            />
          )}
        </div>
        {!trouble && view.making && <GlassButton size="lg" className="reader__instead" onClick={readAsText}>{READER.asText}</GlassButton>}
      </div>
    </div>
  )
}

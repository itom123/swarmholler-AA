import { useEffect, useLayoutEffect, useRef, type CSSProperties, type Ref } from 'react'
import { createPortal } from 'react-dom'
import { GlassButton } from '@/components/liquid-glass'
import { navigate } from '@/app/router'
import { ARRIVAL } from '@/copy/arrival'
import { READER } from '@/copy/reader'
import { lendVault } from '@/library/beyond'
import { placeIn } from '@/library/agent-desk'
import { leaveFullScreen } from '@/library/full-screen'
import { canPreview, downloadPath, offerVault, previewPath } from '@/library/file-actions'
import { aimAt, byline, go, leaveBook, READABLE, readAsText, readPath, startReader, stay, takeCover, tellReader, tryAgain, useReader, type ReaderView } from '@/library/reader'
import { bookAt, isArrival, labelOf, readingName, type Book } from '@/library/user-library'
import { useVault } from '@/library/useVault'
import { useStore } from '@/proto/store'
import { Cover } from './Cover'
import { ChevronRightIcon, DownloadIcon } from './icons'
import { Leaving } from './Leaving'
import { useTitle } from './kit'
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
    const place = item && placeIn(new URLSearchParams(location.search))
    if (place) aimAt(item, place)
    go({ shown, id, book })
    if (item && (place || item.id !== id)) navigate(readPath(item), { replace: true, keep: true })
  }, [shown, id, book?.id, stage])
  useEffect(() => { if (shown && view.ready) tellReader() }, [shown, view.ready, items])
  useLayoutEffect(() => {
    if (!shown) return
    startReader()
    const root = document.documentElement
    if (!root.dataset.reading) root.style.setProperty('--gutter-width', `${window.innerWidth - root.clientWidth}px`)
    root.dataset.reading = 'book'
    return () => {
      delete root.dataset.reading
      leaveFullScreen()
    }
  }, [shown])
  useEffect(() => { if (shown && view.ready && open) frame.current?.contentWindow?.focus() }, [shown, view.ready, open])

  return (
    <section className="reader" data-shown={shown || undefined} data-room="" data-theme={view.room?.tone} inert={!shown}>
      {view.address && <iframe ref={frame} className="reader__frame" title={READER.title} src={view.address} allow="fullscreen; clipboard-write; web-share" inert={!open} />}
      {shown && view.ready && <Lender />}
      {shown && book && <Opening book={book} view={view} open={open} />}
      {shown && view.leaving && createPortal(<Leaving {...view.leaving} onClose={() => { stay(); frame.current?.contentWindow?.focus() }} />, document.body)}
    </section>
  )
}

function Lender() {
  const vault = useVault()
  useEffect(() => {
    lendVault(vault)
    return () => lendVault(null)
  }, [vault])
  return null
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
  const cover = useRef<HTMLElement>(null)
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
        <Cover ref={cover} book={book} className="reader__cover" sizes="300px" eager />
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

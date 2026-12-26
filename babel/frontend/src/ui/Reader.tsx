import { useEffect, useLayoutEffect, useRef, useState, type Ref } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { A, navigate } from '@/app/router'
import { READER } from '@/copy/reader'
import { clothOf } from '@/library/cloth'
import { canPreview, downloadPath, previewPath } from '@/library/file-actions'
import { byline, go, lastRead, readAsText, startReader, takeCover, tryAgain, useReader, type ReaderView } from '@/library/reader'
import { indexed } from '@/library/user-library'
import { useStore, type Item } from '@/proto/store'
import { BooksIcon, ChevronRightIcon, DownloadIcon } from './icons'
import { Empty, useTitle } from './kit'
import { INK } from './tones'
import './reader.css'

const FLIGHT: KeyframeAnimationOptions = { duration: 460, easing: 'cubic-bezier(0.22, 0.9, 0.24, 1)' }

export function Reader({ shown, id }: { shown: boolean; id: string | null }) {
  const view = useReader()
  const item = useStore((s) => (id ? s.items.find((entry) => entry.id === id) ?? null : null))
  const frame = useRef<HTMLIFrameElement>(null)
  const latest = useRef(item)
  latest.current = item

  useEffect(() => { if (shown) startReader() }, [shown])
  useEffect(() => { go({ shown, item: latest.current }) }, [shown, id])
  useEffect(() => {
    if (!shown) return
    const root = document.documentElement
    if (!root.dataset.reading) root.style.setProperty('--gutter-width', `${window.innerWidth - root.clientWidth}px`)
    root.dataset.reading = id ? 'book' : 'shelf'
    return () => { delete root.dataset.reading }
  }, [shown, id])
  useEffect(() => { if (shown && view.ready && !view.arriving) frame.current?.contentWindow?.focus() }, [shown, view.ready, view.arriving])

  const waiting = !view.ready || view.arriving !== null || view.trouble !== null
  return (
    <section className="reader" data-view={id ? 'book' : 'shelf'} data-shown={shown || undefined} inert={!shown}>
      {view.address && <iframe ref={frame} className="reader__frame" title={READER.title} src={view.address} allow="fullscreen; clipboard-write; web-share" inert={!!id && waiting} />}
      {shown && item && <Arrival key={item.id} item={item} view={view} waiting={waiting} />}
      {shown && !id && <Shelf view={view} />}
    </section>
  )
}

function Cover({ item, className = '', ref }: { item: Item; className?: string; ref?: Ref<HTMLDivElement> }) {
  const { meta, name } = indexed(item)
  return (
    <div ref={ref} className={`cover reader__cover ${className}`} data-kind="book" data-cloth={clothOf(item.coverHue)}>
      <span className="cover__title">{name}</span>
      {meta.authors.length > 0 && <span className="cover__by">{byline(meta.authors)}</span>}
    </div>
  )
}

function Shelf({ view }: { view: ReaderView }) {
  const [last] = useState(lastRead)
  useTitle(READER.shelf)
  if (!view.failed && !view.trouble && view.count !== 0) {
    return <div className="reader__arrival" data-gone={view.drawn || undefined} role="status" aria-label={READER.shelf}>{last && <Cover item={last} className="reader__cover--shelf" />}</div>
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

function Arrival({ item, view, waiting }: { item: Item; view: ReaderView; waiting: boolean }) {
  const { name } = indexed(item)
  const cover = useRef<HTMLDivElement>(null)
  useTitle(name)

  useLayoutEffect(() => {
    const from = takeCover(item.id)
    const to = cover.current?.getBoundingClientRect()
    if (!from?.width || !to?.width || matchMedia('(prefers-reduced-motion: reduce)').matches) return
    const move = `translate(${from.left - to.left}px, ${from.top - to.top}px) scale(${from.width / to.width}, ${from.height / to.height})`
    cover.current?.animate([{ transform: move }, { transform: 'none' }], FLIGHT)
  }, [item.id])

  const trouble = view.failed ? READER.failed : view.trouble && READER[view.trouble]
  return (
    <div className="reader__arrival" data-gone={(!waiting && !trouble) || undefined} role="status" aria-label={trouble || READER.arriving(name)}>
      <GlassButton size="md" className="more reader__back" aria-label={READER.back} title={READER.back} onClick={() => window.libraryReader?.leave()}><ChevronRightIcon className="size-6 rotate-180" /></GlassButton>
      <div className="reader__book">
        <Cover ref={cover} item={item} />
        {trouble ? (
          <>
            <p className="reader__trouble">{trouble}</p>
            <div className="reader__acts">
              {view.trouble === 'lost' && <GlassButton size="lg" material="tinted" className={INK} onClick={tryAgain}>{READER.again}</GlassButton>}
              {view.trouble !== 'lost' && canPreview(item) && <GlassButton asChild size="lg" material="tinted" className={INK}><a href={previewPath(item)} target="_blank" rel="noopener">{READER.open}</a></GlassButton>}
              <GlassButton asChild size="lg" icon={<DownloadIcon />} iconPosition="start"><a href={downloadPath(item)}>{READER.download}</a></GlassButton>
            </div>
          </>
        ) : (
          <>
            <span className="reader__meter" style={{ '--p': view.share } as React.CSSProperties} role="progressbar" aria-label={READER.arriving(name)} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(view.share * 100)} />
            {view.making && <GlassButton size="lg" className="reader__instead" onClick={readAsText}>{READER.asText}</GlassButton>}
          </>
        )}
      </div>
    </div>
  )
}

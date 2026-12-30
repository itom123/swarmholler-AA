import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { canGoBack, navigate } from '@/app/router'
import { NOTEBOOK } from '@/copy/notebook'
import { notebookPath, useNotebook, type SheetPage } from '@/library/notebooks'
import { deskMoved, deskTurned, enterRoom, layDesk, themeNow, useReader } from '@/library/reader'
import { NotebookIcon, ChevronRightIcon } from '@/ui/icons'
import { Empty, useTitle } from '@/ui/kit'
import { LightPanel } from '@/ui/LightPanel'
import { cameFrom, NO_GAPS, type Gaps } from './motion'
import { Reading, type Closing } from './Reading'
import { Table } from './Table'
import './notebook.css'

export function NotebookPage({ id, revision }: { id: string; revision: string | null }) {
  const { room, lights } = useReader()
  const isDark = lights?.dark ?? false
  const [light, lamps] = [useRef<HTMLCanvasElement>(null), useRef<HTMLCanvasElement>(null)]
  const gaps = useRef<Gaps>(NO_GAPS)
  const desk = useRef<HTMLElement>(null)
  const [isLive, setLive] = useState(false)
  const [isLit, setLit] = useState(false)
  const { answer, trouble, again } = useNotebook(id)
  const [from] = useState(() => cameFrom(id))
  const pages = answer?.pages ?? []
  const at = revision === null ? -1 : pages.findIndex((page) => page.revision === revision)
  const page = pages[at]
  const closing = useRef<Closing | null>(null)
  const isLeaving = useRef(false)
  const cameFromTable = useRef(false)
  useTitle(answer?.title ?? NOTEBOOK.shelf)

  useLayoutEffect(() => {
    const root = document.documentElement
    root.style.setProperty('--gutter-width', `${window.innerWidth - root.clientWidth}px`)
    root.dataset.reading = 'book'
    enterRoom()
    return () => { delete root.dataset.reading }
  }, [])

  useEffect(() => layDesk({
    light: light.current!,
    lamps: lamps.current!,
    room: () => gaps.current,
    shown: (now, ground) => {
      desk.current?.style.setProperty('--paint', ground)
      setLive(true)
      setLit(now)
    },
  }), [])

  const beside = (next: Gaps) => {
    gaps.current = next
    deskMoved()
  }

  useEffect(() => { if (answer && revision !== null && at < 0) navigate(notebookPath(id), { replace: true, keep: true }) }, [answer, revision, at, id])

  const open = ({ revision: name }: SheetPage) => {
    cameFromTable.current = true
    navigate(notebookPath(id, name), { keep: true })
  }
  const close = async () => {
    if (isLeaving.current) return
    isLeaving.current = true
    const last = page?.revision
    await closing.current?.close()
    isLeaving.current = false
    if (cameFromTable.current && canGoBack()) history.back()
    else navigate(notebookPath(id), { replace: true, keep: true })
    cameFromTable.current = false
    requestAnimationFrame(() => document.querySelector<HTMLElement>(`.desk__table [data-revision="${last}"]`)?.focus({ preventScroll: true }))
  }
  const leave = () => (page ? void close() : canGoBack() ? history.back() : navigate('/notes', { replace: true }))

  useEffect(() => {
    if (page) return
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape' && !event.defaultPrevented && !document.querySelector('[role="menu"]')) leave() }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [page])

  return (
    <main ref={desk} className="desk" data-room="" data-theme={room?.tone ?? themeNow()} data-live={isLive || undefined} data-dark={isDark || undefined}>
      {answer && <Table key={id} pages={pages} isDark={isDark} away={page?.revision ?? null} from={from} onOpen={open} />}
      {page && <Reading pages={pages} isDark={isDark} at={at} closing={closing} onClose={() => void close()} onGaps={beside} onAt={(next) => { deskTurned(Math.sign(next - at)); navigate(notebookPath(id, pages[next]!.revision), { replace: true, keep: true }) }} />}
      <canvas ref={light} className="desk__light" data-lit={isLit || undefined} aria-hidden />
      <canvas ref={lamps} className="desk__lamps" aria-hidden />
      {trouble && !answer && <div className="desk__lost" role="alert"><Empty icon={<NotebookIcon className="size-6" />} title={trouble.isGone ? NOTEBOOK.gone : trouble.text} action={trouble.canRetry && <GlassButton size="md" onClick={again}>{NOTEBOOK.again}</GlassButton>} /></div>}
      <header className="desk__bar">
        <GlassButton size="md" className="more desk__back" aria-label={page ? NOTEBOOK.all : NOTEBOOK.back} title={page ? NOTEBOOK.all : NOTEBOOK.back} onClick={leave}><ChevronRightIcon className="size-6 rotate-180" /></GlassButton>
        <h1 className="desk__title" data-away={!!page || undefined}>{answer?.title}</h1>
        <LightPanel />
      </header>
    </main>
  )
}

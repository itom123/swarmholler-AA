import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { canGoBack, navigate } from '@/app/router'
import { NOTEBOOK } from '@/copy/notebook'
import { notebookPath, useNotebook, type SheetPage } from '@/library/notebooks'
import { enterRoom, themeNow, useReader } from '@/library/reader'
import { NotebookIcon, ChevronRightIcon } from '@/ui/icons'
import { Empty, useTitle } from '@/ui/kit'
import { LightMenu } from '@/views/reading/LightMenu'
import { cameFrom } from './motion'
import { Reading, type Closing } from './Reading'
import { Table } from './Table'
import './notebook.css'

export function NotebookPage({ id, revision }: { id: string; revision: string | null }) {
  const { room } = useReader()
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

  const { glow } = room ?? {}
  return (
    <main className="desk" data-room="" data-theme={room?.tone ?? themeNow()}>
      {glow && <div className="nook__light" data-kind={glow.kind} style={{ '--glow': glow.color, '--from': glow.side } as CSSProperties} aria-hidden />}
      {answer && <Table key={id} pages={pages} away={page?.revision ?? null} from={from} onOpen={open} />}
      {page && <Reading pages={pages} at={at} closing={closing} onClose={() => void close()} onAt={(next) => navigate(notebookPath(id, pages[next]!.revision), { replace: true, keep: true })} />}
      {trouble && !answer && <div className="desk__lost" role="alert"><Empty icon={<NotebookIcon className="size-6" />} title={trouble.isGone ? NOTEBOOK.gone : trouble.text} action={trouble.canRetry && <GlassButton size="md" onClick={again}>{NOTEBOOK.again}</GlassButton>} /></div>}
      <header className="desk__bar">
        <GlassButton size="md" className="more desk__back" aria-label={page ? NOTEBOOK.all : NOTEBOOK.back} title={page ? NOTEBOOK.all : NOTEBOOK.back} onClick={leave}><ChevronRightIcon className="size-6 rotate-180" /></GlassButton>
        <h1 className="desk__title" data-away={!!page || undefined}>{answer?.title}</h1>
        <LightMenu room={room} theme={themeNow()} />
      </header>
    </main>
  )
}

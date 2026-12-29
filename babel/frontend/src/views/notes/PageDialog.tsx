import { useEffect, useId, useRef, useState } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { GlassDialog, GlassDialogClose, GlassDialogContent, GlassDialogDescription, GlassDialogFooter, GlassDialogTitle } from '@/components/liquid-glass/glass-dialog'
import { NOTES } from '@/copy/notes'
import { isUnconfirmed, type NoteHit } from '@/library/notes'
import { sharePage, stopSharing, useWholePage, type Outcome, type Trouble } from '@/library/useNotes'
import { Empty } from '@/ui/parts'
import { nameOf, Passage, Sheet, type Leaf } from './parts'

const NO_WORDS: string[] = []
const READ_MS = 700

type Props = { leaf: Leaf; words: string[]; onOut: () => void; onGone: () => void; onClose: () => void }

function Loading() {
  return <div className="note-wait" aria-busy="true" role="status"><span className="visually-hidden">{NOTES.searching}</span><span className="sk" /><span className="sk" /><span className="sk" /></div>
}

function Text({ hits, words, unread }: { hits: readonly NoteHit[]; words: string[]; unread: string | false }) {
  return (
    <>
      {hits.length > 0 && <ul className="passages">{hits.map((hit) => <Passage key={hit.id} hit={hit} words={words} whole />)}</ul>}
      {unread && <p className="note-page__unread">{unread}</p>}
      {!hits.length && !unread && <Empty title={NOTES.nothing} />}
    </>
  )
}

function Lost({ trouble, onRetry }: { trouble: Trouble; onRetry: () => void }) {
  return <div role="alert"><Empty title={trouble.text} action={trouble.canRetry && <GlassButton size="md" onClick={onRetry}>{NOTES.again}</GlassButton>} /></div>
}

export function LookDialog({ leaf, words, passages, onOut, onGone, onClose }: Props & { passages: readonly NoteHit[] }) {
  const { whole, trouble, load } = useWholePage(leaf.revision, onOut, onGone)
  const page = useRef<HTMLDivElement>(null)
  const unconfirmed = passages.filter(isUnconfirmed)
  const unread = (whole?.unread ?? 0) - unconfirmed.length
  useEffect(() => { page.current?.querySelector('mark')?.scrollIntoView({ block: 'center' }) }, [whole])
  return (
    <GlassDialog open onOpenChange={(open: boolean) => !open && onClose()}>
      <GlassDialogContent className="note-pane">
        <div className="note-top">
          <Sheet leaf={leaf} />
          <div>
            <GlassDialogTitle>{leaf.title}</GlassDialogTitle>
            <p className="note-top__place">{nameOf(leaf)}</p>
          </div>
        </div>
        <div ref={page} className="note-page" role="region" aria-label={NOTES.whole} tabIndex={0}>
          {trouble ? <Lost trouble={trouble} onRetry={load} /> : whole ? <Text hits={[...whole.hits, ...unconfirmed]} words={words} unread={unread > 0 && NOTES.unread(unread)} /> : <Loading />}
        </div>
        <GlassDialogFooter><GlassDialogClose>{NOTES.close}</GlassDialogClose></GlassDialogFooter>
      </GlassDialogContent>
    </GlassDialog>
  )
}

export function ShareDialog({ leaf, shared, onOut, onGone, onClose, onEnd }: Omit<Props, 'words'> & { shared: boolean; onEnd: (outcome: Outcome) => void }) {
  const { whole, trouble, load } = useWholePage(leaf.revision, onOut, onGone)
  const [readTo, setReadTo] = useState<string | null>(null)
  const [problem, setProblem] = useState('')
  const page = useRef<HTMLDivElement>(null)
  const end = useRef<HTMLSpanElement>(null)
  const hasEnded = useRef(false)
  const why = useId()
  const digest = whole?.digest ?? null
  const reviewed = whole?.hits[0] ?? leaf
  const isShared = whole?.shared ?? shared
  const isGone = !!trouble?.isGone
  const canShare = !isShared && digest !== null
  const cannotShare = !isShared && (isGone || !!whole && digest === null)
  const isRead = canShare && readTo === digest
  const title = isGone ? NOTES.gone : isShared ? NOTES.sharedTitle : cannotShare ? NOTES.cannotShare : NOTES.shareTitle

  useEffect(() => {
    if (!canShare || !end.current) return
    let timer = 0
    const watch = new IntersectionObserver((entries) => {
      window.clearTimeout(timer)
      if (entries.at(-1)?.isIntersecting) timer = window.setTimeout(() => setReadTo(digest), READ_MS)
    }, { root: page.current })
    watch.observe(end.current)
    return () => {
      watch.disconnect()
      window.clearTimeout(timer)
    }
  }, [canShare, digest])

  const finish = (work: () => Promise<Outcome>) => async () => {
    if (hasEnded.current) return
    setProblem('')
    try {
      const outcome = await work()
      hasEnded.current = true
      onEnd(outcome)
    } catch (failure) {
      setProblem((failure as Error).message || NOTES.failed)
      throw failure
    }
  }

  return (
    <GlassDialog alert open onOpenChange={(open: boolean) => !open && onClose()}>
      <GlassDialogContent className="note-pane" initialFocus={() => page.current}>
        <GlassDialogTitle>{title}</GlassDialogTitle>
        {!isShared && !cannotShare && <GlassDialogDescription>{NOTES.shareText}</GlassDialogDescription>}
        <div ref={page} className="note-page" role="region" aria-label={NOTES.whole} tabIndex={0}>
          <div className="note-top">
            <Sheet leaf={reviewed} />
            <div>
              <p className="note-top__title">{reviewed.title}</p>
              <p className="note-top__place">{nameOf(reviewed)}</p>
            </div>
          </div>
          {trouble && !isGone && <Lost trouble={trouble} onRetry={load} />}
          {!trouble && (whole ? <Text hits={whole.hits} words={NO_WORDS} unread={whole.unread > 0 && (cannotShare ? NOTES.unread : NOTES.unreadStays)(whole.unread)} /> : <Loading />)}
          <span ref={end} className="note-page__end" aria-hidden />
        </div>
        {problem && <p className="fld__error" role="alert">{problem}</p>}
        {canShare && !isRead && <p id={why} className="visually-hidden">{NOTES.shareEnd}</p>}
        <GlassDialogFooter>
          <GlassDialogClose>{cannotShare ? NOTES.close : NOTES.cancel}</GlassDialogClose>
          {isShared
            ? <GlassDialogClose variant="solid" action={finish(() => stopSharing(leaf.revision))}>{NOTES.stop}</GlassDialogClose>
            : !cannotShare && !trouble && <GlassDialogClose variant="solid" disabled={!isRead} aria-describedby={canShare && !isRead ? why : undefined} action={finish(() => sharePage(leaf.revision, digest!))}>{NOTES.share}</GlassDialogClose>}
        </GlassDialogFooter>
      </GlassDialogContent>
    </GlassDialog>
  )
}

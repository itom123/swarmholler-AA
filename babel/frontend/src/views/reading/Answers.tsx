import { useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { A, navigate, useRoute } from '@/app/router'
import { toast } from '@/app/toast'
import { SHELF } from '@/copy/shelf'
import { addressOf, firstOpen, isFar, type Answer, type DeskFind, type FarFound, type OwnFound } from '@/library/agent-desk'
import { cardsOf, take } from '@/library/beyond'
import { markSeen, removeAnswer, useAnswers } from '@/library/desk'
import { shortTitle } from '@/library/door-choice'
import { byline, noteCover, openAtLine, startReader } from '@/library/reader'
import { bookAt, indexed, isArrival, type Book } from '@/library/user-library'
import { useVault } from '@/library/useVault'
import { useStore, type Arrival, type Item } from '@/proto/store'
import { ConfirmDialog } from '@/ui/ConfirmDialog'
import { Cover } from '@/ui/Cover'
import { Quote } from '@/ui/Hit'
import { ChevronRightIcon, PlusIcon } from '@/ui/icons'
import { Meter, Stamp } from '@/ui/parts'
import { MoreMenu } from '@/ui/MoreMenu'
import './answers.css'

const FEW = 3
const IN_PILE = 5
const SEEN_MS = 1200
const COVER = '(max-width: 639px) 84px, 104px'
const SCRY = 'https://scry.io'

const at = (index: number) => ({ '--at': index }) as CSSProperties
const hueOf = (text: string) => [...text].reduce((sum, letter) => (sum * 31 + letter.codePointAt(0)!) % 360, 7)

function printed({ row }: FarFound, title: string): Arrival {
  const author = typeof row.author === 'string' ? row.author : ''
  return { id: `far:${row.md5 ?? row.doi ?? title}`, found: '', state: 'offered', kind: 'book', title: shortTitle(title), authors: author ? [author] : [], coverHue: hueOf(title), share: null, error: null, jobId: null, itemId: null, createdAt: 0 }
}

function useItem(id: string): Item | null {
  const book = useStore((s) => bookAt(id, s))
  return book && !isArrival(book) ? book : null
}

function Told({ title, by, find, children }: { title: string; by: string; find: DeskFind; children?: ReactNode }) {
  return (
    <div className="find__text">
      <h3 className="find__title" dir="auto">{title}</h3>
      {by && <p className="find__by" dir="auto">{by}</p>}
      <p className="find__reason" dir="auto">{find.reason}</p>
      <Quote line={find.line} />
      {children}
    </div>
  )
}

function OwnFind({ find, index }: { find: OwnFound; index: number }) {
  const item = useItem(find.item)
  if (!item) return null
  const { meta, name } = indexed(item)
  const page = find.printed_page ?? find.page
  return (
    <li className="find" style={at(index)}>
      <A to={addressOf(find)} className="find__open" onPointerEnter={startReader} onFocus={startReader} onClick={() => noteCover(item.id)}>
        <Cover book={item} sizes={COVER} />
        <Told title={name} by={[byline(meta.authors), page && SHELF.page(page)].filter(Boolean).join(' · ')} find={find} />
      </A>
    </li>
  )
}

function FarFind({ find, index }: { find: FarFound; index: number }) {
  const vault = useVault()
  const row = useMemo(() => ({ ...find.row, line: find.line }), [find])
  const [card] = cardsOf([row], false, vault)
  const book = useMemo(() => printed(find, card.title), [find, card.title])
  const own = useItem(card.item ?? '')
  const act = () => take(row, openAtLine, false, vault)
  return (
    <li className="find find--far" style={at(index)}>
      <Cover book={own ?? book} sizes={COVER} />
      <Told title={card.title} by={[card.by, card.year].filter(Boolean).join(' · ')} find={find}>
        <div className="find__foot">
          <a className="chip chip--scry" href={SCRY} target="_blank" rel="noreferrer">Scry</a>
          {card.at === 'coming' && <Meter label={card.title} share={card.share} />}
          {card.at === 'here' && <GlassButton size="sm" onPointerEnter={startReader} onClick={act}>{SHELF.read}</GlassButton>}
          {(card.at === 'nowhere' || card.at === 'failed') && card.can && <GlassButton size="sm" icon={<PlusIcon />} iconPosition="start" onClick={act}>{SHELF.add}</GlassButton>}
        </div>
      </Told>
    </li>
  )
}

function InPile({ find }: { find: DeskFind }) {
  const item = useItem(isFar(find) ? '' : find.item)
  const book: Book | null = isFar(find) ? printed(find, String(find.row.title ?? '')) : item
  return book && <Cover book={book} sizes="40px" />
}

function AnswerRow({ answer, isOpen, onOpen, onRemove }: { answer: Answer; isOpen: boolean; onOpen: (open: boolean) => void; onRemove: () => void }) {
  const { id, question, createdAt, finds } = answer
  return (
    <article className="answer" data-open={isOpen} id={`answer-${id}`}>
      <div className="answer__head">
        <h2 className="answer__question">
          <button type="button" className="answer__ask" aria-expanded={isOpen} aria-controls={`finds-${id}`} onClick={() => onOpen(!isOpen)}>
            <span className="answer__words" dir="auto">{question}</span>
            <span className="answer__pile" aria-hidden>{finds.slice(0, IN_PILE).map((find, index) => <InPile key={index} find={find} />)}</span>
            <ChevronRightIcon />
          </button>
        </h2>
        <MoreMenu label={SHELF.more(question)} entries={[{ label: SHELF.removeAnswer, onSelect: onRemove, destructive: true }]} />
      </div>
      <div className="answer__fold" id={`finds-${id}`} inert={!isOpen}>
        <div className="answer__in">
          <p className="answer__when"><Stamp at={Date.parse(createdAt)} /></p>
          <ul className="finds">{finds.map((find, index) => (isFar(find) ? <FarFind key={index} find={find} index={index} /> : <OwnFind key={index} find={find} index={index} />))}</ul>
        </div>
      </div>
    </article>
  )
}

export function Answers({ viewerId }: { viewerId: number | null }) {
  const answers = useAnswers(viewerId)
  const asked = useRoute().query.get('answer')
  const [open, setOpen] = useState<string | null>(null)
  const [isLong, setLong] = useState(false)
  const [leaving, setLeaving] = useState<Answer | null>(null)
  const known = useRef(new Set<string>())

  useEffect(() => {
    if (!answers) return
    const fresh = answers.filter(({ id, isNew }) => isNew && !known.current.has(id))
    const next = firstOpen(asked ? answers : fresh, asked)
    for (const { id } of answers) known.current.add(id)
    if (next) setOpen(next)
    if (answers.findIndex(({ id }) => id === next) >= FEW) setLong(true)
    if (!asked) return
    navigate('/read', { replace: true, keep: true })
    if (next) requestAnimationFrame(() => document.getElementById(`answer-${next}`)?.scrollIntoView({ block: 'start', behavior: 'smooth' }))
  }, [answers, asked])

  const isSeen = !answers?.some(({ isNew }) => isNew)
  useEffect(() => {
    if (isSeen) return
    const timer = window.setTimeout(markSeen, SEEN_MS)
    return () => clearTimeout(timer)
  }, [isSeen])

  if (!answers?.length) return null
  const shown = isLong ? answers : answers.slice(0, FEW)
  const more = answers.length - shown.length
  const remove = async ({ id }: Answer) => {
    try { await removeAnswer(id) } catch { toast.error(SHELF.failed) }
  }
  return (
    <section className="answers" aria-label={SHELF.answers}>
      {shown.map((answer) => <AnswerRow key={answer.id} answer={answer} isOpen={answer.id === open} onOpen={(next) => setOpen(next ? answer.id : null)} onRemove={() => setLeaving(answer)} />)}
      {more > 0 && <button type="button" className="answers__more" aria-label={SHELF.moreAnswers(more)} onClick={() => setLong(true)}>+{more}</button>}
      {leaving && <ConfirmDialog title={SHELF.removeQuestion} text={leaving.question} confirm={SHELF.removeAnswer} onConfirm={() => remove(leaving)} onClose={() => setLeaving(null)} />}
    </section>
  )
}

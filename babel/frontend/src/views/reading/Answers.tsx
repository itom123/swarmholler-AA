import { useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { A, navigate, useRoute } from '@/app/router'
import { toast } from '@/app/toast'
import { ARRIVAL } from '@/copy/arrival'
import { SHELF } from '@/copy/shelf'
import { addressOf, firstOpen, isFar, isLink, isOnTheWay, isWork, siteOf, type Answer, type DeskFind, type FarFound, type LinkFound, type OwnFound, type WorkFound } from '@/library/agent-desk'
import { cardsOf, take } from '@/library/beyond'
import { cancelOrder, markSeen, orderWork, removeAnswer, useAnswers } from '@/library/desk'
import { shortTitle } from '@/library/door-choice'
import { byline, noteCover, openAtLine, startReader } from '@/library/reader'
import { bookAt, indexed, isArrival, webAddress, type Book } from '@/library/user-library'
import { useVault } from '@/library/useVault'
import { useStore, type Arrival, type Item } from '@/proto/store'
import { ConfirmDialog } from '@/ui/ConfirmDialog'
import { Cover } from '@/ui/Cover'
import { useKeptFocus } from '@/ui/FoundActions'
import { Quote } from '@/ui/Hit'
import { ChevronRightIcon, ExternalIcon, PlusIcon, RefreshIcon } from '@/ui/icons'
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

function printed({ row }: Pick<FarFound, 'row'>, title: string, kind: Arrival['kind'] = 'book'): Arrival {
  const author = typeof row.author === 'string' ? row.author : ''
  return { id: `far:${row.md5 ?? row.doi ?? title}`, found: '', state: 'offered', kind, title: shortTitle(title), authors: author ? [author] : [], coverHue: hueOf(title), share: null, error: null, jobId: null, itemId: null, createdAt: 0 }
}

function useItem(id: string): Item | null {
  const book = useStore((s) => bookAt(id, s))
  return book && !isArrival(book) ? book : null
}

function Told({ title, by, find, children }: { title: string; by: string; find: OwnFound | FarFound; children?: ReactNode }) {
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
  const source = webAddress(item)
  const told = source ? [byline(meta.authors) || meta.journalName || siteOf(source), meta.year] : [byline(meta.authors), page && SHELF.page(page)]
  return (
    <li className="find" style={at(index)}>
      <A to={addressOf(find)} className="find__open" onPointerEnter={startReader} onFocus={startReader} onClick={() => noteCover(item.id)}>
        <Cover book={item} sizes={COVER} />
        <Told title={name} by={told.filter(Boolean).join(' · ')} find={find} />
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

function LinkFind({ find, index }: { find: LinkFound; index: number }) {
  const { link, title, reason } = find
  const site = siteOf(link)
  const book = useMemo(() => printed({ row: { author: site } }, title, 'journal'), [site, title])
  return (
    <li className="find" style={at(index)}>
      <a className="find__open" href={link} target="_blank" rel="noopener noreferrer">
        <Cover book={book} sizes={COVER} />
        <div className="find__text">
          <h3 className="find__title" dir="auto">{title}</h3>
          <p className="find__by find__site">{site}<ExternalIcon /></p>
          <p className="find__reason" dir="auto">{reason}</p>
        </div>
      </a>
    </li>
  )
}

const sayWhy = (failure: unknown) => { toast.error((failure instanceof Error && failure.message) || SHELF.failed) }

function Ring({ share, isStill }: { share?: number; isStill: boolean }) {
  return (
    <span className="adds__ring" data-still={isStill || undefined} data-known={share !== undefined || undefined} style={{ '--share': share ?? 0 } as CSSProperties} aria-hidden>
      <svg viewBox="0 0 32 32" focusable={false}>
        <circle cx={16} cy={16} r={11.5} />
        <circle className="adds__arc" cx={16} cy={16} r={11.5} pathLength={1} />
      </svg>
    </span>
  )
}

function stageOf({ state, share, left }: WorkFound, why: string): string {
  if (why) return why
  if (state === 'waits') return SHELF.stage.waits
  if (!share) return SHELF.stage.connects
  if (share >= 1) return SHELF.stage.adds
  return left === undefined ? SHELF.share(share) : SHELF.left(left)
}

function WorkFind({ find, index }: { find: WorkFound; index: number }) {
  const { work, row, state, share, reason, isSlow } = find
  const item = useItem(find.item ?? '')
  const title = shortTitle(row.title)
  const book = useMemo(() => printed({ row }, row.title), [row])
  const box = useKeptFocus<HTMLLIElement>(state)
  const before = useRef(state)
  const [isFresh, setFresh] = useState(false)
  const why = state === 'failed' ? ARRIVAL[find.why ?? 'unavailable'] ?? ARRIVAL.unavailable : ''
  const isComing = isOnTheWay(find)
  const stage = isComing || why ? stageOf(find, why) : ''

  useEffect(() => {
    if (state === 'here' && before.current !== 'here') setFresh(true)
    before.current = state
  }, [state])

  const words = (
    <>
      <span className="adds__title" dir="auto">{title}</span>
      {row.author && <span className="find__by" dir="auto">{byline([row.author])}</span>}
      {stage ? <span className="find__by adds__stage">{stage}</span> : row.year && <span className="find__by">{row.year}</span>}
    </>
  )
  if (state === 'here') {
    return (
      <li className="adds__one" data-state={state} data-fresh={isFresh || undefined} style={at(index)} {...box}>
        <A to={`/read/${find.item}`} className="adds__open" title={reason} data-main="" onPointerEnter={startReader} onFocus={startReader} onClick={() => { if (item) noteCover(item.id) }}>
          <span className="adds__book"><Cover book={item ?? book} sizes={COVER} /></span>
          {words}
        </A>
      </li>
    )
  }
  return (
    <li className="adds__one" data-state={state} style={{ ...at(index), '--share': share ?? 0 } as CSSProperties} {...box}>
      <span className="adds__book" title={why || reason}>
        <Cover book={book} sizes={COVER} aria-hidden />
        {isComing
          ? <MoreMenu main icon={<Ring share={share || undefined} isStill={state === 'waits'} />} label={SHELF.workComes(title, stage)} entries={[{ label: SHELF.cancel, onSelect: () => void cancelOrder(work).catch(sayWhy) }]} />
          : <GlassButton key={state} className="more" data-main="" icon={why ? <RefreshIcon /> : <PlusIcon />} aria-label={why ? SHELF.addAgain(title, why) : SHELF.addWork(title)} aria-description={reason} onClick={() => void orderWork(work).catch(sayWhy)} />}
      </span>
      {words}
      {isSlow && !share && <span className="find__by">{SHELF.slow}</span>}
    </li>
  )
}

function InPile({ find }: { find: DeskFind }) {
  const item = useItem('item' in find ? find.item ?? '' : '')
  const book: Book | null = item ?? (isLink(find) ? printed({ row: { author: siteOf(find.link) } }, find.title, 'journal') : 'row' in find ? printed(find, String(find.row.title ?? '')) : null)
  return book && <Cover book={book} sizes="40px" data-pale={(isWork(find) && find.state !== 'here') || undefined} />
}

function AnswerRow({ answer, isOpen, onOpen, onRemove }: { answer: Answer; isOpen: boolean; onOpen: (open: boolean) => void; onRemove: () => void }) {
  const { id, question, createdAt, finds } = answer
  const works = finds.filter(isWork)
  const told = finds.filter((find): find is OwnFound | FarFound | LinkFound => !isWork(find))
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
          {told.length > 0 && <ul className="finds">{told.map((find, index) => (isFar(find) ? <FarFind key={index} find={find} index={index} /> : isLink(find) ? <LinkFind key={index} find={find} index={index} /> : <OwnFind key={index} find={find} index={index} />))}</ul>}
          {works.length > 0 && <ul className="adds" aria-label={SHELF.works}>{works.map((find, index) => <WorkFind key={find.work} find={find} index={told.length + index} />)}</ul>}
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

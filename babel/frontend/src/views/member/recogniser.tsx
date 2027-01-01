import { useEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import { MB, memberFill } from '@/copy/member'
import { chosen, editionPatch, grouped, isTaken, keyOf, workPatch, type Edition, type Patch, type Proof, type Recognised, type Work } from '@/library/edition-choice'
import { askEditions, askWords, mayAskFar } from '@/library/recognise'
import { useStore, type Item, type ItemMeta, type Kind } from '@/proto/store'
import { SPINNER } from '@/ui/ActionButton'
import { Thumb } from '@/ui/Cover'
import { CheckIcon, ChevronRightIcon, SearchIcon } from '@/ui/icons'
import { SourceOrb } from '@/ui/SourceOrb'
import './recogniser.css'

type Draft = { meta: ItemMeta; change: (patch: Partial<ItemMeta>) => void }
type Busy = 'editions' | 'words' | null
type Known = Extract<Recognised, { state: 'known' }>

const FEW = 4
const HUES = ['#7c5cff', '#ff3fa4']
const SCRY = 'https://scry.io'
const isBookKind = (kind: Kind) => kind !== 'journal'
const reasonOf = (failure: unknown) => (failure instanceof Error && failure.message) || MB.recognise.failed

export function useRecogniser(item: Item | null, kind: Kind, { meta, change }: Draft) {
  const [busy, setBusy] = useState<Busy>(null)
  const [known, setKnown] = useState<Known | null>(null)
  const [editions, setEditions] = useState<Edition[] | null>(null)
  const [trouble, setTrouble] = useState<string | null>(null)
  const [asked, setAsked] = useState<string | null>(null)
  const turn = useRef(0)
  const kept = useRef<{ before: Patch; last: Patch }>({ before: {}, last: {} })
  const isFar = useStore((s) => s.deepIndex?.enabled === true) && !!item && mayAskFar(item)
  const isBook = isBookKind(kind)
  const key = keyOf(meta.title, meta.authors)
  const byWords = !meta.title.trim() || !isBook || asked === key
  const values = meta as unknown as Record<string, unknown>

  useEffect(() => () => void (turn.current += 1), [])

  const put = (patch: Patch | null) => {
    const next = chosen(values, kept.current.before, kept.current.last, patch)
    kept.current = { before: next.before, last: patch ?? {} }
    change(next.patch as Partial<ItemMeta>)
  }

  const look = async () => {
    if (!item || busy) return
    const mine = (turn.current += 1)
    const isMine = () => turn.current === mine
    let { title, authors } = meta
    let isAsked = false
    setTrouble(null)
    setBusy(byWords ? 'words' : 'editions')
    if (byWords) setKnown(null)
    setEditions(null)
    kept.current = { before: {}, last: {} }
    try {
      if (byWords) {
        const found = await askWords(item)
        if (!isMine()) return
        setAsked(key)
        if (found.state !== 'known') return setTrouble(MB.recognise[found.state])
        setKnown(found)
        if (!title.trim()) {
          const patch = workPatch(found.work, isBook)
          kept.current = { before: {}, last: patch }
          change(patch as Partial<ItemMeta>)
          setAsked(keyOf(found.work.title, found.work.authors))
        }
        if (!isBook || found.work.kind !== 'book') return
        title = found.work.title
        authors = found.work.authors
        isAsked = true
        setBusy('editions')
      }
      const list = await askEditions(item, title, authors.filter(Boolean))
      if (!isMine()) return
      setEditions(list)
      if (!byWords) setAsked(key)
      if (!list.length && !isAsked) setTrouble(MB.recognise.noEdition)
    } catch (failure) {
      if (isMine()) setTrouble(reasonOf(failure))
    } finally {
      if (isMine()) setBusy(null)
    }
  }

  return { busy, known, editions, trouble, look, put, glows: byWords && isFar, byWords, isBook, values, canLook: !!item }
}

type Recogniser = ReturnType<typeof useRecogniser>

export function Loupe({ recogniser: { busy, glows, byWords, look, canLook } }: { recogniser: Recogniser }) {
  if (!canLook) return null
  const label = byWords ? MB.recognise.byWords : MB.recognise.find
  return (
    <button type="button" className="loupe" data-glows={glows || undefined} aria-busy={busy !== null || undefined} aria-label={label} title={label} onClick={(event) => { event.stopPropagation(); void look() }}>
      {glows ? <SourceOrb tone="deep" icon={SearchIcon} /> : busy ? SPINNER : <SearchIcon />}
    </button>
  )
}

function Part({ field, edition, children }: { field: Proof; edition: Edition; children: string }) {
  if (!edition.proof.includes(field)) return <span>{children}</span>
  return <mark className="hit" title={MB.recognise.printed}>{children}</mark>
}

function EditionRow({ edition, isOn, at, onPick }: { edition: Edition; isOn: boolean; at: number; onPick: () => void }) {
  const { year, publisher, isbn } = edition
  return (
    <li style={{ '--at': at } as CSSProperties}>
      <button type="button" className="edition" aria-pressed={isOn} onClick={onPick}>
        <span className="edition__year">{year !== null && <Part field="year" edition={edition}>{String(year)}</Part>}</span>
        <span className="edition__house">
          {publisher && <span><Part field="publisher" edition={edition}>{publisher}</Part></span>}
          {isbn && <span className="edition__isbn"><Part field="isbn" edition={edition}>{grouped(isbn)}</Part></span>}
        </span>
        <span className="edition__mark" aria-hidden><CheckIcon /></span>
      </button>
    </li>
  )
}

function WorkHead({ work, isOn, onPick }: { work: Work; isOn: boolean; onPick: () => void }) {
  const own = useStore((s) => (work.item ? s.items.find((candidate) => candidate.id === work.item) : undefined))
  return (
    <button type="button" className="known__work" aria-pressed={isOn} onClick={onPick}>
      {own && <span className="known__cover"><Thumb book={own} /></span>}
      <span className="known__names">
        <span className="known__title">{[work.title, work.subtitle].filter(Boolean).join(': ')}</span>
        {work.authors.length > 0 && <span className="known__by">{work.authors.join(', ')}</span>}
      </span>
      <span className="edition__mark" aria-hidden><CheckIcon /></span>
    </button>
  )
}

export function Recognition({ recogniser: { busy, known, editions, trouble, put, isBook, values } }: { recogniser: Recogniser }) {
  const [isLong, setLong] = useState(false)
  useEffect(() => setLong(false), [editions])
  const work = known?.work ?? null
  const shown = useMemo(() => (isLong ? editions : editions?.slice(0, FEW)) ?? [], [editions, isLong])
  const isOpen = busy !== null || !!known || !!editions?.length || !!trouble
  const ofWork = work && workPatch(work, isBook)
  const taken = editions?.findIndex((edition) => isTaken(values, editionPatch(edition, work, isBook))) ?? -1
  return (
    <div className="known" data-open={isOpen} aria-live="polite" aria-busy={busy !== null}>
      <div className="known__in">
        {isOpen && (
          <div className="known__panel" data-glows={busy === 'words' || undefined}>
            {busy === 'words' && HUES.map((hue, line) => <span key={hue} className="known__wait known__wait--line" style={{ '--at': line, '--hue': hue } as CSSProperties}><i className="sk" /><i className="sk" /><i className="sk" /></span>)}
            {work && ofWork && <WorkHead work={work} isOn={isTaken(values, ofWork)} onPick={() => put(isTaken(values, ofWork) ? null : ofWork)} />}
            {known?.lines.map(({ page, chapter, text }, at) => (
              <p key={text} className="known__line" style={{ '--at': at } as CSSProperties}>
                <span className="known__page" aria-label={page ? memberFill(MB.recognise.page, { number: page }) : undefined}>{page ?? (chapter ? '§' : '')}</span>
                <span>{text}</span>
              </p>
            ))}
            {busy === 'editions' && Array.from({ length: FEW - 1 }, (_, line) => <span key={line} className="known__wait" style={{ '--at': line } as CSSProperties}><i className="sk" /><i className="sk" /></span>)}
            {shown.length > 0 && (
              <ul className="known__editions" aria-label={MB.recognise.editions}>
                {shown.map((edition, at) => <EditionRow key={`${edition.year}|${edition.publisher}|${edition.isbn}`} edition={edition} at={at} isOn={at === taken} onPick={() => put(at === taken ? null : editionPatch(edition, work, isBook))} />)}
              </ul>
            )}
            {!isLong && editions && editions.length > FEW && <button type="button" className="known__more" onClick={() => setLong(true)}>{memberFill(MB.recognise.more, { number: editions.length - FEW })}<ChevronRightIcon /></button>}
            {trouble && <p className="known__none">{trouble}</p>}
            {work && !work.isNear && <a className="known__credit" href={SCRY} target="_blank" rel="noreferrer">{MB.recognise.credit}</a>}
          </div>
        )}
      </div>
    </div>
  )
}

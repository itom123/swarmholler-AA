import { useEffect, useMemo, useRef } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { addressOfCopy, bylineOf, COPIES_PAGE_SIZE, deedsOfCopy, detailsOfCopy, hasCopy, namesOfCopy, resultOfCopy, sizeOf, type CopiesGroup, type CopiesRow } from '@/library/copies'
import { fill, pad, T } from '@/library/copy'
import type { Deed, Vault } from '@/library/found'
import { LZ, MC } from '@/library/live-copy'
import { ageStamp } from '@/library/time'
import type { QueueResult } from '@/library/types'
import type { CopiesLookup } from '@/library/useManyCopies'
import { FoundActions, useRoom } from './FoundActions'
import { GlassStrip } from './GlassStrip'
import { HereChip } from './HereChip'
import { Hit, wordsOf } from './Hit'
import { AlertIcon, CopiesIcon, DownloadIcon, ExternalIcon } from './icons'
import { revealSection } from './ListPager'
import { MoreMenu } from './MoreMenu'
import { Chip } from './parts'
import { Pager } from './Results'
import { SectionHead } from './SectionHead'
import { COPIES, COPIES_SOFT, SOFT } from './tones'

type Queued = (made: QueueResult, title: string, offer?: boolean) => void
type Props = { copies: CopiesLookup; vault?: Vault; onQueued: Queued }

const GROUPS: { value: CopiesGroup; label: string }[] = [
  { value: 'books', label: MC.books },
  { value: 'gutenberg', label: MC.gutenberg },
  { value: 'articles', label: MC.articles },
]

const saying = (codes: Record<string, string>, code: string) => codes[code] ?? codes.silent
const leave = (row: CopiesRow) => { window.open(addressOfCopy(row), '_blank', 'noopener') }

export function ManyCopies({ copies, vault, onQueued }: Props) {
  const { page, loading, error, group } = copies
  const lane = useRef<HTMLElement>(null)
  const words = useMemo(() => wordsOf({ q: copies.query, title: '', author: '' }), [copies.query])
  const place = page ? `${page.group} ${page.offset}` : ''
  const shown = useRef(place)
  useEffect(() => {
    const moved = shown.current && place && shown.current !== place
    shown.current = place
    if (moved && lane.current) revealSection(lane.current)
  }, [place])
  if (!copies.started) return null
  const rows = page?.rows ?? []
  const from = page?.offset ?? 0
  const width = from + rows.length > 99 ? 3 : 2
  const empty = !loading && !error && rows.length === 0
  return (
    <section ref={lane} className={`lane${empty ? ' lane--empty' : ''}`} aria-labelledby="copies-title" aria-live="polite">
      <SectionHead tone="copies" icon={CopiesIcon} title={MC.title} id="copies-title" from={from} count={rows.length}>
        {empty && <span className="lane-head__none">{T.none}</span>}
        {page?.savedAt != null && <Chip tone="warn">{LZ.saved(ageStamp(Date.now() - page.savedAt))}</Chip>}
        <GlassStrip aria-label={MC.title} value={group} onValueChange={copies.show} size="md" options={GROUPS} className="copies-groups" />
      </SectionHead>
      {error && (
        <div className="sz-note" role="status">
          <AlertIcon className="size-4 shrink-0" /><p>{saying(MC.trouble, error)}</p>
          <GlassButton size="sm" material="tinted" className={SOFT} onClick={copies.refresh}>{T.retry}</GlassButton>
        </div>
      )}
      {loading && !page && (
        <ol className="recs recs--skeleton" aria-label={T.status.searching}>
          {[0, 1, 2].map((n) => <li className="rec rec--copies rec--skeleton" key={n}><span className="sk sk--n" /><div className="rec__body"><span className="sk sk--title" /><span className="sk sk--by" /></div></li>)}
        </ol>
      )}
      {rows.length > 0 && (
        <ol className="recs" data-paging={loading ? 'true' : 'false'} aria-busy={loading}>
          {rows.map((row, i) => <CopyCard key={row.id} row={row} n={pad(from + i + 1, width)} words={words} copies={copies} vault={vault} onQueued={onQueued} />)}
        </ol>
      )}
      {page && (from > 0 || page.next !== null) && (
        <footer className="lane__foot">
          <Pager label={fill(T.page, { p: from / COPIES_PAGE_SIZE + 1 })} ariaLabel={MC.pagesA11y} className={COPIES_SOFT} canPrev={from > 0} canNext={page.next !== null} busy={loading} onPrev={() => copies.goTo(Math.max(0, from - COPIES_PAGE_SIZE))} onNext={() => copies.goTo(page.next!)} />
        </footer>
      )}
    </section>
  )
}

function CopyCard({ row, n, words, copies, vault, onQueued }: Props & { row: CopiesRow; n: string; words: string[] }) {
  const byline = bylineOf(row, words)
  const size = sizeOf(row)
  return (
    <li className="rec rec--copies" data-source="COPIES">
      <span className="rec__n">{n}</span>
      <div className="rec__body">
        <h4 className="rec__title"><Hit text={row.title} words={words} /></h4>
        {byline && <p className="rec__by"><Hit text={byline} words={words} /></p>}
        <ul className="chips">
          {row.format && <li className="chip chip--format">{row.format}</li>}
          {row.year && <li className="chip">{row.year}</li>}
          {row.language && <li className="chip">{row.language}</li>}
          {size && <li className="chip">{size}</li>}
          <HereChip vault={vault} names={namesOfCopy(row)} details={detailsOfCopy(row)} />
          {row.isListed && <li className="chip chip--file">{LZ.localLabel.catalogue}</li>}
        </ul>
      </div>
      <div className="rec__side">
        {hasCopy(row) && (copies.status.downloads || vault?.place(namesOfCopy(row)).at === 'here')
          ? <CopyActions row={row} copies={copies} vault={vault} onQueued={onQueued} />
          : <GlassButton size="md" material="tinted" className={COPIES} icon={<ExternalIcon />} iconPosition="start" data-row="" aria-label={(row.kind === 'pg' ? MC.openText : MC.openRecord)(row.title)} onClick={() => leave(row)}>{LZ.open}</GlassButton>}
      </div>
    </li>
  )
}

function CopyActions({ row, copies, vault, onQueued }: Props & { row: CopiesRow }) {
  const room = useRoom()
  const order = copies.orders[row.id]
  const busy = order === 'busy'
  const trouble = order && !busy ? saying(MC.why, order) : undefined
  const entries = [{ label: MC.openSite, onSelect: () => leave(row) }]
  const details = vault && detailsOfCopy(row)
  const spot = vault?.place(namesOfCopy(row))
  const deeds = vault ? deedsOfCopy(row, vault) : []
  const fetchNow = () => copies.fetchNow(row, details).then((made) => { if (made) onQueued(made, row.title, deeds.includes('add') && spot?.at !== 'here') })
  if (!vault || !spot || !details) {
    return (
      <>
        {trouble && <span className="rec__reason" role="status">{trouble}</span>}
        <GlassButton size="md" material="tinted" className={COPIES} icon={busy ? <span className="spin" /> : <DownloadIcon />} iconPosition="start" disabled={busy} data-row="" onClick={() => void fetchNow()}>{trouble ? T.retry : LZ.download}</GlassButton>
        <MoreMenu label={fill(T.moreA11y, { title: row.title })} entries={entries} />
      </>
    )
  }
  const press = (deed: Deed) => {
    if (busy) return
    if (deed === 'download') return fetchNow()
    copies.mark(row)
    return vault[deed](resultOfCopy(row), details)
  }
  const again = () => press(trouble ? 'download' : spot.at === 'failed' ? spot.again : 'add')
  return <FoundActions row title={row.title} tone={COPIES} place={spot} deeds={deeds} room={room} busy={busy} trouble={trouble} entries={entries} onDeed={press} onAgain={again} onWarm={vault.warm} />
}

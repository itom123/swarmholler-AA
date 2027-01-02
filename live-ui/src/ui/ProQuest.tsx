import { useEffect, useMemo, useRef, useState } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { fill, pad, T } from '@/library/copy'
import { LZ, PQ } from '@/library/live-copy'
import { shortAuthors } from '@/library/names.ts'
import { placeOfOrder, type ProQuestGroup, type ProQuestRow } from '@/library/proquest.ts'
import { ageStamp } from '@/library/time.ts'
import type { Job, QueueResult } from '@/library/types.ts'
import type { ProQuestLookup } from '@/library/useProQuest.ts'
import { FoundActions } from './FoundActions.tsx'
import { GlassStrip } from './GlassStrip.tsx'
import { Hit, wordsOf } from './Hit.tsx'
import { AlertIcon, ExternalIcon } from './icons.tsx'
import { revealSection } from './ListPager.tsx'
import { MoreMenu } from './MoreMenu.tsx'
import { Chip } from './parts.tsx'
import { Pager } from './Results.tsx'
import { PROQUEST_ORB } from './section-look.tsx'
import { SectionHead } from './SectionHead.tsx'
import { SourceOrb } from './SourceOrb.tsx'
import { INK, SOFT } from './tones.ts'

type Queued = (made: QueueResult, title: string, offer?: boolean) => void
type Props = { lookup: ProQuestLookup; jobs: readonly Job[]; onQueued: Queued; onCancelJob: (id: string) => Promise<void> }

const GROUPS: { value: ProQuestGroup; label: string }[] = [
  { value: 'all', label: PQ.all },
  { value: 'downloadable', label: PQ.downloadable },
]
const NOWHERE = { at: 'nowhere', jobId: null } as const
const saying = (codes: Record<string, string>, code: string) => codes[code] ?? codes.silent
const quiet = () => {}
const CAPTURE = { download: PQ.capture, coming: PQ.capturing }
const leave = (to: string) => { window.open(to, '_blank', 'noopener') }
const siteEntry = ({ detail_url: to }: ProQuestRow) => (to ? [{ label: PQ.openSite, onSelect: () => leave(to) }] : [])

export function ProQuest({ lookup, ...rest }: Props) {
  const { page, loading, error, group } = lookup
  const lane = useRef<HTMLElement>(null)
  const words = useMemo(() => wordsOf({ q: lookup.query, title: '', author: '' }), [lookup.query])
  const place = page ? `${page.group} ${page.page}` : ''
  const shown = useRef(place)
  useEffect(() => {
    const moved = shown.current && place && shown.current !== place
    shown.current = place
    if (moved && lane.current) revealSection(lane.current)
  }, [place])
  if (!lookup.started) return null
  const rows = page?.rows ?? []
  const from = page ? (page.page - 1) * page.size : 0
  const width = from + rows.length > 99 ? 3 : 2
  const empty = !loading && !error && rows.length === 0
  return (
    <section ref={lane} className={`lane${empty ? ' lane--empty' : ''}`} aria-labelledby="proquest-title" aria-live="polite">
      <SectionHead {...PROQUEST_ORB} title={PQ.title} id="proquest-title" from={from} count={rows.length}>
        {empty && <span className="lane-head__none">{T.none}</span>}
        {page?.savedAt != null && <Chip tone="warn">{LZ.saved(ageStamp(Date.now() - page.savedAt))}</Chip>}
        {lookup.status.downloads && <GlassStrip aria-label={PQ.title} value={group} onValueChange={lookup.show} size="md" options={GROUPS} className="copies-groups" />}
      </SectionHead>
      {error && (
        <div className="sz-note" role="status">
          <AlertIcon className="size-4 shrink-0" /><p>{saying(PQ.trouble, error)}</p>
          <GlassButton size="sm" material="tinted" className={SOFT} onClick={lookup.refresh}>{T.retry}</GlassButton>
        </div>
      )}
      {loading && !page && (
        <ol className="recs recs--skeleton" aria-label={T.status.searching}>
          {[0, 1, 2].map((n) => <li className="rec rec--proquest rec--skeleton" key={n}><span className="sk sk--n" /><span className="sk sk--sign" /><div className="rec__body"><span className="sk sk--title" /><span className="sk sk--by" /></div></li>)}
        </ol>
      )}
      {rows.length > 0 && (
        <ol className="recs" data-paging={loading ? 'true' : 'false'} aria-busy={loading}>
          {rows.map((row, i) => <ProQuestCard key={row.doc_id} row={row} n={pad(from + i + 1, width)} words={words} lookup={lookup} {...rest} />)}
        </ol>
      )}
      {page && (page.page > 1 || page.next !== null) && (
        <footer className="lane__foot">
          <Pager label={fill(T.page, { p: page.page })} ariaLabel={PQ.pagesA11y} canPrev={page.page > 1} canNext={page.next !== null} busy={loading} onPrev={() => lookup.goTo(Math.max(1, page.page - 1))} onNext={() => lookup.goTo(page.next!)} />
        </footer>
      )}
    </section>
  )
}

function ProQuestCard({ row, n, words, ...rest }: Props & { row: ProQuestRow; n: string; words: string[] }) {
  const byline = [shortAuthors(row.author, words), row.publisher].filter(Boolean).join(' · ')
  const isFile = row.canDownload && rest.lookup.status.downloads
  return (
    <li className="rec rec--proquest" data-source="PROQUEST">
      <span className="rec__n">{n}</span>
      <span className="signpost" role="img" aria-label={PQ.sign} title={PQ.sign}><SourceOrb {...PROQUEST_ORB} /></span>
      <div className="rec__body">
        <h4 className="rec__title"><Hit text={row.title} words={words} /></h4>
        {byline && <p className="rec__by"><Hit text={byline} words={words} /></p>}
        <ul className="chips">
          {isFile && <li className="chip chip--format">{row.format}</li>}
          {row.year && <li className="chip">{row.year}</li>}
          {row.language && <li className="chip">{row.language}</li>}
          {isFile && row.size && <li className="chip">{row.size}</li>}
        </ul>
      </div>
      <div className="rec__side">
        {rest.lookup.status.downloads && (row.canDownload || row.canScrape) ? <FileActions row={row} {...rest} /> : <SiteActions row={row} />}
      </div>
    </li>
  )
}

function useOrderedJob(made: QueueResult | undefined, jobs: readonly Job[]) {
  const id = made?.job_id
  const job = jobs.find((known) => known.id === id)
  const [seen, setSeen] = useState(id)
  useEffect(() => { if (job) setSeen(job.id) }, [job])
  return { job, isOnItsWay: !!made && !made.already && !job && seen !== id }
}

function FileActions({ row, lookup, jobs, onQueued, onCancelJob }: Props & { row: ProQuestRow }) {
  const order = lookup.orders[row.doc_id]
  const { job, isOnItsWay } = useOrderedJob(lookup.made[row.doc_id], jobs)
  const busy = order === 'busy' || isOnItsWay
  const place = busy ? NOWHERE : placeOfOrder(job, PQ.why.silent, (id) => void onCancelJob(id))
  const trouble = busy ? undefined : order ? saying(PQ.why, order) : place.at === 'failed' ? place.why : undefined
  const fetchNow = () => {
    if (!busy) void lookup.fetchNow(row).then((made) => { if (made) onQueued(made, row.title, false) })
  }
  return (
    <FoundActions
      row title={row.title} tone={INK} place={place} deeds={['download']} room busy={busy} trouble={trouble}
      words={row.canDownload ? undefined : CAPTURE}
      entries={[...siteEntry(row), ...(row.canScrape && row.reader_url ? [{ label: PQ.read, onSelect: () => leave(row.reader_url) }] : [])]}
      onDeed={fetchNow} onAgain={fetchNow} onWarm={quiet}
    />
  )
}

function SiteActions({ row }: { row: ProQuestRow }) {
  const [address, word, name] = row.reader_url ? [row.reader_url, PQ.read, PQ.readBook(row.title)] : [row.detail_url, PQ.openSite]
  if (!address) return null
  return (
    <div className="found">
      <GlassButton size="md" material="tinted" className={INK} icon={<ExternalIcon />} iconPosition="start" data-row="" data-main="" aria-label={name} onClick={() => leave(address)}>{word}</GlassButton>
      {row.reader_url && row.detail_url && <MoreMenu label={fill(T.moreA11y, { title: row.title })} entries={siteEntry(row)} />}
    </div>
  )
}

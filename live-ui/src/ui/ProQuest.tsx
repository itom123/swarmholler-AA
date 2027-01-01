import { useEffect, useMemo, useRef } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { fill, pad, T } from '@/library/copy'
import { LZ, PQ } from '@/library/live-copy'
import type { ProQuestRow } from '@/library/proquest.ts'
import { ageStamp } from '@/library/time.ts'
import type { QueueResult } from '@/library/types.ts'
import type { ProQuestLookup } from '@/library/useProQuest.ts'
import { FoundActions } from './FoundActions.tsx'
import { Hit, wordsOf } from './Hit.tsx'
import { AlertIcon, ExternalIcon } from './icons.tsx'
import { revealSection } from './ListPager.tsx'
import { Chip } from './parts.tsx'
import { Pager } from './Results.tsx'
import { PROQUEST_ORB } from './section-look.tsx'
import { SectionHead } from './SectionHead.tsx'
import { SourceOrb } from './SourceOrb.tsx'
import { INK, SOFT } from './tones.ts'

type Queued = (made: QueueResult, title: string, offer?: boolean) => void
type Props = { lookup: ProQuestLookup; onQueued: Queued }

const PAGE_SIZE = 20
const NOWHERE = { at: 'nowhere', jobId: null } as const
const saying = (codes: Record<string, string>, code: string) => codes[code] ?? codes.silent
const quiet = () => {}

export function ProQuest({ lookup, onQueued }: Props) {
  const { page, loading, error } = lookup
  const lane = useRef<HTMLElement>(null)
  const words = useMemo(() => wordsOf({ q: lookup.query, title: '', author: '' }), [lookup.query])
  const place = page ? String(page.page) : ''
  const shown = useRef(place)
  useEffect(() => {
    const moved = shown.current && place && shown.current !== place
    shown.current = place
    if (moved && lane.current) revealSection(lane.current)
  }, [place])
  if (!lookup.started) return null
  const rows = page?.rows ?? []
  const from = page ? (page.page - 1) * PAGE_SIZE : 0
  const width = from + rows.length > 99 ? 3 : 2
  const empty = !loading && !error && rows.length === 0
  return (
    <section ref={lane} className={`lane${empty ? ' lane--empty' : ''}`} aria-labelledby="proquest-title" aria-live="polite">
      <SectionHead {...PROQUEST_ORB} title={PQ.title} id="proquest-title" from={from} count={rows.length}>
        {empty && <span className="lane-head__none">{T.none}</span>}
        {page?.savedAt != null && <Chip tone="warn">{LZ.saved(ageStamp(Date.now() - page.savedAt))}</Chip>}
      </SectionHead>
      {error && (
        <div className="sz-note" role="status">
          <AlertIcon className="size-4 shrink-0" /><p>{saying(PQ.trouble, error)}</p>
          <GlassButton size="sm" material="tinted" className={SOFT} onClick={lookup.refresh}>{T.retry}</GlassButton>
        </div>
      )}
      {loading && !page && (
        <ol className="recs recs--skeleton" aria-label={T.status.searching}>
          {[0, 1, 2].map((n) => <li className="rec rec--proquest rec--skeleton" key={n}><span className="sk sk--n" /><div className="rec__body"><span className="sk sk--title" /><span className="sk sk--by" /></div></li>)}
        </ol>
      )}
      {rows.length > 0 && (
        <ol className="recs" data-paging={loading ? 'true' : 'false'} aria-busy={loading}>
          {rows.map((row, i) => <ProQuestCard key={row.doc_id} row={row} n={pad(from + i + 1, width)} words={words} lookup={lookup} onQueued={onQueued} />)}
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

function ProQuestCard({ row, n, words, lookup, onQueued }: Props & { row: ProQuestRow; n: string; words: string[] }) {
  const order = lookup.orders[row.doc_id]
  const busy = order === 'busy'
  const trouble = order && !busy ? saying(PQ.why, order) : undefined
  const byline = [row.author, row.publisher].filter(Boolean).join(' · ')
  const site = row.detail_url || row.reader_url
  const leave = () => { window.open(site, '_blank', 'noopener') }
  const fetchNow = () => {
    if (!busy) void lookup.fetchNow(row).then((made) => { if (made) onQueued(made, row.title, false) })
  }
  return (
    <li className="rec rec--proquest" data-source="PROQUEST">
      <span className="rec__n">
        {n}
        <span className="signpost" role="img" aria-label={PQ.sign} title={PQ.sign}><SourceOrb {...PROQUEST_ORB} /></span>
      </span>
      <div className="rec__body">
        <h4 className="rec__title"><Hit text={row.title} words={words} /></h4>
        {byline && <p className="rec__by"><Hit text={byline} words={words} /></p>}
        <ul className="chips">
          {row.format && <li className="chip chip--format">{row.format}</li>}
          {row.year && <li className="chip">{row.year}</li>}
          {row.language && <li className="chip">{row.language}</li>}
        </ul>
      </div>
      <div className="rec__side">
        {lookup.status.downloads
          ? <FoundActions row title={row.title} tone={INK} place={NOWHERE} deeds={['download']} room busy={busy} trouble={trouble} entries={site ? [{ label: PQ.openSite, onSelect: leave }] : []} onDeed={fetchNow} onAgain={fetchNow} onWarm={quiet} />
          : site && <GlassButton size="md" material="tinted" className={INK} icon={<ExternalIcon />} iconPosition="start" data-row="" aria-label={PQ.openRecord(row.title)} onClick={leave}>{LZ.open}</GlassButton>}
      </div>
    </li>
  )
}

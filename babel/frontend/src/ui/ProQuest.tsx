import { useEffect, useRef } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { pad, T } from '@/library/copy'
import type { ProQuestRow } from '@/library/proquest.ts'
import { ageStamp } from '@/library/time.ts'
import type { QueueResult } from '@/library/types.ts'
import type { ProQuestLookup } from '@/library/useProQuest.ts'
import { AlertIcon, CopiesIcon, DownloadIcon, ExternalIcon } from './icons.tsx'
import { revealSection } from './ListPager.tsx'
import { MoreMenu } from './MoreMenu.tsx'
import { Chip } from './parts.tsx'
import { Pager } from './Results.tsx'
import { SectionHead } from './SectionHead.tsx'
import { COPIES, COPIES_SOFT, SOFT } from './tones.ts'

type Queued = (made: QueueResult, title: string, offer?: boolean) => void
type Props = { lookup: ProQuestLookup; onQueued: Queued }

const PAGE_SIZE = 20
const COPY = {
  title: 'ProQuest Ebook Central',
  pagesA11y: 'ProQuest pages',
  open: 'Open on ProQuest',
  download: 'Download from ProQuest',
  confirm: 'Download this book from ProQuest? The operator profile must be signed in.',
  busy: 'ProQuest is preparing this book.',
  disabled: 'ProQuest is switched off.',
  signed_out: 'ProQuest needs the operator to sign in.',
  network: 'ProQuest did not answer. Try again later.',
  timeout: 'ProQuest took too long. Try again later.',
  rate_limited: 'ProQuest search is temporarily limited.',
  not_found: 'Search for this ProQuest book first.',
  confirm_required: 'Confirm the download first.',
  silent: 'ProQuest could not answer this request.',
}

const why = (codes: Record<string, string>, code: string) => codes[code] ?? codes.silent

export function ProQuest({ lookup, onQueued }: Props) {
  const { page, loading, error } = lookup
  const lane = useRef<HTMLElement>(null)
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
      <SectionHead tone="copies" icon={CopiesIcon} title={COPY.title} id="proquest-title" from={from} count={rows.length}>
        {empty && <span className="lane-head__none">{T.none}</span>}
        {page?.savedAt != null && <Chip tone="warn">{'Cached ' + ageStamp(Date.now() - page.savedAt)}</Chip>}
      </SectionHead>
      {error && (
        <div className="sz-note" role="status">
          <AlertIcon className="size-4 shrink-0" /><p>{why(COPY, error)}</p>
          <GlassButton size="sm" material="tinted" className={SOFT} onClick={lookup.refresh}>{T.retry}</GlassButton>
        </div>
      )}
      {loading && !page && (
        <ol className="recs recs--skeleton" aria-label={T.status.searching}>
          {[0, 1, 2].map((n) => <li className="rec rec--copies rec--skeleton" key={n}><span className="sk sk--n" /><div className="rec__body"><span className="sk sk--title" /><span className="sk sk--by" /></div></li>)}
        </ol>
      )}
      {rows.length > 0 && (
        <ol className="recs" data-paging={loading ? 'true' : 'false'} aria-busy={loading}>
          {rows.map((row, i) => <ProQuestCard key={row.doc_id} row={row} n={pad(from + i + 1, width)} lookup={lookup} onQueued={onQueued} />)}
        </ol>
      )}
      {page && (page.page > 1 || page.next !== null) && (
        <footer className="lane__foot">
          <Pager label={`${'Page'} ${page.page}`} ariaLabel={COPY.pagesA11y} className={COPIES_SOFT} canPrev={page.page > 1} canNext={page.next !== null} busy={loading} onPrev={() => lookup.goTo(Math.max(1, page.page - 1))} onNext={() => lookup.goTo(page.next!)} />
        </footer>
      )}
    </section>
  )
}

function ProQuestCard({ row, n, lookup, onQueued }: Props & { row: ProQuestRow; n: string }) {
  const order = lookup.orders[row.doc_id]
  const busy = order === 'busy'
  const trouble = order && !busy ? why(COPY, order) : undefined
  const target = row.detail_url || row.reader_url
  const leave = () => { if (target) window.open(target, '_blank', 'noopener') }

  return (
    <li className="rec rec--copies" data-source="PROQUEST">
      <span className="rec__n">{n}</span>
      <div className="rec__body">
        <h4 className="rec__title">{row.title}</h4>
        <p className="rec__by">{[row.author, row.publisher].filter(Boolean).join(' · ')}</p>
        <ul className="chips">
          {row.format && <li className="chip chip--format">{row.format}</li>}
          {row.year && <li className="chip">{row.year}</li>}
          {row.language && <li className="chip">{row.language}</li>}
        </ul>
      </div>
      <div className="rec__side">
        {trouble && <span className="rec__reason" role="status">{trouble}</span>}
        {lookup.status.downloads
          ? <GlassButton size="md" material="tinted" className={COPIES} icon={busy ? <span className="spin" /> : <DownloadIcon />} iconPosition="start" disabled={busy} data-row="" aria-label={`${COPY.download}: ${row.title}`} onClick={() => { void lookup.fetchNow(row).then((made) => { if (made) onQueued(made, row.title, false) }) }}>{trouble ? T.retry : COPY.download}</GlassButton>
          : <GlassButton size="md" material="tinted" className={COPIES} icon={<ExternalIcon />} iconPosition="start" data-row="" aria-label={`${COPY.open}: ${row.title}`} onClick={leave}>{COPY.open}</GlassButton>}
        <MoreMenu label={`${COPY.title}: ${row.title}`} entries={[{ label: COPY.open, onSelect: leave }]} />
      </div>
    </li>
  )
}

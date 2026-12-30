import { useDeferredValue, useMemo, useState } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { GlassSelect } from '@/components/liquid-glass/glass-select'
import { AD } from '@/copy/admin'
import { filterItems, formatsOf, kindCounts, NO_FILTER, type ItemFilter, type ItemSort } from '@/library/item-filter'
import { usePaged } from '@/library/paging'
import type { Reason } from '@/library/backlog'
import { WORKER_LOOK } from '@/library/worker-state'
import { KIND_LABEL, type Item, type Kind } from '@/proto/store'
import { SearchField } from './GlassField'
import { GlassStrip } from './GlassStrip'
import { BookIcon, BooksIcon, DocumentIcon, ImageIcon, JournalIcon, MediaIcon, SlidersIcon } from './icons'
import { Empty } from './kit'

const KINDS: { value: 'all' | Kind; label: string; icon: typeof BookIcon }[] = [
  { value: 'all', label: 'All types', icon: BooksIcon },
  { value: 'book', label: KIND_LABEL.book, icon: BookIcon },
  { value: 'journal', label: 'Journal', icon: JournalIcon },
  { value: 'document', label: KIND_LABEL.document, icon: DocumentIcon },
  { value: 'media', label: KIND_LABEL.media, icon: MediaIcon },
  { value: 'image', label: KIND_LABEL.image, icon: ImageIcon },
]

const SORTS: { value: ItemSort; label: string }[] = [
  { value: 'newest', label: 'Newest first' },
  { value: 'oldest', label: 'Oldest first' },
  { value: 'title', label: 'Title A–Z' },
  { value: 'largest', label: 'Largest first' },
]

const count = (n: number) => n.toLocaleString('en-GB')

type Options = { ownerName?: (item: Item) => string; resetKey?: string; first?: (item: Item) => boolean }

export function useItemFinder(items: readonly Item[], { ownerName, resetKey = '', first }: Options = {}) {
  const [filter, setFilter] = useState<ItemFilter>(NO_FILTER)
  const applied = useDeferredValue(filter)
  const { kind } = applied
  const ofAnyKind = useMemo(() => filterItems(items, { ...applied, kind: 'all' }, ownerName), [items, applied, ownerName])
  const results = useMemo(() => {
    const ofKind = kind === 'all' ? ofAnyKind : ofAnyKind.filter((item) => item.kind === kind)
    return first ? ofKind.toSorted((a, b) => Number(first(b)) - Number(first(a))) : ofKind
  }, [ofAnyKind, kind, first])
  const counts = useMemo(() => kindCounts(ofAnyKind), [ofAnyKind])
  const formats = useMemo(() => formatsOf(items), [items])
  const paged = usePaged(results, JSON.stringify(applied) + resetKey)
  const choose = <K extends keyof ItemFilter>(key: K, value: ItemFilter[K]) => setFilter((current) => ({ ...current, [key]: value }))
  const clear = () => setFilter(({ sort }) => ({ ...NO_FILTER, sort }))
  const narrowed = (Object.keys(NO_FILTER) as (keyof ItemFilter)[]).some((key) => key !== 'sort' && filter[key] !== NO_FILTER[key])
  return { filter, results, paged, counts, formats, narrowed, choose, clear }
}

export type ItemFinderState = ReturnType<typeof useItemFinder>

type Props = { finder: ItemFinderState; label: string; visibility?: boolean; state?: boolean; reasons?: ReadonlyMap<Reason, number> }

export function ItemFinder({ finder, label, visibility = false, state = false, reasons }: Props) {
  const { filter, counts, formats, choose } = finder
  const [open, setOpen] = useState(false)
  const kinds = reasons ? KINDS.filter(({ value }) => value === 'all' || value === filter.kind || counts[value] > 0) : KINDS
  return (
    <div className="finder" role="search" aria-label={label}>
      <div className="finder__tabs">
        <GlassStrip
          aria-label="Type"
          value={filter.kind}
          onValueChange={(value) => choose('kind', value as ItemFilter['kind'])}
          size="md"
          options={kinds.map(({ value, label: text, icon: Icon }) => ({
            value,
            icon: <Icon />,
            label: <>{text}<span className="finder__n">{count(counts[value])}</span></>,
          }))}
        />
      </div>

      <div className={visibility || state || reasons ? 'finder__row finder__row--full' : 'finder__row'} data-open={open ? 'true' : 'false'}>
        <div className="finder__field"><SearchField label={label} name={label} value={filter.q} onChange={(value) => choose('q', value)} placeholder="Title, author, ISBN or file name" short="Title or author" /></div>
        <GlassButton size="lg" className="finder__toggle w-12 !px-0" aria-label="Filters" aria-expanded={open} onClick={() => setOpen((shown) => !shown)}><SlidersIcon /></GlassButton>
        <GlassSelect
          label="Type"
          value={filter.kind}
          onValueChange={(value) => value && choose('kind', value as ItemFilter['kind'])}
          options={kinds.map((kind) => ({ value: kind.value, label: `${kind.label} (${count(counts[kind.value])})` }))}
          className="finder__select finder__type"
        />
        {!reasons && <GlassSelect label="Format" value={filter.format} onValueChange={(value) => choose('format', value ?? 'all')} options={[{ value: 'all', label: 'All formats' }, ...formats.map((ext) => ({ value: ext, label: ext.toUpperCase() }))]} className="finder__select" />}
        {visibility && <GlassSelect label="Visibility" value={filter.visibility} onValueChange={(value) => choose('visibility', (value ?? 'all') as ItemFilter['visibility'])} options={[{ value: 'all', label: 'Any visibility' }, { value: 'public', label: 'Public' }, { value: 'private', label: 'Private' }]} className="finder__select" />}
        {state && <GlassSelect label="Worker state" value={filter.state} onValueChange={(value) => choose('state', (value ?? 'all') as ItemFilter['state'])} options={[{ value: 'all', label: 'Any state' }, ...Object.entries(WORKER_LOOK).map(([value, look]) => ({ value, label: look.label }))]} className="finder__select" />}
        {reasons && <GlassSelect label={AD.worker.problem} value={filter.reason} onValueChange={(value) => choose('reason', (value ?? 'all') as ItemFilter['reason'])} options={[{ value: 'all', label: AD.worker.anyReason }, ...[...reasons].map(([value, n]) => ({ value, label: `${AD.worker.reasons[value]} (${count(n)})` }))]} className="finder__select" />}
        <GlassSelect label="Sort" value={filter.sort} onValueChange={(value) => choose('sort', (value ?? 'newest') as ItemSort)} options={SORTS} className="finder__select" />
      </div>
    </div>
  )
}

export function FinderRange({ finder: { paged } }: { finder: ItemFinderState }) {
  return <p className="finder__range" role="status" aria-live="polite">{`${count(paged.from + 1)}–${count(paged.from + paged.items.length)} of ${count(paged.total)}`}</p>
}

export function NothingFound({ finder, empty }: { finder: ItemFinderState; empty: string }) {
  if (!finder.narrowed) return <Empty title={empty} />
  return <Empty title="No matches" action={<GlassButton size="md" onClick={finder.clear}>Show all</GlassButton>} />
}

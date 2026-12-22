import { useMemo, useState } from 'react'
import { Field, FieldLabel } from '@ui-sdk/react/field'
import { GlassActionButton, GlassButton, GlassTabs } from '@/components/liquid-glass'
import { GlassInput } from '@/components/liquid-glass/glass-input'
import { GlassSelect } from '@/components/liquid-glass/glass-select'
import { filterItems, formatsOf, indexItems, kindCounts, NO_FILTER, type ItemFilter, type ItemSort } from '@/library/item-filter'
import { usePaged } from '@/library/paging'
import { KIND_LABEL, type Item, type Kind, type WorkerState } from '@/proto/store'
import { BookIcon, BooksIcon, CloseIcon, DocumentIcon, ImageIcon, JournalIcon, MediaIcon, SearchIcon } from './icons'
import { SEARCHED_CLASS } from './SearchArea'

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

const STATES: Record<WorkerState, string> = {
  queued: 'Queued',
  extracting: 'Extracting',
  enriching: 'Enriching',
  succeeded: 'Succeeded',
  needs_review: 'Needs review',
  failed: 'Failed',
}

const count = (n: number) => n.toLocaleString('en-GB')
const TEXT = ['q', 'title', 'author'] as const

type Options = { ownerName?: (item: Item) => string; resetKey?: string }

export function useItemFinder(items: Item[], { ownerName, resetKey = '' }: Options = {}) {
  const [draft, setDraft] = useState<ItemFilter>(NO_FILTER)
  const [applied, setApplied] = useState<ItemFilter>(NO_FILTER)
  const index = useMemo(() => indexItems(items, ownerName), [items, ownerName])
  const results = useMemo(() => filterItems(index, applied), [index, applied])
  const paged = usePaged(results, JSON.stringify(applied) + resetKey)
  const counts = useMemo(() => kindCounts(items), [items])
  const formats = useMemo(() => formatsOf(items), [items])

  const type = (key: (typeof TEXT)[number], value: string) => {
    const next = { ...draft, [key]: value }
    setDraft(next)
    if (TEXT.every((name) => !next[name])) setApplied((current) => ({ ...current, q: '', title: '', author: '' }))
  }
  const choose = <K extends keyof ItemFilter>(key: K, value: ItemFilter[K]) => {
    setDraft((current) => ({ ...current, [key]: value }))
    setApplied((current) => ({ ...current, [key]: value }))
  }
  const submit = () => setApplied(draft)
  const clear = () => { setDraft(NO_FILTER); setApplied(NO_FILTER) }
  const narrowed = (Object.keys(NO_FILTER) as (keyof ItemFilter)[]).some((key) => key !== 'sort' && applied[key] !== NO_FILTER[key])

  return { draft, applied, results, paged, counts, formats, narrowed, type, choose, submit, clear }
}

export type ItemFinderState = ReturnType<typeof useItemFinder>

type Props = { finder: ItemFinderState; label: string; visibility?: boolean; state?: boolean }

export function ItemFinder({ finder, label, visibility = false, state = false }: Props) {
  const { draft, applied, paged, counts, formats, narrowed } = finder
  const current = KINDS.find((kind) => kind.value === draft.kind) ?? KINDS[0]
  const lit = TEXT.some((key) => applied[key]) && TEXT.every((key) => applied[key] === draft[key])
  const range = paged.total ? `Showing ${count(paged.from + 1)}–${count(paged.from + paged.items.length)} of ${count(paged.total)}` : 'No matches'
  return (
    <div className="finder">
      <div className="finder__tabs">
        <GlassTabs
          aria-label="Type"
          value={draft.kind}
          onValueChange={(value) => finder.choose('kind', value as ItemFilter['kind'])}
          size="md"
          options={KINDS.map(({ value, label: text, icon: Icon }) => ({
            value,
            icon: <Icon />,
            label: <>{text}<span className="finder__n">{count(counts[value])}</span></>,
          }))}
        />
      </div>
      <GlassSelect
        label="Type"
        value={draft.kind}
        onValueChange={(value) => value && finder.choose('kind', value as ItemFilter['kind'])}
        options={KINDS.map((kind) => ({ value: kind.value, label: `${kind.label} (${count(counts[kind.value])})` }))}
        className="finder__type"
      />

      <form role="search" aria-label={label} className="finder__form" noValidate onSubmit={(e) => e.preventDefault()}>
        <div className="bar__row">
          <Field className="bar__q relative">
            <FieldLabel className="field-tag">
              <span className="field-tag__code">{current.label}</span>
              <span className="field-tag__wide">Title, author, identifier or file name</span>
            </FieldLabel>
            <GlassInput
              size="lg"
              type="search"
              name={`${label}-q`}
              autoComplete="off"
              spellCheck={false}
              enterKeyHint="search"
              value={draft.q}
              onValueChange={(value) => finder.type('q', value)}
              onKeyDown={(e) => {
                if (e.key === 'Escape' && draft.q) {
                  e.preventDefault()
                  finder.type('q', '')
                }
              }}
              placeholder={label}
              clearable
              clearLabel="Clear"
              start={<SearchIcon />}
              className="w-full"
            />
          </Field>
          <div className="bar__go">
            <GlassActionButton
              type="submit"
              size="lg"
              resetKey={TEXT.map((key) => draft[key]).join('\u0001')}
              material={lit ? 'tinted' : 'clear'}
              className={lit ? SEARCHED_CLASS : ''}
              pendingLabel="Searching"
              successLabel="Done"
              errorLabel="Failed"
              icon={<SearchIcon />}
              onAction={() => { finder.submit(); return Promise.resolve() }}
            >
              Search
            </GlassActionButton>
          </div>
          <div className="bar__fields" data-open="true">
            <Field className="relative">
              <FieldLabel className="field-tag">Title</FieldLabel>
              <GlassInput size="lg" name={`${label}-title`} autoComplete="off" value={draft.title} onValueChange={(value) => finder.type('title', value)} placeholder="Words in the title" clearLabel="Clear" className="w-full" />
            </Field>
            <Field className="relative">
              <FieldLabel className="field-tag">Author</FieldLabel>
              <GlassInput size="lg" name={`${label}-author`} autoComplete="off" value={draft.author} onValueChange={(value) => finder.type('author', value)} placeholder="Author name" clearLabel="Clear" className="w-full" />
            </Field>
          </div>
        </div>
      </form>

      <div className="finder__selects">
        <GlassSelect label="Format" value={draft.format} onValueChange={(value) => finder.choose('format', value ?? 'all')} options={[{ value: 'all', label: 'All formats' }, ...formats.map((ext) => ({ value: ext, label: ext.toUpperCase() }))]} className="librarian-select-small" />
        {visibility && <GlassSelect label="Visibility" value={draft.visibility} onValueChange={(value) => finder.choose('visibility', (value ?? 'all') as ItemFilter['visibility'])} options={[{ value: 'all', label: 'All visibility' }, { value: 'public', label: 'Public' }, { value: 'private', label: 'Private' }]} className="librarian-select-small" />}
        {state && <GlassSelect label="Worker state" value={draft.state} onValueChange={(value) => finder.choose('state', (value ?? 'all') as ItemFilter['state'])} options={[{ value: 'all', label: 'All worker states' }, ...Object.entries(STATES).map(([value, text]) => ({ value, label: text }))]} className="librarian-select-small" />}
        <GlassSelect label="Sort" value={draft.sort} onValueChange={(value) => finder.choose('sort', (value ?? 'newest') as ItemSort)} options={SORTS} className="librarian-select-small" />
      </div>

      <div className="finder__status">
        <p className="status" data-tone={narrowed ? 'done' : ''} role="status" aria-live="polite">
          <span className="status__glyph" aria-hidden>{narrowed ? '■' : '›'}</span>
          <span className="status__text">{range}</span>
        </p>
        {narrowed && <GlassButton size="sm" icon={<CloseIcon />} iconPosition="start" onClick={finder.clear}>Clear filters</GlassButton>}
      </div>
    </div>
  )
}

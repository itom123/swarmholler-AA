import { useCallback, useMemo, useRef, useState } from 'react'
import { createLiveApi } from '@/library/live-api'
import type { SearchTerms } from '@/library/search-address'
import type { Adapter } from '@/library/types'
import { pagesOf } from '@/library/notes'
import { ownFinds } from '@/library/book-pages'
import { useBookPages } from '@/library/useBookPages'
import { useNotes } from '@/library/useNotes'
import { useRepositorySearch } from '@/library/useRepositorySearch'
import { useVault } from '@/library/useVault'
import { isEntry, isMine, searchUploads } from '@/library/user-library'
import { useStore, viewerOf } from '@/proto/store'
import { DeepGuide } from '@/ui/DeepGuide'
import { wordsOf } from '@/ui/Hit'
import { SearchScreen } from '@/ui/SearchScreen'
import { Shelf } from '@/ui/Shelf'
import { RepositoryResults } from '@/ui/RepositoryResults'
import { UploadedResults } from '@/ui/UploadedResults'
import { NotesFound } from '@/views/notes'

const ON_SHELF = 14
const liveApi = createLiveApi()

export function App({ adapter }: { adapter: Adapter }) {
  const viewerId = useStore(viewerOf)?.id
  const items = useStore((s) => s.items)
  const loaded = useStore((s) => s.loaded)
  const vault = useVault()
  const deep = useStore((s) => s.deepIndex)
  const [teaches, setTeaches] = useState(false)
  if (!teaches && deep?.enabled && !deep.taught) setTeaches(true)
  const seesRepositories = useStore((s) => !!s.beta?.includes('repositories'))
  const { matches, stale, words, onTerms } = useRepositorySearch(seesRepositories)
  const repositories = useMemo(() => (seesRepositories ? {
    count: matches?.list.length ?? 0,
    more: matches?.more ?? false,
    list: matches && <div data-stale={stale || undefined}><RepositoryResults matches={matches.list} words={words} /></div>,
    onTerms,
  } : undefined), [seesRepositories, matches, stale, words, onTerms])
  const seesNotes = useStore((s) => !!s.beta?.includes('paper'))
  const found = useNotes()
  const askNotes = useRef(found.change)
  askNotes.current = found.change
  const onNoteTerms = useCallback((terms: SearchTerms | null) => askNotes.current(terms ? terms.q || terms.title : ''), [])
  const { answer } = found
  const notes = seesNotes && found.isOn ? {
    count: answer ? pagesOf(answer.hits).length + answer.possibleInk.length : 0,
    more: !!answer && answer.total > answer.hits.length,
    list: answer && <NotesFound notes={found} />,
    onTerms: onNoteTerms,
  } : undefined
  const recent = useMemo(() => items.filter((item) => item.deletedAt === null && isEntry(item) && (item.visibility === 'public' || isMine(item, viewerId ?? null))).slice(0, ON_SHELF), [items, viewerId])
  const { finds, isLine, onTyped } = useBookPages()
  const find = useCallback((terms: SearchTerms, among?: ReadonlySet<string>) => {
    const matches = searchUploads(items, viewerId, terms).filter(({ item }) => !among || among.has(item.file.sha256))
    const inside = ownFinds(finds, items, viewerId ?? null, new Set(matches.map(({ item }) => item.id)))
    return {
      count: matches.length + inside.length,
      list: <UploadedResults matches={matches} words={wordsOf(terms)} finds={inside} isLine={isLine} />,
      files: loaded ? new Set(matches.map(({ item }) => item.file.sha256)) : undefined,
    }
  }, [items, loaded, viewerId, finds, isLine])
  return <SearchScreen adapter={adapter} liveApi={liveApi} find={find} onTyped={onTyped} shelf={recent.length > 0 && <Shelf items={recent} />} vault={vault} repositories={repositories} notes={notes} lesson={teaches && deep && <DeepGuide budget={deep} />} />
}

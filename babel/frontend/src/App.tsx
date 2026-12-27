import { useCallback, useMemo } from 'react'
import { createLiveApi } from '@/library/live-api'
import type { SearchTerms } from '@/library/search-address'
import type { Adapter } from '@/library/types'
import { useRepositorySearch } from '@/library/useRepositorySearch'
import { useVault } from '@/library/useVault'
import { isEntry, isMine, searchUploads } from '@/library/user-library'
import { useStore, viewerOf } from '@/proto/store'
import { wordsOf } from '@/ui/Hit'
import { SearchScreen } from '@/ui/SearchScreen'
import { Shelf } from '@/ui/Shelf'
import { RepositoryResults } from '@/ui/RepositoryResults'
import { UploadedResults } from '@/ui/UploadedResults'

const ON_SHELF = 14
const liveApi = createLiveApi()

export function App({ adapter }: { adapter: Adapter }) {
  const viewerId = useStore(viewerOf)?.id
  const items = useStore((s) => s.items)
  const loaded = useStore((s) => s.loaded)
  const vault = useVault()
  const seesRepositories = useStore((s) => !!s.beta?.includes('repositories'))
  const { matches, stale, words, onTerms } = useRepositorySearch(seesRepositories)
  const repositories = useMemo(() => (seesRepositories ? {
    count: matches?.list.length ?? 0,
    more: matches?.more ?? false,
    list: matches && <div data-stale={stale || undefined}><RepositoryResults matches={matches.list} words={words} /></div>,
    onTerms,
  } : undefined), [seesRepositories, matches, stale, words, onTerms])
  const recent = useMemo(() => items.filter((item) => item.deletedAt === null && isEntry(item) && (item.visibility === 'public' || isMine(item, viewerId ?? null))).slice(0, ON_SHELF), [items, viewerId])
  const find = useCallback((terms: SearchTerms, among?: ReadonlySet<string>) => {
    const matches = searchUploads(items, viewerId, terms).filter(({ item }) => !among || among.has(item.file.sha256))
    return {
      count: matches.length,
      list: <UploadedResults matches={matches} words={wordsOf(terms)} />,
      files: loaded ? new Set(matches.map(({ item }) => item.file.sha256)) : undefined,
    }
  }, [items, loaded, viewerId])
  return <SearchScreen adapter={adapter} liveApi={liveApi} find={find} shelf={recent.length > 0 && <Shelf items={recent} />} vault={vault} repositories={repositories} />
}

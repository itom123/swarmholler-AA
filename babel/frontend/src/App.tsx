import { useCallback, useMemo } from 'react'
import { createLiveApi } from '@/library/live-api'
import type { SearchTerms } from '@/library/search-address'
import type { Adapter } from '@/library/types'
import { useVault } from '@/library/useVault'
import { isEntry, searchUploads } from '@/library/user-library'
import { useStore, viewerOf } from '@/proto/store'
import { wordsOf } from '@/ui/Hit'
import { SearchScreen } from '@/ui/SearchScreen'
import { Shelf } from '@/ui/Shelf'
import { UploadedResults } from '@/ui/UploadedResults'

const ON_SHELF = 14
const liveApi = createLiveApi()

export function App({ adapter }: { adapter: Adapter }) {
  const viewerId = useStore(viewerOf)?.id
  const items = useStore((s) => s.items)
  const vault = useVault()
  const recent = useMemo(() => items.filter((item) => item.deletedAt === null && isEntry(item) && (item.visibility === 'public' || item.ownerId === viewerId)).slice(0, ON_SHELF), [items, viewerId])
  const find = useCallback((terms: SearchTerms) => {
    const matches = searchUploads(items, viewerId, terms)
    return { count: matches.length, list: <UploadedResults matches={matches} words={wordsOf(terms)} /> }
  }, [items, viewerId])
  return <SearchScreen adapter={adapter} liveApi={liveApi} find={find} shelf={recent.length > 0 && <Shelf items={recent} />} vault={vault} />
}

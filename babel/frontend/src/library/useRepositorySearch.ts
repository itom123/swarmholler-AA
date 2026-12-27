import { useEffect, useMemo, useRef, useState } from 'react'
import { send } from '@/proto/store'
import { foundIn, queryOf, searchAddress, type RepositoryMatches, type SearchAnswer } from './repositories'
import type { SearchTerms } from './search-address'

const PAUSE_MS = 120
type Known = { query: string; matches: RepositoryMatches }

export function useRepositorySearch(on: boolean): { matches: RepositoryMatches | null; stale: boolean; words: string[]; onTerms: (terms: SearchTerms | null) => void } {
  const [terms, onTerms] = useState<SearchTerms | null>(null)
  const [known, setKnown] = useState<Known | null>(null)
  const query = on && terms ? queryOf(terms) : ''
  const asked = useRef('')
  useEffect(() => {
    if (!query) { asked.current = ''; return setKnown(null) }
    if (asked.current === query) return
    let over = false
    const timer = window.setTimeout(() => {
      send(searchAddress(query), 'GET').then(
        (answer: SearchAnswer) => { if (!over) { asked.current = query; setKnown({ query, matches: foundIn(answer) }) } },
        () => { if (!over) setKnown(null) },
      )
    }, PAUSE_MS)
    return () => { over = true; window.clearTimeout(timer) }
  }, [query])
  const words = useMemo(() => (known?.query ?? '').toLowerCase().split(' ').filter(Boolean), [known?.query])
  return { matches: query ? known?.matches ?? null : null, stale: !!known && known.query !== query, words, onTerms }
}

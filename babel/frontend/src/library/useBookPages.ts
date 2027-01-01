import { useEffect, useState } from 'react'
import { send } from '@/proto/store'
import { pagesAddress, questionOf, type PageAnswer } from './book-pages'
import type { SearchTerms } from './search-address'

const PAUSE_MS = 250
const NOTHING: PageAnswer = { finds: [], isLine: false }

export function useBookPages(): PageAnswer & { onTyped: (terms: SearchTerms | null) => void } {
  const [terms, onTyped] = useState<SearchTerms | null>(null)
  const [answer, setAnswer] = useState(NOTHING)
  const query = terms ? questionOf(terms) : ''
  useEffect(() => {
    if (!query) return setAnswer(NOTHING)
    let over = false
    const tell = (next: PageAnswer) => { if (!over) setAnswer(next) }
    const timer = window.setTimeout(() => { send(pagesAddress(query), 'GET').then(tell, () => tell(NOTHING)) }, PAUSE_MS)
    return () => { over = true; window.clearTimeout(timer) }
  }, [query])
  return { ...(query ? answer : NOTHING), onTyped }
}

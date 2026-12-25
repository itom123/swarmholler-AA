export type SearchTerms = { source: string; q: string; title: string; author: string }

export const DEFAULT_SOURCE = 'D0'

export function addressOf({ source, q, title, author }: SearchTerms): string {
  const query = new URLSearchParams()
  if (q) query.set('q', q)
  if (title) query.set('title', title)
  if (author) query.set('author', author)
  if (source !== DEFAULT_SOURCE && query.size) query.set('in', source)
  return query.size ? `/?${query}` : '/'
}

export function termsOf(query: URLSearchParams): SearchTerms {
  const read = (key: string) => (query.get(key) ?? '').replace(/\s+/g, ' ').trim()
  return { source: read('in') || DEFAULT_SOURCE, q: read('q'), title: read('title'), author: read('author') }
}

export const hasTerms = ({ q, title, author }: SearchTerms) => !!(q || title || author)

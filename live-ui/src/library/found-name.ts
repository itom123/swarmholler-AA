export type FoundResult =
  | { mode: 'zlive'; id: string }
  | { mode: 'file'; md5: string; id: string }
  | { mode: 'open'; doi: string }
  | { mode: 'scimag'; doi: string; md5: string }
  | { mode: 'manycopies'; kind: 'book' | 'article'; key: string }

export type FoundDetails = {
  title: string
  authors: readonly string[]
  year?: number | null
  publisher?: string
  journal?: string
  isbn?: string
  language?: string
  doi?: string
  size?: number | null
  kind: 'book' | 'journal'
}

const plainDoi = (doi: string) => doi.trim().toLowerCase().replace(/^(?:doi:\s*|https?:\/\/(?:dx\.)?doi\.org\/)/, '')

export function foundAs(result: FoundResult): string {
  if (result.mode === 'zlive') return `zlive:${result.id}`
  if (result.mode === 'manycopies') return `manycopies:${result.kind}:${result.key}`
  return result.mode === 'open' ? `doi:${plainDoi(result.doi)}` : `md5:${result.md5.trim().toLowerCase()}`
}

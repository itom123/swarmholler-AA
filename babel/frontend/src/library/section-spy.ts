export type SectionId = 'sec-library' | 'sec-zlib' | 'sec-index'

export function currentSection(tops: readonly { id: SectionId; top: number }[], line: number, atEnd = false): SectionId | null {
  if (!tops.length) return null
  if (atEnd) return tops[tops.length - 1].id
  let current = tops[0].id
  for (const entry of tops) if (entry.top <= line) current = entry.id
  return current
}

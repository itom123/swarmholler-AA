import type { Item } from '@/proto/store'

export type Why = 'title' | 'no_text' | 'format' | 'file' | 'service' | 'pages' | 'missing'
export type MissingField = 'authors' | 'year' | 'publisher' | 'journalName'
export type Attention = { why: Why; missing: MissingField[] }
export type Reason = Exclude<Why, 'missing'> | MissingField

export const REASONS: readonly Reason[] = ['title', 'file', 'format', 'no_text', 'pages', 'service', 'authors', 'year', 'publisher', 'journalName']

const RETRY_HELPS: readonly Why[] = ['file', 'service']

export const reasonsOf = ({ attention }: Item): readonly Reason[] => (!attention ? [] : attention.why === 'missing' ? attention.missing : [attention.why])
export const isStuck = ({ attention }: Item) => !!attention && attention.why !== 'missing'
export const needsPerson = (item: Item) => isStuck(item) && item.attention?.why !== 'service'
export const retryHelps = ({ attention }: Item) => !!attention && RETRY_HELPS.includes(attention.why)

export function countReasons(items: readonly Item[]): Map<Reason, number> {
  const counts = new Map<Reason, number>()
  for (const item of items) for (const reason of reasonsOf(item)) counts.set(reason, (counts.get(reason) ?? 0) + 1)
  return new Map(REASONS.filter((reason) => counts.has(reason)).map((reason) => [reason, counts.get(reason)!]))
}

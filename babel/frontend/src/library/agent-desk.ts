import type { ArrivalError } from '@/proto/store'
import type { FoundLine } from './types'

export type DeskLine = FoundLine & { seek?: string }
export type OwnFound = { item: string; page?: number; printed_page?: number; chapter?: number; line: DeskLine; reason: string }
export type FarFound = { row: Record<string, unknown>; line: DeskLine; reason: string }
export type WorkState = 'ready' | 'waits' | 'coming' | 'failed' | 'here'
export type OrderTold = { state?: WorkState; share?: number; left?: number; why?: ArrivalError; item?: string }
export type WorkFound = { work: string; reason: string; isSlow?: boolean; row: { title: string; author: string; year: string; lang?: string } } & OrderTold & { state: WorkState }
export type LinkFound = { link: string; title: string; reason: string }
export type Leave = { mayLookBeyond: boolean; mayOrder: boolean }
export type DeskFind = OwnFound | FarFound | WorkFound | LinkFound
export type Answer = { id: string; question: string; createdAt: string; isNew: boolean; finds: DeskFind[] }
export type Agent = { id: string; name: string; client: string | null; createdAt: string; lastUsedAt: string | null } & Leave
export type AgentApp = 'claude' | 'code' | 'other'
export type Place = { page?: number; line: string }

export const APPS: readonly AgentApp[] = ['claude', 'code', 'other']
export const HIDDEN_KEY = `ba_${'•'.repeat(12)}`
export const CONNECTORS = 'https://claude.ai/customize/connectors'
const LONGEST_LINE = 400

const CLIENTS: Record<string, string> = { 'claude-code': 'Claude Code', 'claude-ai': 'Claude', 'codex-mcp-client': 'Codex', 'cursor-vscode': 'Cursor', 'visual studio code': 'VS Code' }

export function agentName({ name, client }: Pick<Agent, 'name' | 'client'>): string {
  const told = (client ?? '').replace(/\s*\(via [^)]*\)\s*$/i, '').trim()
  return CLIENTS[told.toLowerCase()] ?? (told || name)
}

export const isWork = (find: DeskFind): find is WorkFound => 'work' in find
export const isFar = (find: DeskFind): find is FarFound => 'row' in find && !isWork(find)
export const isLink = (find: DeskFind): find is LinkFound => 'link' in find
export const siteOf = (address: string): string => (URL.canParse(address) ? new URL(address).hostname.replace(/^www\./, '') : '')
export const isOnTheWay = ({ state }: WorkFound) => state === 'waits' || state === 'coming'

export function withOrders(answers: readonly Answer[], orders: Readonly<Record<string, OrderTold>>): readonly Answer[] {
  const told = (find: DeskFind): DeskFind => {
    const order = isWork(find) ? orders[find.work] : undefined
    if (!isWork(find) || !order) return find
    const { share: _, left: __, why: ___, item: ____, ...work } = find
    return { ...work, state: 'ready', ...order }
  }
  return answers.map((answer) => (answer.finds.some((find) => isWork(find) && find.work in orders) ? { ...answer, finds: answer.finds.map(told) } : answer))
}
export const serverAt = (origin: string) => `${origin}/api/v2/mcp`

export function setupFor(app: AgentApp, origin: string, key: string): string {
  const server = serverAt(origin)
  if (app === 'code') return `claude mcp add --scope user --transport http library ${server} --header "Authorization: Bearer ${key}"`
  return key
}

export function placeIn(query: URLSearchParams): Place | null {
  const line = (query.get('line') ?? '').slice(0, LONGEST_LINE).trim()
  const page = Number(query.get('page'))
  const isPage = Number.isInteger(page) && page > 0
  return line || isPage ? { line, ...(isPage && { page }) } : null
}

export function addressOf({ item, page, line: { seek = '' } }: OwnFound): string {
  const query = new URLSearchParams({ ...(page && { page: String(page) }), ...(seek && { line: seek }) })
  return `/read/${item}${query.size ? `?${query}` : ''}`
}

export function firstOpen(answers: readonly Answer[], asked: string | null): string | null {
  return answers.find(({ id }) => id === asked)?.id ?? answers.find(({ isNew }) => isNew)?.id ?? null
}

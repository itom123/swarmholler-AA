import type { FoundLine } from './types'

export type DeskLine = FoundLine & { seek?: string }
export type OwnFound = { item: string; page?: number; printed_page?: number; chapter?: number; line: DeskLine; reason: string }
export type FarFound = { row: Record<string, unknown>; line: DeskLine; reason: string }
export type DeskFind = OwnFound | FarFound
export type Answer = { id: string; question: string; createdAt: string; isNew: boolean; finds: DeskFind[] }
export type Agent = { id: string; name: string; client: string | null; mayLookBeyond: boolean; createdAt: string; lastUsedAt: string | null }
export type AgentApp = 'code' | 'desktop' | 'other'
export type Place = { page?: number; line: string }

export const APPS: readonly AgentApp[] = ['code', 'desktop', 'other']
export const HIDDEN_KEY = `ba_${'•'.repeat(12)}`
const LONGEST_LINE = 400

const CLIENTS: Record<string, string> = { 'claude-code': 'Claude Code', 'claude-ai': 'Claude', 'codex-mcp-client': 'Codex', 'cursor-vscode': 'Cursor', 'visual studio code': 'VS Code' }

export function agentName({ name, client }: Pick<Agent, 'name' | 'client'>): string {
  const told = (client ?? '').replace(/\s*\(via [^)]*\)\s*$/i, '').trim()
  return CLIENTS[told.toLowerCase()] ?? (told || name)
}

export const isFar = (find: DeskFind): find is FarFound => 'row' in find
export const serverAt = (origin: string) => `${origin}/api/v2/mcp`

export function setupFor(app: AgentApp, origin: string, key: string): string {
  const server = serverAt(origin)
  if (app === 'code') return `claude mcp add --scope user --transport http library ${server} --header "Authorization: Bearer ${key}"`
  if (app === 'other') return key
  const args = ['-y', 'mcp-remote', server, '--header', 'Authorization:${LIBRARY_KEY}'].map((part) => JSON.stringify(part)).join(', ')
  return `{
  "mcpServers": {
    "library": {
      "command": "npx",
      "args": [${args}],
      "env": { "LIBRARY_KEY": ${JSON.stringify(`Bearer ${key}`)} }
    }
  }
}`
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

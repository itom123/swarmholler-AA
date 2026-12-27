export type BranchRule = 'main' | 'all' | 'chosen'
export type ReleaseRule = 'none' | 'latest' | 'all'
export type KeepDays = 0 | 90 | 365

export type Repository = {
  id: number
  owner: string
  name: string
  description: string
  private: boolean
  fork: boolean
  archived: boolean
  defaultBranch: string
  onGithub: 'yes' | 'gone' | 'moved'
  wanted: boolean
  state: 'waiting' | 'copying' | 'ready' | 'failed'
  share: number
  error: string | null
  late: boolean
  pushedAt: number
  copiedAt: number | null
  changedAt: number | null
  checkedAt: number | null
  repairedAt: number | null
  size: number
  branchRule: BranchRule | null
  branchRuleNow: BranchRule
  releaseRule: ReleaseRule | null
  releaseRuleNow: ReleaseRule
  branches: number
  branchesKnown: number
  issues: number
  pulls: number
  releases: number
  submodules: number
  largeFiles: boolean
  extrasError: string | null
  removing: boolean
  folder: string
  github: string
}

export type Keeper = { online: boolean; trouble: string | null; troubleSince: number | null; free: number | null; root: string; comparedAt: number | null }
export type Choices = { newRepositories: boolean; branches: 'main' | 'all'; releases: ReleaseRule; keepDays: KeepDays }
export type Overview = { cursor: string; keeper: Keeper; choices: Choices; repositories: Repository[] }
export type Branch = { name: string; tip: string | null; chosen: boolean; onGithub: boolean; subject: string; author: string; committedAt: number | null }
export type KeptVersion = { branch: string; commit: string; subject: string; author: string; committedAt: number | null; keptAt: number; reason: 'replaced' | 'deleted' | 'left' }
export type Detail = { cursor: string; repository: Repository; branches: Branch[]; kept: KeptVersion[] }
export type Entry = { name: string; kind: 'folder' | 'file' | 'link' | 'module'; size: number | null }
export type Look = { kind: 'folder'; entries: Entry[] } | { kind: 'file'; size: number; text: string | null; tooLarge: boolean }
export type Commit = { commit: string; committedAt: number; author: string; subject: string }
export type History = { commits: Commit[]; more: boolean }

export const LIST = '/admin/repositories'
export const API = '/api/v2/repositories'
export type View = 'files' | 'history' | 'backup'
export type Spot = { view?: View; branch?: string; at?: string; path?: string; line?: number }

export function spotOf(query: URLSearchParams): Required<Pick<Spot, 'view'>> & Spot {
  const view = query.get('view')
  const line = Number(query.get('line'))
  return {
    view: view === 'history' || view === 'backup' ? view : 'files',
    branch: query.get('branch') ?? undefined,
    at: query.get('at') ?? undefined,
    path: query.get('path') || undefined,
    line: Number.isInteger(line) && line > 0 ? line : undefined,
  }
}

export function repositoryAddress(id: number, { view = 'files', branch, at, path, line }: Spot = {}): string {
  const query = new URLSearchParams()
  if (view !== 'files') query.set('view', view)
  if (at) query.set('at', at)
  else if (branch) query.set('branch', branch)
  if (path) query.set('path', path)
  if (path && line) query.set('line', String(line))
  const text = query.toString().replaceAll('%2F', '/')
  return `${LIST}/${id}${text && `?${text}`}`
}

export function crumbsOf(path: string | undefined): { name: string; path: string }[] {
  const parts = path ? path.split('/') : []
  return parts.map((name, index) => ({ name, path: parts.slice(0, index + 1).join('/') }))
}

export function apiAddress(id: number, what: 'look' | 'raw' | 'archive' | 'bundle' | 'history', query: Record<string, string | number | undefined> = {}): string {
  const given = Object.entries(query).filter((entry): entry is [string, string | number] => entry[1] !== undefined).map(([name, value]) => [name, String(value)])
  return `${API}/${id}/${what}${given.length ? `?${new URLSearchParams(given)}` : ''}`
}

export function githubAddress(repository: Repository, commit: string, path?: string, isFolder = false): string {
  if (!path) return `${repository.github}/tree/${commit}`
  return `${repository.github}/${isFolder ? 'tree' : 'blob'}/${commit}/${path.split('/').map(encodeURIComponent).join('/')}`
}

export type Condition = 'removing' | 'gone' | 'moved' | 'late' | 'retrying' | 'copying' | 'waiting' | 'off' | 'ready'

export function conditionOf(repository: Repository): Condition {
  if (repository.removing) return 'removing'
  if (repository.onGithub !== 'yes') return repository.onGithub
  if (!repository.wanted) return 'off'
  if (repository.late) return 'late'
  if (repository.state === 'failed') return 'retrying'
  if (repository.state === 'copying') return 'copying'
  return repository.copiedAt === null ? 'waiting' : 'ready'
}

export const isMoving = (repository: Repository) => ['removing', 'copying', 'waiting', 'retrying'].includes(conditionOf(repository))

export function totalsOf(repositories: readonly Repository[]) {
  const wanted = repositories.filter((entry) => entry.wanted && entry.onGithub === 'yes')
  return {
    wanted: wanted.length,
    safe: wanted.filter((entry) => entry.copiedAt !== null).length,
    size: repositories.reduce((sum, entry) => sum + entry.size, 0),
    changedAt: repositories.reduce((newest, entry) => Math.max(newest, entry.changedAt ?? 0), 0),
    late: repositories.filter((entry) => entry.late).length,
  }
}

export function matching(repositories: readonly Repository[], words: string): readonly Repository[] {
  const needles = words.toLowerCase().split(/\s+/).filter(Boolean)
  return needles.length ? repositories.filter(({ name, description }) => needles.every((needle) => `${name} ${description}`.toLowerCase().includes(needle))) : repositories
}

export const LINES_IN_BLOCK = 400
export type Block = { from: number; count: number; numbers: string; code: string }

export function blocksOf(text: string): { blocks: Block[]; lines: number } {
  const lines = text.replace(/\r\n?/g, '\n').split('\n')
  if (lines.length > 1 && lines.at(-1) === '') lines.pop()
  const blocks: Block[] = []
  for (let from = 0; from < lines.length; from += LINES_IN_BLOCK) {
    const part = lines.slice(from, from + LINES_IN_BLOCK)
    blocks.push({ from: from + 1, count: part.length, numbers: part.map((_, index) => from + index + 1).join('\n'), code: part.join('\n') })
  }
  return { blocks, lines: lines.length }
}

export type FoundLine = { line: number; text: string }
export type FoundFile = { repository: number; path: string; branch: string | null; size: number; tip: string | null; lines: FoundLine[] }
export type SearchAnswer = { named: number[]; files: FoundFile[]; more: boolean; repositories: Record<string, { name: string; private: boolean }> }
export type RepositoryMatch = { key: string; id: number; repository: string; private: boolean; file: FoundFile | null }
export type RepositoryMatches = { list: RepositoryMatch[]; more: boolean }

export function queryOf({ q, title }: { q: string; title: string }): string {
  return [q, title].join(' ').split(/\s+/).map((word) => word.replace(/\*$/, '')).filter(Boolean).join(' ')
}

export const searchAddress = (query: string) => `${API}/search?${new URLSearchParams({ q: query })}`

export function foundIn({ named, files, more, repositories }: SearchAnswer): RepositoryMatches {
  const match = (id: number, file: FoundFile | null): RepositoryMatch => ({ key: `${id} ${file?.path ?? ''}`, id, repository: repositories[id]?.name ?? '', private: repositories[id]?.private ?? false, file })
  return { list: [...named.map((id) => match(id, null)), ...files.map((file) => match(file.repository, file))], more }
}

export function splitPath(path: string): { folder: string; name: string } {
  const at = path.lastIndexOf('/')
  return { folder: path.slice(0, Math.max(at, 0)), name: path.slice(at + 1) }
}

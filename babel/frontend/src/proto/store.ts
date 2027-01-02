import { useSyncExternalStore } from 'react'
import type { FoundDetails, FoundResult } from '@/library/found-name'
import { applyAnswer, putIn, singleFlight, type Answer } from '@/library/sync'
import { sendInPieces, type Reply } from '@/library/upload-pieces'
import { uploadRefusal } from '@/library/upload-refusal'
import type { Attention } from '@/library/backlog'
import { isBusy } from '@/library/worker-state'

export type Role = 'member' | 'admin'
export type Viewer = 'visitor' | Role

export type User = {
  id: number
  username: string
  email: string
  displayName: string
  role: Role
  status: 'active' | 'suspended'
  bio: string
  showOnPublic: boolean
  createdAt: number
  lastLoginAt: number | null
  liveLimitOverride?: number | null
  liveLimit?: number
  liveDefaultLimit?: number
  liveUsed?: number
  liveRemaining?: number
  liveUnlimited?: boolean
  liveResetAt?: number | null
}

export type WaitlistStatus = 'pending' | 'approved' | 'rejected' | 'withdrawn' | 'registered' | 'expired'

export type Invitation = {
  token: string
  expiresAt: number
  usedAt: number | null
  revokedAt: number | null
  createdAt: number
}

export type WaitlistRequest = {
  linkedAccount: boolean
  id: number
  displayName: string
  email: string
  desiredUsername: string
  note: string
  emailVerified: boolean
  status: WaitlistStatus
  createdAt: number
  reviewedAt: number | null
  decisionNote: string
  invitation: Invitation | null
}

export type Kind = 'book' | 'journal' | 'document' | 'media' | 'image'
export type Visibility = 'private' | 'public'

export type ItemMeta = {
  title: string
  subtitle: string
  authors: string[]
  language: string
  year: number | null
  publisher: string
  isbn: string
  journalName: string
  issn: string
  volume: string
  issue: string
  pages: string
  doi: string
  abstract: string
  keywords: string[]
  subjects: string[]
  description: string
}

export type MetaField = keyof ItemMeta

export type WorkerState = 'queued' | 'extracting' | 'enriching' | 'succeeded' | 'needs_review' | 'failed'

export type ItemFile = {
  name: string
  ext: string
  mime: string
  size: number
  sha256: string
  md5?: string | null
  countsTowardQuota?: boolean
  pages: number | null
  designed?: boolean | null
  cover?: { width: number; height: number; tint: string; version: string } | null
}

export type Suggestion = {
  fields: Partial<ItemMeta>
  confidence: Partial<Record<MetaField, number>>
  source: 'model' | 'local'
  generatedAt: number
  acceptedAt: number | null
}

export type Job = {
  id: number
  state: WorkerState
  progress: number
  attempts: number
  maxAttempts: number
  errorCode: string | null
  startedAt: number | null
  finishedAt: number | null
}

export type Item = {
  attention?: Attention | null
  id: string
  ownerId: number
  kind: Kind
  meta: ItemMeta
  visibility: Visibility
  file: ItemFile
  coverHue: number
  job: Job
  suggestion: Suggestion | null
  extra?: Record<string, unknown>
  createdAt: number
  updatedAt: number
  publishedAt: number | null
  deletedAt: number | null
  moderatedAt: number | null
  deletedBy?: number | null
  purgeAfter?: number | null
  shownAs?: string
  readsAs?: string
  keptAt?: number
  found?: readonly string[]
  jacket?: NonNullable<ItemFile['cover']>
}

export type ArrivalError = 'no_downloads_left' | 'not_found' | 'no_space' | 'too_large' | 'unreadable' | 'off' | 'interrupted' | 'unavailable' | 'silent' | 'poor'

export type Arrival = {
  id: string
  found: string
  state: 'offered' | 'coming' | 'ready' | 'failed'
  kind: Kind
  title: string
  authors: string[]
  coverHue: number
  share: number | null
  error: ArrivalError | null
  jobId: string | null
  itemId: string | null
  createdAt: number
}

export type MailTemplate =
  | 'waitlist_received'
  | 'email_verification'
  | 'waitlist_approved'
  | 'waitlist_rejected'
  | 'password_reset'
  | 'welcome'
  | 'admin_new_request'

export type Mail = {
  id: number
  template: MailTemplate
  recipient: string
  status: 'queued' | 'sending' | 'sent' | 'failed' | 'cancelled'
  createdAt: number
}

export type AuditEntry = { id: number; actor: string; action: string; target: string; at: number }

export type MailTransport = 'console' | 'file' | 'smtp' | 'cloudflare'

export type Settings = {
  maxFileMiB: number
  quotaGiB: number
  inviteDays: number
  resetMinutes: number
  softDeleteDays: number
  rejectCooldownDays: number
  registrationOpen: boolean
  emailVerification: boolean
  mailTransport: MailTransport | null
  llmEnabled: boolean
  workerConcurrency: number
  hasModel?: boolean
  reader?: string | null
  originalPages?: boolean
  police?: { enabled: boolean }
}

export type Traffic = {
  state: 'quiet' | 'normal' | 'busy' | 'protect'
  reason: string
  amount: number | null
  freeUntil: number | null
  controlsFrom: number | null
  queues: Record<string, number>
}

export type WorkerHealth = {
  online: boolean
  lastHeartbeat: number
  model: string
  version: string
  traffic?: Traffic | null
}

export type Backup = { name: string; size: number; trigger: 'manual' | 'before_write'; at: number }

export type LibraryAccess = 'locked' | 'pending' | 'rejected' | 'granted'

export type DeepBudget = { enabled: boolean; limit: number; left: number; resetAt: number; taught: boolean }

export type State = {
  libraryAccess?: LibraryAccess
  loaded: boolean
  viewerId: number | null
  users: User[]
  waitlist: WaitlistRequest[]
  items: Item[]
  arrivals: Arrival[]
  outbox: Mail[]
  audit: AuditEntry[]
  settings: Settings
  worker: WorkerHealth
  backups: Backup[]
  deepIndex?: DeepBudget | null
  turnstileSiteKey?: string | null
  beta?: string[]
}

export const MiB = 1024 * 1024
export const GiB = 1024 * MiB
const POLL_COMING_MS = 800
const POLL_BUSY_MS = 2500
const POLL_IDLE_MS = 10_000

export const FORMATS: Record<Kind, string[]> = {
  book: ['pdf', 'epub', 'mobi', 'azw', 'azw3', 'fb2', 'djvu', 'txt'],
  journal: ['pdf', 'epub', 'djvu'],
  document: ['pdf', 'doc', 'docx', 'ppt', 'pptx', 'xls', 'xlsx', 'txt', 'odt', 'rtf'],
  media: ['mp4', 'mov', 'm4a', 'mp3', 'wav', 'webm'],
  image: ['jpg', 'jpeg', 'png', 'tif', 'tiff', 'gif', 'webp'],
}

export const KIND_LABEL: Record<Kind, string> = {
  book: 'Book',
  journal: 'Journal article',
  document: 'Document',
  media: 'Media',
  image: 'Image',
}

export function extOf(name: string): string {
  const m = /\.([a-z0-9]+)$/i.exec(name)
  return m ? m[1].toLowerCase() : ''
}

export function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean)
  return ((parts[0]?.[0] ?? '?') + (parts.length > 1 ? parts[parts.length - 1][0] : '')).toUpperCase()
}

export { formatSize } from '@/library/size'

const DEFAULT_SETTINGS: Settings = {
  maxFileMiB: 1024, quotaGiB: 20, inviteDays: 7, resetMinutes: 60, softDeleteDays: 7,
  rejectCooldownDays: 30, registrationOpen: true, emailVerification: true, mailTransport: null, llmEnabled: false, workerConcurrency: 1,
  police: { enabled: false },
}

const EMPTY_STATE: State = {
  loaded: false, viewerId: null, users: [], waitlist: [], items: [], arrivals: [], outbox: [], audit: [],
  settings: DEFAULT_SETTINGS,
  worker: { online: false, lastHeartbeat: 0, model: '', version: '' },
  backups: [],
}

let saved: State = EMPTY_STATE
let state: State = EMPTY_STATE
let cursor = ''
let writes = 0
let csrfToken = ''
const listeners = new Set<() => void>()

function show(next: State) {
  if (next === state) return
  state = next
  listeners.forEach((listener) => listener())
}
function subscribe(listener: () => void) { listeners.add(listener); return () => { listeners.delete(listener) } }
export function useStore<T>(select: (s: State) => T): T {
  return useSyncExternalStore(subscribe, () => select(state), () => select(state))
}

export const current = () => state

function readCookie(name: string): string {
  if (typeof document === 'undefined') return ''
  const m = document.cookie.match(new RegExp('(?:^|; )' + name.replace(/[.$?*|{}()[\]\\/+^]/g, '\\$&') + '=([^;]*)'))
  return m ? decodeURIComponent(m[1]) : ''
}

type ApiFailure = Error & { status?: number; code?: string; data?: any; fields?: Record<string, string> }

const SILENT = 'The library service is offline.'
const LIMIT_MS = 30_000
const SILENT_MS = 120_000
const TAKES_LONG = /^\/api\/v2\/(admin\/|items\/[^/]+\/copy$)/

async function api(path: string, options: { method?: string; body?: any; raw?: Blob; headers?: Record<string, string> } = {}): Promise<any> {
  const method = options.method ?? 'GET'
  const headers: Record<string, string> = { ...(options.headers ?? {}) }
  if (method !== 'GET' && method !== 'HEAD') {
    const token = readCookie('babel_csrf') || csrfToken
    if (token) headers['X-CSRF-Token'] = token
  }
  let body: BodyInit | undefined
  if (options.raw !== undefined) { body = options.raw; headers['Content-Type'] = headers['Content-Type'] ?? 'application/octet-stream' }
  else if (options.body !== undefined) { body = JSON.stringify(options.body); headers['Content-Type'] = 'application/json' }
  const limit = new AbortController()
  const timer = options.raw !== undefined || TAKES_LONG.test(path) ? undefined : setTimeout(() => limit.abort(), LIMIT_MS)
  let res: Response
  let data: any = null
  try {
    res = await fetch(path, { method, headers, body, credentials: 'same-origin', cache: 'no-store', signal: limit.signal }).finally(() => clearTimeout(timer))
    if (res.headers.get('content-type')?.includes('application/json')) data = await res.json()
  } catch { const e = new Error(SILENT) as ApiFailure; e.code = 'network'; throw e }
  if (!res.ok) {
    const e = new Error(data?.error?.message ?? SILENT) as ApiFailure
    e.status = res.status; e.code = data?.error?.code; e.data = data; e.fields = data?.error?.fields
    throw e
  }
  return data ?? {}
}

let looks = 0
let showFrom = 0
let news: { arrival: Arrival; look: number }[] = []
const withNews = (): State => (news.length ? { ...saved, arrivals: news.reduce((list, { arrival }) => putIn(list, arrival), saved.arrivals) } : saved)

export const restrictedAccess = ({ libraryAccess }: State) => libraryAccess === 'granted' ? undefined : libraryAccess

const refreshState = singleFlight(async () => {
  const look = ++looks
  try {
    const answer: Answer<State> & { csrf_token?: string } = await api(`/api/v2/client-state${cursor && `?since=${encodeURIComponent(cursor)}`}`)
    if (look < showFrom) return
    if (answer.csrf_token) csrfToken = answer.csrf_token
    const next = applyAnswer(saved, answer)
    if (next !== saved) {
      saved = restrictedAccess(next)
        ? { ...EMPTY_STATE, libraryAccess: next.libraryAccess, loaded: true }
        : { ...next, arrivals: next.arrivals ?? [], loaded: true }
      if (saved.viewerId === null) news = []
      cursor = answer.cursor ?? ''
    }
    news = news.filter((entry) => entry.look >= look)
  } catch { }
  if (!writes && look >= showFrom) show(withNews())
})

async function write<T>(work: () => Promise<T>, preview?: (s: State) => State): Promise<T> {
  writes += 1
  if (preview) show(preview(state))
  try { return await work() } finally {
    writes -= 1
    showFrom = looks + 1
    await refreshState()
  }
}

export const send = (path: string, method: string, body?: unknown, headers?: Record<string, string>) => api(path, { method, body, headers })
const onItem = (id: string, change: (item: Item) => Item) => (s: State): State => ({ ...s, items: s.items.map((item) => (item.id === id ? change(item) : item)) })
const onUser = (id: number, patch: Partial<User>) => (s: State): State => ({ ...s, users: s.users.map((user) => (user.id === id ? { ...user, ...patch } : user)) })

function keepFresh() {
  let timer = 0
  const working = () => saved.items.some((item) => item.deletedAt === null && isBusy(item.job.state))
  const wait = () => (saved.arrivals.some(({ state }) => state === 'coming') ? POLL_COMING_MS : working() ? POLL_BUSY_MS : POLL_IDLE_MS)
  const turn = async () => {
    window.clearTimeout(timer)
    if (document.hidden) return
    await refreshState()
    timer = window.setTimeout(turn, wait())
  }
  document.addEventListener('visibilitychange', () => void turn())
  window.addEventListener('online', () => void turn())
  void turn()
  return turn
}
export const lookNow = typeof window === 'undefined' ? async () => {} : keepFresh()

export const viewerOf = (s: State): User | null => s.users.find((u) => u.id === s.viewerId) ?? null
export const userById = (s: State, id: number) => s.users.find((u) => u.id === id) ?? null

export function canSee(s: State, item: Item | undefined | null): item is Item {
  if (!item || item.deletedAt !== null) return false
  const viewer = viewerOf(s)
  if (!viewer) return false
  return item.visibility === 'public' || viewer.role === 'admin' || viewer.id === item.ownerId
}
export function usedBytes(items: readonly Item[], userId: number): number {
  return items.reduce((sum, item) => (item.ownerId === userId && item.deletedAt === null && item.file.countsTowardQuota !== false ? sum + item.file.size : sum), 0)
}

function carry(method: string, path: string, body: Blob | object, onSent?: (bytes: number) => void): Promise<Reply> {
  return new Promise((resolve) => {
    const request = new XMLHttpRequest()
    const end = () => {
      window.clearTimeout(timer)
      let data: any = null
      try { data = JSON.parse(request.responseText) } catch { data = null }
      resolve({ status: request.status, data })
    }
    let timer = 0
    const listen = () => {
      window.clearTimeout(timer)
      timer = window.setTimeout(() => request.abort(), SILENT_MS)
    }
    const isFile = body instanceof Blob
    const token = readCookie('babel_csrf') || csrfToken
    request.open(method, path)
    if (token) request.setRequestHeader('X-CSRF-Token', token)
    request.setRequestHeader('Content-Type', isFile ? 'application/octet-stream' : 'application/json')
    request.upload.onprogress = ({ loaded }) => { listen(); if (isFile) onSent?.(loaded) }
    request.onloadend = end
    listen()
    request.send(isFile ? body : JSON.stringify(body))
  })
}

export type UploadInput = { kind: Kind; file: { name: string; size: number; raw: Blob }; meta?: Partial<ItemMeta>; visibility?: Visibility }
export type UploadError = 'too_large' | 'bad_type' | 'quota' | 'duplicate' | 'network'
export type UploadResult = { ok: true; item: Item } | { ok: false; error: UploadError; existingId?: string }
export type InviteCheck = { state: 'valid'; email: string; desiredUsername: string; displayName: string } | { state: 'invalid' }

type Invite = { link: string; mailSent: boolean; expiresAt: number }
type RoleResult = { ok: true } | { ok: false; error: 'last_admin' }

const invite = async (path: string, body: unknown = {}): Promise<Invite> => {
  const { link, mailSent, expiresAt } = await write(() => send(path, 'POST', body))
  return { link, mailSent: !!mailSent, expiresAt }
}
const arrive = async (body: unknown): Promise<Arrival> => {
  const { arrival } = (await send('/api/v2/arrivals', 'POST', body)) as { arrival: Arrival }
  news.push({ arrival, look: looks })
  if (!writes) show(withNews())
  const looked = lookNow()
  if (arrival.state === 'ready') await looked
  return arrival
}
const lastAdmin = () => state.users.filter((user) => user.role === 'admin' && user.status === 'active').length <= 1

async function changeAccess(path: string, body: unknown) {
  return write(async () => {
    const result = await send(path, 'POST', body)
    cursor = ''
    if (result.csrf_token) csrfToken = result.csrf_token
    if (result.libraryAccess !== 'granted') {
      saved = { ...EMPTY_STATE, loaded: true, libraryAccess: result.libraryAccess }
      news = []
    }
    return result
  })
}

export const actions = {
  async signIn(identifier: string, password: string, turnstileToken?: string | null): Promise<{ ok: true; role: Role } | { ok: false; error?: string }> {
    try {
      const { role } = await changeAccess('/api/v2/auth/login', { identifier, password, turnstile_token: turnstileToken ?? '' })
      return { ok: true, role }
    } catch (failure) { return { ok: false, error: (failure as Error).message } }
  },

  async apply(note: string) {
    await changeAccess('/api/v2/auth/apply', { note: note.trim() || undefined })
  },

  async deepIndexTaught() {
    const known = (s: State): State => (s.deepIndex ? { ...s, deepIndex: { ...s.deepIndex, taught: true } } : s)
    await write(() => send('/api/v2/me/deep-index/taught', 'POST', {}), known).catch(() => {})
  },

  async signOut() {
    await changeAccess('/api/v2/auth/logout', {})
  },

  async submitWaitlist(input: { displayName: string; email: string; desiredUsername: string; note: string; turnstile_token?: string | null }): Promise<{ verificationSent: boolean }> {
    const { verification_sent } = await send('/api/v2/waitlist', 'POST', input)
    return { verificationSent: !!verification_sent }
  },

  async checkRequest(token: string, verify: boolean): Promise<boolean> {
    try {
      const answer = await send(`/api/v2/waitlist/${verify ? 'verify' : 'status'}?token=${encodeURIComponent(token)}`, 'GET')
      return verify && !!answer.verified
    } catch { return false }
  },

  approve: (id: number): Promise<Invite | { libraryAccess: 'granted' }> => write(() => send(`/api/v2/admin/waitlist/${id}/approve`, 'POST', {})),
  resendInvitation: (id: number) => invite(`/api/v2/admin/waitlist/${id}/resend`),
  inviteDirectly: (input: { displayName: string; email: string }) => invite('/api/v2/admin/invitations/direct', input),
  reject: (id: number, note: string, sendEmail: boolean) => write(() => send(`/api/v2/admin/waitlist/${id}/reject`, 'POST', { note, sendEmail })),
  reopen: (id: number) => write(() => send(`/api/v2/admin/waitlist/${id}/reopen`, 'POST', {})),
  revokeWaitlist: (id: number) => write(() => send(`/api/v2/admin/waitlist/${id}/revoke`, 'POST', {})),

  async checkInvitation(token: string): Promise<InviteCheck> {
    try {
      const res = await send('/api/v2/auth/register/check', 'POST', { token })
      if (res.state === 'valid') return { state: 'valid', email: res.email, desiredUsername: res.desired_username, displayName: res.display_name }
    } catch { }
    return { state: 'invalid' }
  },

  async register(token: string, input: { username: string; displayName: string; password: string }): Promise<{ ok: true } | { ok: false; error: 'invalid_token' | 'username_taken' | 'weak_password' }> {
    try {
      await write(() => send('/api/v2/auth/register', 'POST', { token, ...input, password_confirmation: input.password }))
      return { ok: true }
    } catch (failure) {
      const { data, code } = failure as ApiFailure
      const reason = data?.error ?? code
      return { ok: false, error: reason === 'username_taken' || reason === 'weak_password' ? reason : 'invalid_token' }
    }
  },

  async requestPasswordReset(identifier: string, turnstileToken?: string | null) {
    try { await send('/api/v2/auth/forgot-password', 'POST', { identifier, turnstile_token: turnstileToken ?? '' }) } catch (failure) {
      if ((failure as ApiFailure).code === 'invalid_request') throw failure
    }
  },

  async resetPassword(token: string, password: string): Promise<{ ok: true } | { ok: false; error: 'invalid_token' | 'weak_password' }> {
    try {
      await send('/api/v2/auth/reset-password', 'POST', { token, password, password_confirmation: password })
      return { ok: true }
    } catch (failure) { return { ok: false, error: (failure as ApiFailure).code === 'weak_password' ? 'weak_password' : 'invalid_token' } }
  },

  async changePassword(current: string, next: string): Promise<{ ok: true } | { ok: false; error: 'mismatch' | 'weak_password' }> {
    try {
      await write(() => send('/api/v2/me/password', 'POST', { current_password: current, new_password: next }))
      return { ok: true }
    } catch (failure) { return { ok: false, error: (failure as ApiFailure).code === 'weak_password' ? 'weak_password' : 'mismatch' } }
  },

  updateProfile: (patch: Partial<Pick<User, 'displayName' | 'bio' | 'showOnPublic'>>) =>
    write(() => send('/api/v2/me', 'PATCH', patch), state.viewerId === null ? undefined : onUser(state.viewerId, patch)),

  async upload(input: UploadInput, onProgress?: (pct: number) => void): Promise<UploadResult> {
    const ext = extOf(input.file.name)
    if (!FORMATS[input.kind].includes(ext)) return { ok: false, error: 'bad_type' }
    if (input.file.size > state.settings.maxFileMiB * MiB) return { ok: false, error: 'too_large' }
    if (state.viewerId !== null && usedBytes(state.items, state.viewerId) + input.file.size > state.settings.quotaGiB * GiB) return { ok: false, error: 'quota' }
    const { status, data } = await sendInPieces(
      input.file.raw, { kind: input.kind, filename: input.file.name, visibility: input.visibility ?? 'private', title: input.meta?.title }, carry,
      (share) => onProgress?.(Math.round(share * 100)))
    if (status === 201 && data?.item) {
      void refreshState()
      return { ok: true, item: data.item as Item }
    }
    const refusal = uploadRefusal(data)
    if (refusal === 'duplicate') return { ok: false, error: 'duplicate', existingId: data.existingId ?? data.existing_id }
    if (refusal === 'too_large' || refusal === 'quota' || refusal === 'bad_type') return { ok: false, error: refusal }
    return { ok: false, error: 'network' }
  },

  addFound: (result: FoundResult, details: FoundDetails) => arrive({ result, details }),
  addJob: (job: string) => arrive({ job }),
  retryArrival: (id: string) => write(() => arrive({ arrival: id }), (s) => ({ ...s, arrivals: s.arrivals.map((arrival) => (arrival.id === id ? { ...arrival, state: 'coming', share: null, error: null } : arrival)) })),
  dropArrival: (id: string) => write(() => send(`/api/v2/arrivals/${id}`, 'DELETE'), (s) => ({ ...s, arrivals: s.arrivals.filter((arrival) => arrival.id !== id) })),
  keepItem: async (id: string, details: Partial<ItemMeta> = {}): Promise<Item> => (await write(() => send(`/api/v2/items/${id}/keep`, 'POST', { details }))).item,
  leaveItem: async (id: string): Promise<Partial<ItemMeta>> => (await write(() => send(`/api/v2/items/${id}/keep`, 'DELETE'), onItem(id, ({ keptAt: _, ...item }) => item))).details,

  updateKept: (id: string, patch: Partial<ItemMeta>) =>
    write(() => send(`/api/v2/items/${id}/keep`, 'PATCH', patch), onItem(id, (item) => ({ ...item, meta: { ...item.meta, ...patch } }))),

  updateItem: (id: string, patch: Partial<ItemMeta>, kind?: Kind) =>
    write(() => send(`/api/v2/items/${id}`, 'PATCH', { ...patch, ...(kind ? { kind } : {}) }), onItem(id, (item) => ({ ...item, kind: kind ?? item.kind, meta: { ...item.meta, ...patch }, updatedAt: Date.now() }))),

  setVisibility: (id: string, visibility: Visibility) =>
    write(() => send(`/api/v2/items/${id}`, 'PATCH', { visibility }), onItem(id, (item) => ({ ...item, visibility }))),

  deleteItem: (id: string) =>
    write(() => send(`/api/v2/items/${id}`, 'DELETE'), onItem(id, (item) => ({ ...item, deletedAt: Date.now(), visibility: 'private' }))),

  renameItem: (id: string, fileName: string) => write(() => send(`/api/v2/items/${id}`, 'PATCH', { fileName })),
  purgeItem: (id: string) => write(() => send(`/api/v2/items/${id}?permanent=1`, 'DELETE'), (s) => ({ ...s, items: s.items.filter((item) => item.id !== id) })),
  restoreItem: (id: string) => write(() => send(`/api/v2/items/${id}/restore`, 'POST', {}), onItem(id, (item) => ({ ...item, deletedAt: null }))),

  async acceptSuggestion(id: string, fields?: MetaField[], overwrite = false) {
    const item = state.items.find((entry) => entry.id === id)
    if (!item?.suggestion) return
    const empty = (value: unknown) => value === '' || value === null || (Array.isArray(value) && value.length === 0)
    const taken = Object.entries(item.suggestion.fields).filter(([key]) => (!fields || fields.includes(key as MetaField)) && (overwrite || empty(item.meta[key as MetaField])))
    const patch: Partial<ItemMeta> = Object.fromEntries(taken)
    await write(
      () => send(`/api/v2/items/${id}`, 'PATCH', { ...patch, accept_suggestions: true }),
      onItem(id, (entry) => ({ ...entry, meta: { ...entry.meta, ...patch }, suggestion: entry.suggestion && { ...entry.suggestion, acceptedAt: Date.now() } })),
    )
  },

  showCover: (id: string, shown: boolean) => write(() => send(`/api/v2/items/${id}/cover`, 'PATCH', { shown })),
  retryJob: (id: string) =>
    write(() => send(`/api/v2/items/${id}/enrichment/retry`, 'POST', {}), onItem(id, (item) => ({ ...item, job: { ...item.job, state: 'queued', progress: 0, errorCode: null, attempts: 0 } }))),

  changeEntries: (action: 'retry' | 'complete' | 'reopen', entries: readonly Item[]): Promise<{ done: string[] }> => {
    const ids = entries.map((item) => item.id)
    const chosen = new Map(entries.map((item) => [item.id, item]))
    const change = (item: Item): Item => (action === 'retry' ? { ...item, attention: null, job: { ...item.job, state: 'queued', progress: 0, errorCode: null, attempts: 0 } } : action === 'complete' ? { ...item, attention: null } : { ...item, attention: chosen.get(item.id)?.attention })
    return write(() => send('/api/v2/admin/worker/entries', 'POST', { action, ids }), (s) => ({ ...s, items: s.items.map((item) => (chosen.has(item.id) ? change(item) : item)) })) as Promise<{ done: string[] }>
  },

  setUserStatus(id: number, status: User['status']): RoleResult {
    if (status === 'suspended' && userById(state, id)?.role === 'admin' && lastAdmin()) return { ok: false, error: 'last_admin' }
    void write(() => send(`/api/v2/admin/users/${id}/status`, 'PATCH', { status }), onUser(id, { status })).catch(() => {})
    return { ok: true }
  },

  setUserRole(id: number, role: Role): RoleResult {
    if (role === 'member' && lastAdmin()) return { ok: false, error: 'last_admin' }
    void write(() => send(`/api/v2/admin/users/${id}/role`, 'PATCH', { role }), onUser(id, { role })).catch(() => {})
    return { ok: true }
  },

  sendPasswordResetFor: (id: number) => write(() => send(`/api/v2/admin/users/${id}/send-reset`, 'POST', {})),
  setUserLiveLimit: (id: number, daily_limit: number | null) => write(() => send(`/api/v2/admin/users/${id}/live-limit`, 'PATCH', { daily_limit })),
  moderateItem: (id: string, action: 'unpublish' | 'restore_public' | 'remove') => write(() => send(`/api/v2/admin/items/${id}/moderate`, 'POST', { action })),
  saveSettings: (patch: Partial<Settings>) => write(() => send('/api/v2/admin/settings', 'PUT', patch), (s) => ({ ...s, settings: { ...s.settings, ...patch } })),
  runEverything: (everything: boolean) => write(() => send('/api/v2/admin/traffic', 'PUT', { everything })),
  changeMail: (id: number, action: 'retry' | 'cancel') => write(() => send('/api/v2/admin/outbox', 'POST', { id, action })),
  backupNow: async (): Promise<Backup> => (await write(() => send('/api/v2/admin/backup', 'POST', {}))).backup,
}

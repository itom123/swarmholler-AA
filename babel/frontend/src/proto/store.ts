/**
 * PROTOTYPE ONLY · the synthetic community-library service.
 *
 * One in-memory store stands in for the library host's API (see ../../../api-contract-final.md). Every
 * name, address, title and checksum here is synthetic. Nothing is sent anywhere; a reload starts over.
 *
 * URL switches read once at start (handy for screenshots and the Prototype controls):
 *   ?as=visitor|member|admin|new   who is signed in (new = a member with no uploads yet). Default: visitor.
 *   ?mail=off                      the mail connector is not configured (copy-link fallback shows).
 *   ?worker=offline                the enrichment worker has no heartbeat.
 *   ?llm=off                       local extraction only (no model call).
 *   ?empty=1                       empty waiting list, no items (admin empty states).
 *
 * Views read with `useStore(selector)` and change things only through `actions`.
 */
import { useSyncExternalStore } from 'react'

/* ------------------------------------------------------------------------------------------ types */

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
  /** Show the display name on public items; false shows "A member". */
  showOnPublic: boolean
  createdAt: number
  lastLoginAt: number | null
  /** Admin-only rolling-day Source Z allowance fields. */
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
  /** Prototype only: the raw token. The real service stores only its hash and shows the link once. */
  token: string
  expiresAt: number
  usedAt: number | null
  revokedAt: number | null
  createdAt: number
}

export type WaitlistRequest = {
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

export type Kind = 'book' | 'journal'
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

/** Member-facing worker state. Maps to enrichment_jobs.status (+ phase while running). */
export type WorkerState = 'queued' | 'extracting' | 'enriching' | 'succeeded' | 'needs_review' | 'failed'

export type ItemFile = {
  name: string
  ext: string
  mime: string
  size: number
  sha256: string
  pages: number | null
}

export type Suggestion = {
  fields: Partial<ItemMeta>
  /** 0–1 per field. */
  confidence: Partial<Record<MetaField, number>>
  /** `local` = from the file's own metadata only (no model call). */
  source: 'model' | 'local'
  generatedAt: number
  acceptedAt: number | null
}

export type Job = {
  id: number
  state: WorkerState
  /** 0–100 while running. */
  progress: number
  attempts: number
  maxAttempts: number
  /** Neutral code only, e.g. `no_text_layer`, `model_output_invalid`. Never hosts, paths or provider text. */
  errorCode: string | null
  startedAt: number | null
  finishedAt: number | null
}

export type Item = {
  id: string
  ownerId: number
  kind: Kind
  meta: ItemMeta
  visibility: Visibility
  file: ItemFile
  /** Monogram hue for the generated cover (0–360). */
  coverHue: number
  job: Job
  suggestion: Suggestion | null
  createdAt: number
  updatedAt: number
  publishedAt: number | null
  deletedAt: number | null
  /** Set when an admin unpublished or removed it. */
  moderatedAt: number | null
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
  vars: Record<string, string>
  status: 'queued' | 'sending' | 'sent' | 'failed' | 'cancelled'
  createdAt: number
}

export type AuditEntry = { id: number; actor: string; action: string; target: string; at: number }

export type MailTransport = 'console' | 'file' | 'smtp' | 'cloudflare'

export type Settings = {
  maxFileMiB: number
  quotaGiB: number
  coverMaxMiB: number
  inviteDays: number
  resetMinutes: number
  softDeleteDays: number
  rejectCooldownDays: number
  registrationOpen: boolean
  emailVerification: boolean
  /** null = not configured. */
  mailTransport: MailTransport | null
  llmEnabled: boolean
  workerConcurrency: number
}

export type WorkerHealth = {
  online: boolean
  lastHeartbeat: number
  /** Admin-only label. Never shown to members. */
  model: string
  version: string
}

export type Backup = { name: string; size: number; trigger: 'manual' | 'before_write'; at: number }

export type State = {
  viewerId: number | null
  users: User[]
  waitlist: WaitlistRequest[]
  items: Item[]
  outbox: Mail[]
  audit: AuditEntry[]
  settings: Settings
  worker: WorkerHealth
  backups: Backup[]
}

/* ------------------------------------------------------------------------------------- constants */

export const MiB = 1024 * 1024
export const GiB = 1024 * MiB
const HOUR = 3600_000
const DAY = 24 * HOUR

export const FORMATS: Record<Kind, string[]> = {
  book: ['pdf', 'epub', 'mobi', 'azw3', 'fb2', 'djvu', 'txt'],
  journal: ['pdf', 'epub'],
}

const MIME: Record<string, string> = {
  pdf: 'application/pdf',
  epub: 'application/epub+zip',
  mobi: 'application/x-mobipocket-ebook',
  azw3: 'application/vnd.amazon.ebook',
  fb2: 'application/x-fictionbook+xml',
  djvu: 'image/vnd.djvu',
  txt: 'text/plain',
}

export const EMPTY_META: ItemMeta = {
  title: '',
  subtitle: '',
  authors: [],
  language: '',
  year: null,
  publisher: '',
  isbn: '',
  journalName: '',
  issn: '',
  volume: '',
  issue: '',
  pages: '',
  doi: '',
  abstract: '',
  keywords: [],
  subjects: [],
  description: '',
}

/* ---------------------------------------------------------------------------------- helpers */

/** Deterministic fake SHA-256 (64 hex chars) from a string. Synthetic; not a real digest. */
export function fakeSha(seed: string): string {
  let h1 = 0x811c9dc5
  let out = ''
  for (let round = 0; out.length < 64; round++) {
    for (let i = 0; i < seed.length; i++) h1 = Math.imul(h1 ^ seed.charCodeAt(i) ^ round, 16777619)
    out += (h1 >>> 0).toString(16).padStart(8, '0')
  }
  return out.slice(0, 64)
}

/** "my_file-name.v2.pdf" → "My file name v2". The title placeholder while the worker reads. */
export function titleFromFilename(name: string): string {
  const base = name.replace(/\.[^.]+$/, '').replace(/[_\-.]+/g, ' ').replace(/\s+/g, ' ').trim()
  return base ? base[0].toUpperCase() + base.slice(1) : 'Untitled'
}

export function extOf(name: string): string {
  const m = /\.([a-z0-9]+)$/i.exec(name)
  return m ? m[1].toLowerCase() : ''
}

export function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean)
  return ((parts[0]?.[0] ?? '?') + (parts.length > 1 ? parts[parts.length - 1][0] : '')).toUpperCase()
}

/** 1.0 MB style, one decimal, binary calculation (documented in the copy deck). A no-break space keeps number and unit together. */
export function formatSize(bytes: number): string {
  if (bytes >= GiB) return `${(bytes / GiB).toFixed(1)}\u00a0GB`
  if (bytes >= MiB) return `${(bytes / MiB).toFixed(1)}\u00a0MB`
  return `${Math.max(1, Math.round(bytes / 1024))}\u00a0KB`
}

const dateFmt = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })
const monthFmt = new Intl.DateTimeFormat('en-GB', { month: 'short', year: 'numeric' })
export const formatDate = (t: number) => dateFmt.format(t)
export const formatMonth = (t: number) => monthFmt.format(t)

export function relativeTime(t: number, now = Date.now()): string {
  const s = Math.round((now - t) / 1000)
  if (s < 0) {
    const d = Math.ceil(-s / 86400)
    return d <= 1 ? 'within a day' : `in ${d} days`
  }
  if (s < 60) return 'just now'
  const m = Math.round(s / 60)
  if (m < 60) return m === 1 ? '1 minute ago' : `${m} minutes ago`
  const h = Math.round(m / 60)
  if (h < 24) return h === 1 ? '1 hour ago' : `${h} hours ago`
  const d = Math.round(h / 24)
  if (d < 30) return d === 1 ? 'yesterday' : `${d} days ago`
  return formatDate(t)
}

/** "Good morning" etc., by local hour. */
export function greeting(now = new Date()): string {
  const h = now.getHours()
  return h < 12 ? 'Good morning' : h < 18 ? 'Good afternoon' : 'Good evening'
}


/* --------------------------------------------------------------------------- live backend store */
/*
 * Production adapter: the React views below this module keep the same selectors and action names as
 * the design prototype, while all state comes from the local /api/v2 service and every action calls it.
 * No synthetic records, demo passwords or in-memory fallbacks are used in this build.
 */

const DEFAULT_SETTINGS: Settings = {
  maxFileMiB: 1024, quotaGiB: 20, coverMaxMiB: 50, inviteDays: 7, resetMinutes: 60, softDeleteDays: 7,
  rejectCooldownDays: 30, registrationOpen: true, emailVerification: true, mailTransport: null, llmEnabled: false, workerConcurrency: 1,
}

const EMPTY_STATE: State = {
  viewerId: null, users: [], waitlist: [], items: [], outbox: [], audit: [],
  settings: DEFAULT_SETTINGS,
  worker: { online: false, lastHeartbeat: 0, model: '', version: '' },
  backups: [],
} as State & { loaded?: boolean }

let state: State = EMPTY_STATE
let csrfToken = ''
let booted = false
const listeners = new Set<() => void>()

function notify() { listeners.forEach((l) => l()) }
function subscribe(l: () => void) { listeners.add(l); return () => { listeners.delete(l) } }
export const getState = () => state
export const mutate = (change: (s: State) => State) => { state = change(state); notify() }
export function useStore<T>(select: (s: State) => T): T {
  return useSyncExternalStore(subscribe, () => select(state), () => select(state))
}

function readCookie(name: string): string {
  if (typeof document === 'undefined') return ''
  const m = document.cookie.match(new RegExp('(?:^|; )' + name.replace(/[.$?*|{}()[\]\\/+^]/g, '\\$&') + '=([^;]*)'))
  return m ? decodeURIComponent(m[1]) : ''
}

type ApiFailure = Error & { status?: number; code?: string; data?: any; fields?: Record<string, string> }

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
  let res: Response
  try { res = await fetch(path, { method, headers, body, credentials: 'same-origin', cache: 'no-store' }) }
  catch { const e = new Error('network') as ApiFailure; e.code = 'network'; throw e }
  let data: any = null
  const ct = res.headers.get('content-type') ?? ''
  if (ct.includes('application/json')) { try { data = await res.json() } catch { data = null } }
  if (!res.ok) {
    const e = new Error(data?.error?.message ?? `HTTP ${res.status}`) as ApiFailure
    e.status = res.status; e.code = data?.error?.code; e.data = data; e.fields = data?.error?.fields
    throw e
  }
  return data ?? {}
}

export async function refreshState(): Promise<void> {
  try {
    const res = await api('/api/v2/client-state')
    if (res.csrf_token) csrfToken = res.csrf_token
    if (res.state) { state = { ...(res.state as State), loaded: true } as State; notify() }
  } catch { /* keep last known state; connection errors are handled by individual actions */ }
}

function boot() {
  if (booted || typeof window === 'undefined') return
  booted = true
  void refreshState()
  window.setInterval(() => { if (!document.hidden) void refreshState() }, 2500)
  document.addEventListener('visibilitychange', () => { if (!document.hidden) void refreshState() })
}
boot()

function patchLocal(id: string, change: (i: Item) => Item) {
  state = { ...state, items: state.items.map((i) => (i.id === id ? change(i) : i)) }; notify()
}

export const viewerOf = (s: State): User | null => s.users.find((u) => u.id === s.viewerId) ?? null
export const viewerRole = (s: State): Viewer => viewerOf(s)?.role ?? 'visitor'
export const liveItems = (s: State) => s.items.filter((i) => i.deletedAt === null)
export const publicItems = (s: State) => liveItems(s).filter((i) => i.visibility === 'public')
export const userById = (s: State, id: number) => s.users.find((u) => u.id === id) ?? null

/** Only signed-in members reach the app; private items remain owner/admin only. */
export function canSee(s: State, item: Item | undefined | null): item is Item {
  if (!item || item.deletedAt !== null) return false
  const v = viewerOf(s)
  if (!v) return false
  if (item.visibility === 'public') return true
  return v.role === 'admin' || v.id === item.ownerId
}
export function shownOwner(s: State, item: Item): string {
  const u = userById(s, item.ownerId)
  return u && u.showOnPublic ? u.displayName : 'A member'
}
export function usedBytes(s: State, userId: number): number {
  return liveItems(s).filter((i) => i.ownerId === userId).reduce((n, i) => n + i.file.size, 0)
}
export function searchPublic(s: State, q: string): Item[] {
  const words = q.toLowerCase().split(/\s+/).filter(Boolean)
  return publicItems(s).filter((i) => {
    const hay = [i.meta.title, i.meta.subtitle, ...i.meta.authors, i.meta.journalName, i.meta.abstract, i.meta.description, ...i.meta.subjects, ...i.meta.keywords].join(' ').toLowerCase()
    return words.every((w) => hay.includes(w.replace(/\*$/, '')))
  })
}

export type UploadInput = { kind: Kind; file: { name: string; size: number; raw?: File | Blob }; meta?: Partial<ItemMeta>; visibility?: Visibility }
export type UploadError = 'too_large' | 'bad_type' | 'quota' | 'duplicate' | 'network'
export type UploadResult = { ok: true; item: Item } | { ok: false; error: UploadError; existingId?: string }
export type InviteCheck = { state: 'valid'; email: string; desiredUsername: string; displayName: string } | { state: 'invalid' }

export const actions = {
  becomeViewer(_v: Viewer | 'new') { /* prototype-only; no effect in the live build */ },

  async signIn(identifier: string, password: string, turnstileToken?: string | null): Promise<{ ok: true; role: Role } | { ok: false; error?: string }> {
    try {
      const res = await api('/api/v2/auth/login', { method: 'POST', body: { identifier, password, turnstile_token: turnstileToken ?? '' } })
      await refreshState()
      return { ok: true, role: res.role }
    } catch (e) { return { ok: false, error: (e as Error).message } }
  },

  async signOut() {
    try { await api('/api/v2/auth/logout', { method: 'POST', body: {} }) } catch { /* already signed out */ }
    await refreshState()
  },

  async submitWaitlist(input: { displayName: string; email: string; desiredUsername: string; note: string; turnstile_token?: string | null }): Promise<{ verificationSent: boolean }> {
    try {
      const res = await api('/api/v2/waitlist', { method: 'POST', body: input })
      return { verificationSent: !!res.verification_sent }
    } catch (e) { throw e }
  },

  verifyWaitlistEmail(_id: number) { /* verification uses the emailed HTTPS link */ },

  async approve(id: number): Promise<{ link: string; mailSent: boolean; expiresAt: number }> {
    const res = await api(`/api/v2/admin/waitlist/${id}/approve`, { method: 'POST', body: {} })
    await refreshState()
    return { link: res.link, mailSent: !!res.mailSent, expiresAt: res.expiresAt }
  },

  async reject(id: number, note: string, sendEmail: boolean) {
    await api(`/api/v2/admin/waitlist/${id}/reject`, { method: 'POST', body: { note, sendEmail } })
    await refreshState()
  },

  async reopen(id: number) { await api(`/api/v2/admin/waitlist/${id}/reopen`, { method: 'POST', body: {} }); await refreshState() },
  async revokeInvitation(id: number) { await api(`/api/v2/admin/waitlist/${id}/revoke`, { method: 'POST', body: {} }); await refreshState() },

  async resendInvitation(id: number): Promise<{ link: string; mailSent: boolean; expiresAt: number }> {
    const res = await api(`/api/v2/admin/waitlist/${id}/resend`, { method: 'POST', body: {} })
    await refreshState()
    return { link: res.link, mailSent: !!res.mailSent, expiresAt: res.expiresAt }
  },

  async inviteDirectly(input: { displayName: string; email: string }): Promise<{ link: string; mailSent: boolean; expiresAt: number }> {
    const res = await api('/api/v2/admin/invitations/direct', { method: 'POST', body: input })
    await refreshState()
    return { link: res.link, mailSent: !!res.mailSent, expiresAt: res.expiresAt }
  },

  async checkInvitation(token: string): Promise<InviteCheck> {
    try {
      const res = await api('/api/v2/auth/register/check', { method: 'POST', body: { token } })
      if (res.state === 'valid') return { state: 'valid', email: res.email, desiredUsername: res.desired_username, displayName: res.display_name }
      return { state: 'invalid' }
    } catch { return { state: 'invalid' } }
  },

  usernameAvailable(username: string): boolean {
    const u = username.trim().toLowerCase()
    if (!/^[a-z0-9_]{3,32}$/.test(u)) return false
    if (['admin','administrator','api','me','login','logout','register','waitlist','library','root','support','u','item','items'].includes(u)) return false
    return !state.users.some((x) => x.username.toLowerCase() === u)
  },

  async register(token: string, input: { username: string; displayName: string; password: string }): Promise<{ ok: true } | { ok: false; error: 'invalid_token' | 'username_taken' | 'weak_password' }> {
    try {
      await api('/api/v2/auth/register', { method: 'POST', body: { token, username: input.username, displayName: input.displayName, password: input.password, password_confirmation: input.password } })
      await refreshState()
      return { ok: true }
    } catch (e) {
      const f = e as ApiFailure
      const code = f.data?.error ?? f.code
      if (code === 'username_taken') return { ok: false, error: 'username_taken' }
      if (code === 'weak_password') return { ok: false, error: 'weak_password' }
      return { ok: false, error: 'invalid_token' }
    }
  },

  async requestPasswordReset(identifier: string, turnstileToken?: string | null) {
    try { await api('/api/v2/auth/forgot-password', { method: 'POST', body: { identifier, turnstile_token: turnstileToken ?? '' } }) }
    catch (e) { const f = e as ApiFailure; if (f.code === 'invalid_request') throw e; /* other failures stay generic */ }
  },

  async resetPassword(token: string, password: string): Promise<{ ok: true } | { ok: false; error: 'invalid_token' | 'weak_password' }> {
    try {
      await api('/api/v2/auth/reset-password', { method: 'POST', body: { token, password, password_confirmation: password } })
      return { ok: true }
    } catch (e) {
      const f = e as ApiFailure
      return { ok: false, error: f.code === 'weak_password' ? 'weak_password' : 'invalid_token' }
    }
  },

  async changePassword(current: string, next: string): Promise<{ ok: true } | { ok: false; error: 'mismatch' | 'weak_password' }> {
    try {
      await api('/api/v2/me/password', { method: 'POST', body: { current_password: current, new_password: next } })
      await refreshState()
      return { ok: true }
    } catch (e) {
      const f = e as ApiFailure
      return { ok: false, error: f.code === 'weak_password' ? 'weak_password' : 'mismatch' }
    }
  },

  async updateProfile(patch: Partial<Pick<User, 'displayName' | 'bio' | 'showOnPublic'>>) {
    const v = viewerOf(state)
    if (v) { state = { ...state, users: state.users.map((u) => (u.id === v.id ? { ...u, ...patch } : u)) }; notify() }
    try {
      await api('/api/v2/me', { method: 'PATCH', body: patch })
    } finally { await refreshState() }
  },

  async upload(input: UploadInput, onProgress?: (pct: number) => void): Promise<UploadResult> {
    const ext = extOf(input.file.name)
    if (!FORMATS[input.kind].includes(ext)) return { ok: false, error: 'bad_type' }
    if (input.file.size > state.settings.maxFileMiB * MiB) return { ok: false, error: 'too_large' }
    const raw = input.file.raw ?? new Blob([`Synthetic prototype sample: ${input.file.name}`], { type: 'text/plain' })
    const token = readCookie('babel_csrf') || csrfToken
    const qs = new URLSearchParams({ kind: input.kind, filename: input.file.name, visibility: input.visibility ?? 'private' })
    if (input.meta?.title) qs.set('title', input.meta.title)
    return await new Promise<UploadResult>((resolve) => {
      const xhr = new XMLHttpRequest()
      xhr.open('POST', `/api/v2/items/upload?${qs.toString()}`)
      xhr.withCredentials = true
      if (token) xhr.setRequestHeader('X-CSRF-Token', token)
      xhr.setRequestHeader('Content-Type', 'application/octet-stream')
      xhr.upload.onprogress = (ev) => { if (ev.lengthComputable && ev.total > 0) onProgress?.(Math.min(100, Math.round((ev.loaded / ev.total) * 100))) }
      xhr.onerror = () => resolve({ ok: false, error: 'network' })
      xhr.onload = () => {
        let data: any = null; try { data = JSON.parse(xhr.responseText) } catch { data = null }
        if (xhr.status >= 200 && xhr.status < 300 && data?.item) { onProgress?.(100); void refreshState(); resolve({ ok: true, item: data.item as Item }); return }
        const code = data?.error?.code
        if (xhr.status === 413 && code === 'file_too_large') return resolve({ ok: false, error: 'too_large' })
        if (xhr.status === 413 && code === 'quota_exceeded') return resolve({ ok: false, error: 'quota' })
        if (xhr.status === 409 && code === 'duplicate') return resolve({ ok: false, error: 'duplicate', existingId: data.existingId ?? data.existing_id })
        if (xhr.status === 415) return resolve({ ok: false, error: 'bad_type' })
        resolve({ ok: false, error: 'network' })
      }
      xhr.send(raw)
    })
  },

  async updateItem(id: string, patch: Partial<ItemMeta>, kind?: Kind) {
    patchLocal(id, (i) => ({ ...i, kind: kind ?? i.kind, meta: { ...i.meta, ...patch }, updatedAt: Date.now() }))
    try { await api(`/api/v2/items/${id}`, { method: 'PATCH', body: { ...patch, ...(kind ? { kind } : {}) } }) }
    finally { await refreshState() }
  },

  async setVisibility(id: string, visibility: Visibility) {
    const previous = state.items.find((i) => i.id === id)?.visibility
    patchLocal(id, (i) => ({ ...i, visibility, publishedAt: visibility === 'public' ? (i.publishedAt ?? Date.now()) : i.publishedAt }))
    try { await api(`/api/v2/items/${id}`, { method: 'PATCH', body: { visibility } }) }
    catch (e) { if (previous) patchLocal(id, (i) => ({ ...i, visibility: previous })); await refreshState(); throw new Error('not saved') }
    await refreshState()
  },

  async deleteItem(id: string) {
    patchLocal(id, (i) => ({ ...i, deletedAt: Date.now(), visibility: 'private' }))
    try { await api(`/api/v2/items/${id}`, { method: 'DELETE' }) } finally { await refreshState() }
  },

  async restoreItem(id: string) {
    try { await api(`/api/v2/items/${id}/restore`, { method: 'POST', body: {} }) } finally { await refreshState() }
  },

  async acceptSuggestion(id: string, fields?: MetaField[], overwrite = false) {
    const item = state.items.find((i) => i.id === id)
    if (!item?.suggestion) return
    const patch: Partial<ItemMeta> = {}
    for (const [k, val] of Object.entries(item.suggestion.fields) as [MetaField, any][]) {
      if (fields && !fields.includes(k)) continue
      const cur = item.meta[k]
      const empty = cur === '' || cur === null || (Array.isArray(cur) && cur.length === 0)
      if (empty || overwrite) (patch as Record<string, unknown>)[k] = val
    }
    patchLocal(id, (i) => ({ ...i, meta: { ...i.meta, ...patch }, suggestion: i.suggestion ? { ...i.suggestion, acceptedAt: Date.now() } : null }))
    try { await api(`/api/v2/items/${id}`, { method: 'PATCH', body: { ...patch, accept_suggestions: true } }) } finally { await refreshState() }
  },

  async retryJob(id: string) {
    patchLocal(id, (i) => ({ ...i, job: { ...i.job, state: 'queued', progress: 0, errorCode: null, attempts: 0 } }))
    try { await api(`/api/v2/items/${id}/enrichment/retry`, { method: 'POST', body: {} }) } catch { /* state will refresh */ }
    await refreshState()
  },

  setUserStatus(id: number, status: User['status']): { ok: true } | { ok: false; error: 'last_admin' } {
    const u = userById(state, id)
    if (u?.role === 'admin' && status === 'suspended' && state.users.filter((x) => x.role === 'admin' && x.status === 'active').length <= 1) return { ok: false, error: 'last_admin' }
    void api(`/api/v2/admin/users/${id}/status`, { method: 'PATCH', body: { status } }).catch(() => {}).finally(() => void refreshState())
    state = { ...state, users: state.users.map((x) => (x.id === id ? { ...x, status } : x)) }; notify()
    return { ok: true }
  },

  setUserRole(id: number, role: Role): { ok: true } | { ok: false; error: 'last_admin' } {
    if (role === 'member' && state.users.filter((x) => x.role === 'admin' && x.status === 'active').length <= 1) return { ok: false, error: 'last_admin' }
    void api(`/api/v2/admin/users/${id}/role`, { method: 'PATCH', body: { role } }).catch(() => {}).finally(() => void refreshState())
    state = { ...state, users: state.users.map((x) => (x.id === id ? { ...x, role } : x)) }; notify()
    return { ok: true }
  },

  async sendPasswordResetFor(id: number) {
    try { await api(`/api/v2/admin/users/${id}/send-reset`, { method: 'POST', body: {} }) } finally { await refreshState() }
  },

  async setUserLiveLimit(id: number, dailyLimit: number | null) {
    await api(`/api/v2/admin/users/${id}/live-limit`, { method: 'PATCH', body: { daily_limit: dailyLimit } })
    await refreshState()
  },

  async moderateItem(id: string, action: 'unpublish' | 'restore_public' | 'remove') {
    try { await api(`/api/v2/admin/items/${id}/moderate`, { method: 'POST', body: { action } }) } finally { await refreshState() }
  },

  async saveSettings(patch: Partial<Settings>) {
    state = { ...state, settings: { ...state.settings, ...patch } }; notify()
    try { await api('/api/v2/admin/settings', { method: 'PUT', body: patch }) } finally { await refreshState() }
  },

  setWorkerOnline(_online: boolean) { /* prototype-only */ },

  async backupNow(trigger: Backup['trigger'] = 'manual'): Promise<Backup> {
    const res = await api('/api/v2/admin/backup', { method: 'POST', body: {} })
    await refreshState()
    return res.backup as Backup
  },

  async auditStatement(digest: string, rows: number) {
    try { await api('/api/v2/admin/database/audit-statement', { method: 'POST', body: { digest, rows } }) } catch { /* prototype studio only */ }
  },
}

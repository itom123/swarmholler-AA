import { useCallback, useEffect, useState } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { Switch } from '@/components/liquid-glass/controls/Switch'
import { toast } from '@/app/toast'
import { GlassDialog, GlassDialogClose, GlassDialogContent, GlassDialogDescription, GlassDialogFooter, GlassDialogTitle } from '@/components/liquid-glass/glass-dialog'
import { Chip, Panel } from '@/ui/kit'

type Raw = Record<string, any>
type Tone = 'neutral' | 'accent' | 'good' | 'warn' | 'crit'

function cookie(name: string): string {
  const hit = document.cookie.split(';').map((part) => part.trim()).find((part) => part.startsWith(name + '='))
  return hit ? decodeURIComponent(hit.slice(name.length + 1)) : ''
}

async function adminApi(method: string, path: string, body?: unknown): Promise<Raw> {
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (method !== 'GET') {
    headers['Content-Type'] = 'application/json'
    headers['X-CSRF-Token'] = cookie('babel_csrf')
  }
  let res: Response
  try { res = await fetch('/api/v2' + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body), credentials: 'same-origin', cache: 'no-store' }) }
  catch { throw new Error('The library service is offline.') }
  let data: Raw = {}
  try { data = await res.json() } catch { }
  if (!res.ok) {
    const err = data?.error
    throw new Error(typeof err === 'string' ? err : err?.message || `Request failed (${res.status})`)
  }
  return data
}

function bytes(n: number): string {
  if (!Number.isFinite(n)) return '0 B'
  if (n < 1024) return `${n} B`
  if (n < 1048576) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / 1048576).toFixed(1)} MB`
}

function timeAgo(seconds: number | null | undefined): string {
  if (!seconds) return 'not checked'
  const delta = Math.max(0, Math.floor(Date.now() / 1000 - seconds))
  if (delta < 60) return 'just now'
  if (delta < 3600) return `${Math.floor(delta / 60)} min ago`
  return `${Math.floor(delta / 3600)} h ago`
}

function eventTime(ts: number | null | undefined): string {
  if (!ts) return '-'
  return new Date(ts * 1000).toLocaleString()
}

function shortTime(value: unknown): string {
  if (!value) return '-'
  const date = new Date(String(value))
  if (Number.isNaN(date.getTime())) return '-'
  return date.toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
}

function accountStatus(account: Raw): { label: string; tone: Tone } {
  if (account.state === 'blocked') return { label: account.block_reason === 'server_limit' ? 'Server limit' : 'Quota empty', tone: 'warn' }
  if (account.state === 'exhausted') return { label: 'Quota empty', tone: 'crit' }
  if (account.state === 'disabled') return { label: 'Disabled', tone: 'neutral' }
  if (account.last_error_code === 'signed_out') return { label: 'Signed out', tone: 'warn' }
  if (account.last_error_code === 'network') return { label: 'Network error', tone: 'warn' }
  return { label: 'Ready', tone: 'good' }
}

function downloadsLeft(account: Raw): { left: number | null; detail: string } {
  if (!account.quota_known || account.limit == null) return { left: null, detail: 'quota unknown' }
  const limit = Math.max(0, Number(account.limit) || 0)
  const used = Math.max(0, Number(account.used) || 0)
  const reported = account.remaining == null ? Math.max(0, limit - used) : Math.max(0, Number(account.remaining))
  const state = account.state
  if (state === 'available' && account.last_error_code !== 'signed_out') {
    const left = reported
    return { left, detail: `of ${limit} · ${used} used` }
  }
  const why = state === 'blocked' ? 'blocked' : state === 'exhausted' ? 'empty' : account.last_error_code === 'signed_out' ? 'signed out' : state
  return { left: 0, detail: `usable · profile reports ${reported} of ${limit} (${why})` }
}

export function LiveAdminPage() {
  const [admin, setAdmin] = useState<Raw | null>(null)
  const [accounts, setAccounts] = useState<Raw | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [accountsError, setAccountsError] = useState<string | null>(null)
  const [accountsBusy, setAccountsBusy] = useState(false)
  const [busy, setBusy] = useState(false)
  const [clearOpen, setClearOpen] = useState(false)
  const [removeAlias, setRemoveAlias] = useState<string | null>(null)

  const [addAlias, setAddAlias] = useState('')
  const [addEmail, setAddEmail] = useState('')
  const [addPassword, setAddPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [bulkOpen, setBulkOpen] = useState(false)
  const [bulkText, setBulkText] = useState('')
  const [bulkProgress, setBulkProgress] = useState<string | null>(null)
  const [defaultLimitDraft, setDefaultLimitDraft] = useState('10')

  const refreshAccounts = useCallback(async () => {
    try {
      const snap = await adminApi('GET', '/admin/live/accounts')
      setAccounts(snap); setAccountsError(null)
      return snap
    } catch (err) {
      setAccountsError((err as Error).message)
      return null
    }
  }, [])

  const refresh = useCallback(async () => {
    setLoading(true); setError(null)
    try {
      const status = await adminApi('GET', '/admin/live')
      setAdmin(status)
      void refreshAccounts()
    } catch (err) { setError((err as Error).message) }
    finally { setLoading(false) }
  }, [refreshAccounts])

  useEffect(() => { void refresh() }, [refresh])

  const save = useCallback(async (patch: Raw, success = 'Live-source settings saved.') => {
    setBusy(true); setError(null)
    try {
      const next = await adminApi('POST', '/admin/live', patch)
      setAdmin(next); toast.success(success)
    } catch (err) { setError('Settings could not be saved. ' + (err as Error).message) }
    finally { setBusy(false) }
  }, [])

  useEffect(() => {
    const value = admin?.flags?.per_client_daily_downloads
    if (value != null) setDefaultLimitDraft(String(value))
  }, [admin?.flags?.per_client_daily_downloads])

  const saveDefaultLimit = useCallback(async () => {
    const parsed = Number(defaultLimitDraft)
    if (!Number.isInteger(parsed) || parsed < 0 || parsed > 1000) {
      toast.error('Enter a whole number from 0 to 1000.')
      return
    }
    await save({ per_client_daily_downloads: parsed }, `Default live download limit set to ${parsed} per member per day.`)
  }, [defaultLimitDraft, save])

  const check = useCallback(async () => {
    setBusy(true); setError(null)
    try {
      setAdmin(await adminApi('POST', '/admin/live/check'))
      await refreshAccounts()
      toast.success('Live source check complete.')
    } catch (err) { setError((err as Error).message) }
    finally { setBusy(false) }
  }, [refreshAccounts])

  const clearCache = useCallback(async () => {
    setBusy(true); setError(null); setClearOpen(false)
    try { setAdmin(await adminApi('POST', '/admin/live/clear-cache')); toast.success('Live metadata cache cleared.') }
    catch (err) { setError((err as Error).message) }
    finally { setBusy(false) }
  }, [])

  const addAccount = useCallback(async () => {
    const email = addEmail.trim()
    if (!email || !email.includes('@')) { setAccountsError('Enter a valid e-mail address.'); return }
    if (!addPassword) { setAccountsError('Enter the account password.'); return }
    setAccountsBusy(true); setAccountsError(null)
    try {
      const snap = await adminApi('POST', '/admin/live/accounts', {
        alias: addAlias.trim().toLowerCase() || undefined,
        email,
        password: addPassword,
      })
      setAccounts(snap); setAddAlias(''); setAddEmail(''); setAddPassword(''); setShowPassword(false)
      toast.success('Account added and signed in.')
    } catch (err) { setAccountsError((err as Error).message) }
    finally { setAccountsBusy(false) }
  }, [addAlias, addEmail, addPassword])

  const addBulk = useCallback(async () => {
    const lines = bulkText.split(/\r?\n/).map((line) => line.trim()).filter(Boolean)
    if (!lines.length) { setAccountsError('Paste at least one e-mail,password line.'); return }
    const entries: { email: string; password: string }[] = []
    for (let i = 0; i < lines.length; i++) {
      const comma = lines[i].indexOf(',')
      if (comma < 1) { setAccountsError(`Line ${i + 1} needs the format email,password.`); return }
      const email = lines[i].slice(0, comma).trim()
      const password = lines[i].slice(comma + 1)
      if (!email || !password) { setAccountsError(`Line ${i + 1} is missing e-mail or password.`); return }
      entries.push({ email, password })
    }
    setAccountsBusy(true); setAccountsError(null)
    let ok = 0
    const failures: string[] = []
    try {
      for (let i = 0; i < entries.length; i++) {
        setBulkProgress(`Adding ${i + 1} of ${entries.length}...`)
        try {
          const snap = await adminApi('POST', '/admin/live/accounts', entries[i])
          setAccounts(snap); ok++
        } catch (err) {
          failures.push(`${entries[i].email}: ${(err as Error).message}`)
        }
      }
      if (!failures.length) {
        setBulkText(''); setBulkOpen(false); toast.success(`Added ${ok} account${ok === 1 ? '' : 's'}.`)
      } else {
        setAccountsError(`Added ${ok}, failed ${failures.length}: ${failures.join(' | ')}`)
      }
    } finally { setAccountsBusy(false); setBulkProgress(null) }
  }, [bulkText])

  const accountAction = useCallback(async (action: 'probe' | 'reset' | 'relogin' | 'probe-all' | 'reset-all', alias?: string) => {
    setAccountsBusy(true); setAccountsError(null)
    try {
      const path = action === 'probe-all' || action === 'reset-all'
        ? `/admin/live/accounts/${action}`
        : `/admin/live/accounts/${encodeURIComponent(alias || '')}/${action}`
      const snap = await adminApi('POST', path, {})
      setAccounts(snap)
      toast.success(action === 'relogin' ? `${alias} signed in again.` : action === 'reset' ? `${alias} reset and probed.` : action === 'reset-all' ? 'All accounts reset.' : action === 'probe-all' ? 'All accounts probed.' : `${alias} probed.`)
    } catch (err) {
      setAccountsError((err as Error).message)
      void refreshAccounts()
    } finally { setAccountsBusy(false) }
  }, [refreshAccounts])

  const removeAccount = useCallback(async (alias: string) => {
    setAccountsBusy(true); setAccountsError(null); setRemoveAlias(null)
    try {
      const snap = await adminApi('DELETE', `/admin/live/accounts/${encodeURIComponent(alias)}?purge=1`)
      setAccounts(snap); toast.success(`${alias} removed.`)
    } catch (err) { setAccountsError((err as Error).message); void refreshAccounts() }
    finally { setAccountsBusy(false) }
  }, [refreshAccounts])

  if (loading && !admin) return <Panel title="Source Z live lookup"><p role="status">Loading live lookup settings...</p></Panel>
  if (!admin) return <Panel title="Source Z live lookup"><p role="alert">{error || 'Live lookup settings are not available.'}</p><GlassButton onClick={() => void refresh()}>Try again</GlassButton></Panel>

  const flags: Raw = admin.flags || {}
  const searchOn = flags.search_enabled === true
  const downloadsOn = flags.downloads_enabled === true
  const autoOn = flags.auto_fallback === true
  const pool: Raw | null = accounts || (admin.accounts as Raw | undefined) || null
  const poolAccounts: Raw[] = Array.isArray(pool?.accounts) ? pool!.accounts : []
  const knownQuota = Number(pool?.quota_known || 0) > 0
  const quota: Raw = pool ? { known: knownQuota, remaining: pool.remaining, limit: pool.limit } : (admin.quota || {})
  const doctor: Raw = admin.last_doctor || {}
  const cache: Raw = admin.cache || {}
  const circuit: Raw = admin.circuit || {}
  const events: Raw[] = Array.isArray(admin.events) ? admin.events : []
  const signedIn = pool ? Number(pool.enabled || 0) > 0 && Number(pool.signed_out || 0) < Number(pool.enabled || 0) : admin.signed_in === true
  const binary = admin.binary_found === true
  const circuitState = circuit.state === 'open' ? `open until ${circuit.open_until ? new Date(circuit.open_until * 1000).toLocaleTimeString() : 'later'}` : 'closed'
  const enabled = Number(pool?.enabled || 0)
  const available = Number(pool?.available || 0)
  const blocked = Number(pool?.blocked || 0)
  const exhausted = Number(pool?.exhausted || 0)
  const signedOutCount = Number(pool?.signed_out || 0)
  const attentionAccounts = poolAccounts.filter((account) => account.state === 'blocked' || account.state === 'exhausted' || account.last_error_code === 'signed_out' || account.last_error_code === 'network')
  const attentionNames = attentionAccounts.map((account) => `${account.alias} (${account.state === 'blocked' ? (account.block_reason === 'server_limit' ? 'server limit' : 'quota empty') : account.state === 'exhausted' ? 'quota empty' : account.last_error_code})`).join(', ')
  const totalLeftText = quota.known && quota.remaining != null && quota.limit != null ? `${quota.remaining} / ${quota.limit}` : 'Unknown'
  const resetText = shortTime(pool?.reset_at)
  const hasStoredPassword = (account: Raw) => account.has_password === true

  return (
    <div className="librarian-live-admin" style={{ display: 'grid', gap: 18 }}>
      <Panel title="Source Z live lookup">
        <p className="librarian-panel-lead">Live searches and downloads run through the local account pool. When an account hits a daily/server limit, the next available account is used automatically inside the same download job. Quota is tracked per account below.</p>
        {error && <p role="alert" style={{ marginTop: 10 }}>{error}</p>}
        <div className="librarian-switch-list" style={{ display: 'grid', gap: 14, marginTop: 16 }}>
          <Switch checked={searchOn} disabled={busy} onChange={(checked) => void save(checked ? { search_enabled: true } : { search_enabled: false, downloads_enabled: false })} label={searchOn ? 'Live search: ON' : 'Live search: OFF'} description={searchOn ? 'Disable live search' : 'Enable live search'} color="#0a6cff" />
          <Switch checked={downloadsOn} disabled={busy || !searchOn} onChange={(checked) => void save({ downloads_enabled: checked })} label={downloadsOn ? 'Live downloads: ON' : 'Live downloads: OFF'} description={downloadsOn ? 'Disable live downloads' : 'Enable live downloads'} color="#0a6cff" />
          <Switch checked={autoOn} disabled={busy} onChange={(checked) => void save({ auto_fallback: checked })} label={`Automatic fallback: ${autoOn ? 'ON' : 'OFF'}`} description={autoOn ? 'Disable automatic fallback' : 'Enable automatic fallback (off by default)'} color="#0a6cff" />
        </div>
        <div className="live-default-limit">
          <div>
            <strong>Default per-member daily live downloads</strong>
            <span className="librarian-muted">Applies to every member without a custom limit. Manage individual allowances in Admin &rarr; Members.</span>
          </div>
          <input type="number" min={0} max={1000} step={1} value={defaultLimitDraft} onChange={(e) => setDefaultLimitDraft(e.target.value)} aria-label="Default daily live downloads per member" />
          <GlassButton size="sm" material="tinted" disabled={busy} onClick={() => void saveDefaultLimit()}>Save default</GlassButton>
        </div>
        {!downloadsOn && searchOn && <p className="librarian-muted" style={{ marginTop: 10 }}>New live downloads are disabled. Queued live jobs will not start. A running live download may finish unless you cancel it.</p>}
      </Panel>

      <div className="librarian-stat-grid">
        <Panel className="librarian-stat" title="Accounts ready"><p className="librarian-stat-value">{available} / {enabled}</p><p className="librarian-muted">{blocked} blocked · {exhausted} empty · {signedOutCount} signed out</p></Panel>
        <Panel className="librarian-stat" title="Total downloads left"><p className="librarian-stat-value">{totalLeftText}</p><p className="librarian-muted">{quota.known ? 'usable now across ready accounts' : 'add or probe an account to read quota'}</p></Panel>
        <Panel className="librarian-stat" title="Needs attention"><p className="librarian-stat-value">{attentionAccounts.length}</p><p className="librarian-muted" title={attentionNames}>{attentionAccounts.length ? attentionNames : 'All accounts ready'}</p></Panel>
        <Panel className="librarian-stat" title="Next quota reset"><p className="librarian-stat-value live-reset-value">{resetText}</p><p className="librarian-muted">{blocked ? `${blocked} blocked slot${blocked === 1 ? '' : 's'} will retry after reset` : 'local estimate · no slots blocked'}</p></Panel>
      </div>

      <Panel title="Account pool & downloads left">
        <p className="librarian-panel-lead">Add any number of accounts. Each one signs in through the CLI in its own isolated data folder. E-mail and password are stored locally in plaintext in <span className="mono">data/zlib-accounts/account_pool.db</span>; passwords are never returned to the browser or written to the audit log.</p>
        {accountsError && <p role="alert" className="live-accounts-alert">{accountsError}</p>}

        <div className="live-accounts-add">
          <label className="live-accounts-field live-accounts-field--alias"><span>Alias <em>optional</em></span><input value={addAlias} onChange={(e) => setAddAlias(e.target.value)} placeholder="auto acctNN" maxLength={32} spellCheck={false} autoCapitalize="off" /></label>
          <label className="live-accounts-field live-accounts-field--email"><span>Email address</span><input type="email" value={addEmail} onChange={(e) => setAddEmail(e.target.value)} placeholder="name@example.com" autoComplete="off" spellCheck={false} /></label>
          <label className="live-accounts-field live-accounts-field--password"><span>Password</span><span className="live-accounts-pw"><input type={showPassword ? 'text' : 'password'} value={addPassword} onChange={(e) => setAddPassword(e.target.value)} placeholder="Account password" autoComplete="new-password" /><button type="button" className="live-accounts-eye" onClick={() => setShowPassword((v) => !v)} aria-label={showPassword ? 'Hide password' : 'Show password'} title={showPassword ? 'Hide password' : 'Show password'}>{showPassword ? 'Hide' : 'Show'}</button></span></label>
          <GlassButton size="md" material="tinted" className="live-accounts-submit" disabled={accountsBusy} onClick={() => void addAccount()}>{accountsBusy ? 'Working...' : 'Add & sign in'}</GlassButton>
        </div>

        <details className="live-accounts-bulk" open={bulkOpen} onToggle={(e) => setBulkOpen((e.currentTarget as HTMLDetailsElement).open)}>
          <summary>Bulk add several accounts (email,password per line)</summary>
          <textarea value={bulkText} onChange={(e) => setBulkText(e.target.value)} placeholder={'email1@example.com,password1\nemail2@example.com,password2'} rows={4} spellCheck={false} autoCapitalize="off" />
          <div className="live-accounts-bulk__actions">
            <span className="librarian-muted">Aliases are assigned automatically. No limit on the number of accounts.</span>
            <GlassButton size="sm" disabled={accountsBusy || !bulkText.trim()} onClick={() => void addBulk()}>{bulkProgress || 'Add all'}</GlassButton>
          </div>
        </details>

        <div className="live-accounts-toolbar">
          <div><strong>{enabled} enabled</strong><span className="librarian-muted"> · {available} ready · {blocked} blocked · {exhausted} empty{pool?.signed_out ? ` · ${pool.signed_out} signed out` : ''}</span></div>
          <div className="librarian-table-actions">
            <button type="button" className="live-account-action" disabled={accountsBusy || !enabled} onClick={() => void accountAction('probe-all')}>Probe all</button>
            <button type="button" className="live-account-action" disabled={accountsBusy || !enabled} onClick={() => void accountAction('reset-all')}>Reset all</button>
          </div>
        </div>

        {poolAccounts.length === 0 ? <p className="librarian-muted live-accounts-empty">No accounts in the pool yet. Add the first e-mail and password above.</p> : (
          <div className="librarian-table-scroll">
            <table className="librarian-table live-accounts-table">
              <thead><tr><th scope="col">Alias</th><th scope="col">Email</th><th scope="col">Status</th><th scope="col">Downloads left</th><th scope="col">Last activity</th><th scope="col">Actions</th></tr></thead>
              <tbody>
                {poolAccounts.map((account) => {
                  const status = accountStatus(account)
                  const quotaCell = downloadsLeft(account)
                  const alias = String(account.alias || '')
                  const activity = account.blocked_until
                    ? `blocked until ${shortTime(account.blocked_until)}`
                    : account.last_error_code
                      ? `${account.last_error_code}${account.last_error ? ` · ${String(account.last_error).slice(0, 80)}` : ''}`
                      : account.last_ok_at
                        ? `last OK ${shortTime(account.last_ok_at)}`
                        : account.quota_checked_at ? `checked ${shortTime(account.quota_checked_at)}` : 'not checked yet'
                  return (
                    <tr key={alias}>
                      <td><strong className="mono">{alias}</strong></td>
                      <td>{account.email ? <span className="live-accounts-email">{account.email}</span> : <span className="librarian-muted">session imported (no saved e-mail)</span>}</td>
                      <td><Chip tone={status.tone} dot>{status.label}</Chip></td>
                      <td>
                        <strong className="live-accounts-left">{quotaCell.left == null ? 'Unknown' : quotaCell.left}</strong>
                        <span className="librarian-table-secondary">{quotaCell.detail}</span>
                      </td>
                      <td><span className="librarian-table-secondary live-accounts-activity" title={String(account.last_error || '')}>{activity}</span></td>
                      <td>
                        <div className="librarian-table-actions live-accounts-actions">
                          <button type="button" className="live-account-action" disabled={accountsBusy} onClick={() => void accountAction('probe', alias)}>Probe</button>
                          <button type="button" className="live-account-action" disabled={accountsBusy} onClick={() => void accountAction('reset', alias)}>Reset</button>
                          {hasStoredPassword(account) && <button type="button" className="live-account-action" disabled={accountsBusy} onClick={() => void accountAction('relogin', alias)}>Re-login</button>}
                          <button type="button" className="live-account-action live-account-action--remove" disabled={accountsBusy} onClick={() => setRemoveAlias(alias)}>Remove</button>
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
        <p className="librarian-muted live-accounts-footnote">Downloads left shows usable quota. A server-blocked account shows 0 here even when its profile still reports a cached remainder. Next local reset estimate: {shortTime(pool?.reset_at)}.</p>
      </Panel>

      <Panel title="System details">
        <div className="live-system-grid">
          <div><span>Upstream CLI</span><strong>{binary ? `installed · ${admin.version || 'version unknown'}` : 'not found'}</strong></div>
          <div><span>Live source health</span><strong>{doctor.checked_at ? `${doctor.error ? 'unavailable' : 'reachable'} · checked ${timeAgo(doctor.checked_at)}` : 'not checked yet'}</strong></div>
          <div><span>Metadata cache</span><strong>{cache.queries ?? 0} queries · {cache.books ?? 0} books · {bytes(Number(cache.size_bytes || 0))}</strong></div>
          <div><span>Search circuit</span><strong>{circuitState}</strong></div>
        </div>
        <p className="librarian-muted" style={{ marginTop: 10 }}>Technical diagnostics moved here to keep the top row focused on account readiness and remaining downloads.</p>
      </Panel>

      {!signedIn && (
        <Panel title="Sign-in needed">
          <p>Add a working account above, or run the upstream login command in a terminal as the same operator account used by the Library.</p>
        </Panel>
      )}

      <Panel title="Actions">
        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
          <GlassButton size="md" material="tinted" disabled={busy} onClick={() => void check()}>{busy ? 'Checking live source...' : 'Check live source now'}</GlassButton>
          <GlassButton size="md" material="tinted" className="bg-[#fde7ea] text-[#8f1f30]" disabled={busy} onClick={() => setClearOpen(true)}>Clear live metadata cache</GlassButton>
        </div>
        <p className="librarian-muted" style={{ marginTop: 10 }}>Diagnostics show classified events only. Account passwords are never shown; raw member queries are not shown.</p>
      </Panel>

      <Panel title="Recent live-source events">
        {events.length === 0 ? <p className="librarian-muted">No live-source events recorded.</p> : (
          <div className="librarian-mini-list">
            {events.map((event, index) => (
              <div className="librarian-mini-row" key={`${event.ts}-${index}`}>
                <div className="librarian-mini-main"><strong>{event.operation || 'event'}</strong> · {event.exit_class || event.outcome || '-'}{event.result_count != null ? ` · ${event.result_count} results` : ''}{event.duration_ms != null ? ` · ${event.duration_ms} ms` : ''}</div>
                <span className="librarian-muted">{eventTime(event.ts)}</span>
              </div>
            ))}
          </div>
        )}
      </Panel>

      <GlassDialog open={clearOpen} onOpenChange={setClearOpen}>
        <GlassDialogContent className="librarian-dialog">
          <GlassDialogTitle>Clear live metadata cache</GlassDialogTitle>
          <GlassDialogDescription>Clear saved live searches and metadata? Verified downloaded files will not be deleted.</GlassDialogDescription>
          <GlassDialogFooter>
            <GlassDialogClose>Keep cache</GlassDialogClose>
            <GlassButton material="tinted" className="bg-[#d0263d] text-white" disabled={busy} onClick={() => void clearCache()}>Clear cache</GlassButton>
          </GlassDialogFooter>
        </GlassDialogContent>
      </GlassDialog>

      <GlassDialog open={removeAlias != null} onOpenChange={(open) => { if (!open) setRemoveAlias(null) }}>
        <GlassDialogContent className="librarian-dialog">
          <GlassDialogTitle>Remove {removeAlias || 'account'}?</GlassDialogTitle>
          <GlassDialogDescription>This removes the pool row, the saved e-mail/password and the account&apos;s isolated zlib session folder. Downloaded books are not affected.</GlassDialogDescription>
          <GlassDialogFooter>
            <GlassDialogClose>Keep account</GlassDialogClose>
            <GlassButton material="tinted" className="bg-[#d0263d] text-white" disabled={accountsBusy} onClick={() => { if (removeAlias) void removeAccount(removeAlias) }}>Remove account</GlassButton>
          </GlassDialogFooter>
        </GlassDialogContent>
      </GlassDialog>
    </div>
  )
}

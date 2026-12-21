import { useCallback, useEffect, useState } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { Switch } from '@/components/liquid-glass/controls/Switch'
import { toast } from '@/app/toast'
import { GlassDialog, GlassDialogClose, GlassDialogContent, GlassDialogDescription, GlassDialogFooter, GlassDialogTitle } from '@/components/liquid-glass/glass-dialog'
import { Panel } from '@/ui/kit'

type Raw = Record<string, any>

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
  try { data = await res.json() } catch { /* ignore */ }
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
  if (!ts) return '—'
  return new Date(ts * 1000).toLocaleString()
}

export function LiveAdminPage() {
  const [admin, setAdmin] = useState<Raw | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [clearOpen, setClearOpen] = useState(false)

  const refresh = useCallback(async () => {
    setLoading(true); setError(null)
    try { setAdmin(await adminApi('GET', '/admin/live')) }
    catch (err) { setError((err as Error).message) }
    finally { setLoading(false) }
  }, [])

  useEffect(() => { void refresh() }, [refresh])

  const save = useCallback(async (patch: Raw, success = 'Live-source settings saved.') => {
    setBusy(true); setError(null)
    try {
      const next = await adminApi('POST', '/admin/live', patch)
      setAdmin(next); toast.success(success)
    } catch (err) { setError('Settings could not be saved. ' + (err as Error).message) }
    finally { setBusy(false) }
  }, [])

  const check = useCallback(async () => {
    setBusy(true); setError(null)
    try { setAdmin(await adminApi('POST', '/admin/live/check')); toast.success('Live source check complete.') }
    catch (err) { setError((err as Error).message) }
    finally { setBusy(false) }
  }, [])

  const clearCache = useCallback(async () => {
    setBusy(true); setError(null); setClearOpen(false)
    try { setAdmin(await adminApi('POST', '/admin/live/clear-cache')); toast.success('Live metadata cache cleared.') }
    catch (err) { setError((err as Error).message) }
    finally { setBusy(false) }
  }, [])

  if (loading && !admin) return <Panel title="Source Z live lookup"><p role="status">Loading live lookup settings…</p></Panel>
  if (!admin) return <Panel title="Source Z live lookup"><p role="alert">{error || 'Live lookup settings are not available.'}</p><GlassButton onClick={() => void refresh()}>Try again</GlassButton></Panel>

  const flags: Raw = admin.flags || {}
  const searchOn = flags.search_enabled === true
  const downloadsOn = flags.downloads_enabled === true
  const autoOn = flags.auto_fallback === true
  const quota: Raw = admin.quota || {}
  const doctor: Raw = admin.last_doctor || {}
  const cache: Raw = admin.cache || {}
  const circuit: Raw = admin.circuit || {}
  const events: Raw[] = Array.isArray(admin.events) ? admin.events : []
  const signedIn = admin.signed_in === true
  const binary = admin.binary_found === true
  const circuitState = circuit.state === 'open' ? `open until ${circuit.open_until ? new Date(circuit.open_until * 1000).toLocaleTimeString() : 'later'}` : 'closed'

  return (
    <div className="librarian-live-admin" style={{ display: 'grid', gap: 18 }}>
      <Panel title="Source Z live lookup">
        <p className="librarian-panel-lead">Live searches send member queries through the library’s Source Z account. Results are cached locally; normal logs contain a query hash, not the words.</p>
        {error && <p role="alert" style={{ marginTop: 10 }}>{error}</p>}
        <div className="librarian-switch-list" style={{ display: 'grid', gap: 14, marginTop: 16 }}>
          <Switch checked={searchOn} disabled={busy} onChange={(checked) => void save(checked ? { search_enabled: true } : { search_enabled: false, downloads_enabled: false })} label={searchOn ? 'Live search: ON' : 'Live search: OFF'} description={searchOn ? 'Disable live search' : 'Enable live search'} color="#0a6cff" />
          <Switch checked={downloadsOn} disabled={busy || !searchOn} onChange={(checked) => void save({ downloads_enabled: checked })} label={downloadsOn ? 'Live downloads: ON' : 'Live downloads: OFF'} description={downloadsOn ? 'Disable live downloads' : 'Enable live downloads'} color="#0a6cff" />
          <Switch checked={autoOn} disabled={busy} onChange={(checked) => void save({ auto_fallback: checked })} label={`Automatic fallback: ${autoOn ? 'ON' : 'OFF'}`} description={autoOn ? 'Disable automatic fallback' : 'Enable automatic fallback (off by default)'} color="#0a6cff" />
        </div>
        {!downloadsOn && searchOn && <p className="librarian-muted" style={{ marginTop: 10 }}>New live downloads are disabled. Queued live jobs will not start. A running live download may finish unless you cancel it.</p>}
      </Panel>

      <div className="librarian-stat-grid">
        <Panel className="librarian-stat" title="Upstream CLI"><p className="librarian-stat-value">{binary ? `installed · ${admin.version || 'version unknown'}` : 'not found'}</p></Panel>
        <Panel className="librarian-stat" title="Live source sign-in"><p className="librarian-stat-value">{signedIn ? 'ready' : admin.signed_in === null ? 'unknown' : 'needed'}</p></Panel>
        <Panel className="librarian-stat" title="Live source health"><p className="librarian-stat-value">{doctor.checked_at ? `${doctor.error ? 'unavailable' : 'reachable'} · checked ${timeAgo(doctor.checked_at)}` : 'not checked'}</p></Panel>
        <Panel className="librarian-stat" title="Allowance"><p className="librarian-stat-value">{quota.known && quota.remaining != null && quota.limit != null ? `${quota.remaining} remaining of ${quota.limit}` : 'unknown'}</p></Panel>
        <Panel className="librarian-stat" title="Cache"><p className="librarian-stat-value">{cache.queries ?? 0} queries · {cache.books ?? 0} books · {bytes(Number(cache.size_bytes || 0))}</p><p className="librarian-muted">Expired metadata remains available until you clear the cache.</p></Panel>
        <Panel className="librarian-stat" title="Search circuit"><p className="librarian-stat-value">{circuitState}</p></Panel>
      </div>

      {!signedIn && (
        <Panel title="Sign-in needed">
          <p>Run the upstream login command in a terminal as the same operator account used by the Library. The Library never collects the password.</p>
        </Panel>
      )}

      <Panel title="Actions">
        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
          <GlassButton size="md" material="tinted" disabled={busy} onClick={() => void check()}>{busy ? 'Checking live source…' : 'Check live source now'}</GlassButton>
          <GlassButton size="md" material="tinted" className="bg-[#fde7ea] text-[#8f1f30]" disabled={busy} onClick={() => setClearOpen(true)}>Clear live metadata cache</GlassButton>
        </div>
        <p className="librarian-muted" style={{ marginTop: 10 }}>Diagnostics show classified events only. Account details and raw queries are not shown.</p>
      </Panel>

      <Panel title="Recent live-source events">
        {events.length === 0 ? <p className="librarian-muted">No live-source events recorded.</p> : (
          <div className="librarian-mini-list">
            {events.map((event, index) => (
              <div className="librarian-mini-row" key={`${event.ts}-${index}`}>
                <div className="librarian-mini-main"><strong>{event.operation || 'event'}</strong> · {event.exit_class || event.outcome || '—'}{event.result_count != null ? ` · ${event.result_count} results` : ''}{event.duration_ms != null ? ` · ${event.duration_ms} ms` : ''}</div>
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
    </div>
  )
}

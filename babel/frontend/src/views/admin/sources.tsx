import { useCallback, useEffect, useState } from 'react'
import { GlassButton } from '@/components/liquid-glass'
import { toast } from '@/app/toast'
import { AD } from '@/copy/admin'
import { LZ, MC } from '@/library/live-copy'
import type { CopiesFlags, CopiesHost, LiveFlags, LiveHost } from '@/library/live-types'
import { soonStamp } from '@/library/time'
import { send } from '@/proto/store'
import { ConfirmDialog } from '@/ui/ConfirmDialog'
import { Chip, Empty, Facts, Panel, Stamp, TextArea, TextField, type ChipTone } from '@/ui/kit'
import { copiesFacts, CopiesSwitches, hostFacts, LiveSwitches, SourceChip } from '@/ui/LiveControls'
import { MoreMenu } from '@/ui/MoreMenu'
import { DeepIndexPanel, type DeepHost } from './deep-index'

type Account = {
  alias: string
  email?: string
  state: string
  block_reason?: string
  quota_known?: boolean
  limit?: number | null
  used?: number | null
  remaining?: number | null
  has_password?: boolean
  blocked_until?: string | null
  last_ok_at?: string | null
  last_error_code?: string | null
  last_error?: string | null
}
type Pool = { enabled: number; available: number; quota_known: number; remaining?: number | null; limit?: number | null; reset_at?: string | null; accounts: Account[] }

const SZ = AD.sourcez
const H = LZ.host
const PATH = '/api/v2/admin/live'
const COPIES_PATH = '/api/v2/admin/manycopies'
const DEEP_PATH = '/api/v2/admin/deep-index'
const SHOWN = 12
const time = (value?: string | null) => (value ? Date.parse(value) : 0)

const ATTENTION: Record<string, { label: string; tone: ChipTone }> = {
  server_limit: { label: SZ.serverLimit, tone: 'warn' },
  blocked: { label: SZ.quotaEmpty, tone: 'warn' },
  exhausted: { label: SZ.quotaEmpty, tone: 'warn' },
  signed_out: { label: SZ.signedOut, tone: 'crit' },
  network: { label: SZ.networkError, tone: 'crit' },
}

function lookOf(account: Account): { label: string; tone: ChipTone } | null {
  if (account.state === 'disabled') return { label: SZ.disabled, tone: 'neutral' }
  return ATTENTION[account.block_reason ?? ''] ?? ATTENTION[account.state] ?? ATTENTION[account.last_error_code ?? ''] ?? null
}

function downloadsLeft(account: Account): string {
  if (!account.quota_known || account.limit == null) return '—'
  const left = lookOf(account) ? 0 : Math.max(0, account.remaining ?? account.limit - (account.used ?? 0))
  return `${left} / ${account.limit}`
}

type Open = 'add' | 'several' | { clear: string } | { remove: string } | null
type Event = { source: string; at: number; what: string; how: string }

const toldOf = (operation = '', how?: string, results?: number | null, ms?: number | null) => ({
  what: SZ.operation[operation] ?? operation,
  how: [how, results != null && SZ.results(results), ms != null && `${ms} ms`].filter((part) => part && part !== 'ok').join(' · '),
})

function happened(live: LiveHost | null, copies: CopiesHost | null, deep: DeepHost | null): Event[] {
  return [
    ...(live?.events ?? []).map((event) => ({ source: H.title, at: event.ts * 1000, ...toldOf(event.operation, event.exit_class ?? event.outcome, event.result_count, event.duration_ms) })),
    ...(copies?.events ?? []).map((event) => ({ source: MC.title, at: event.at * 1000, ...toldOf(event.op, event.exit_class, event.rows, event.duration_ms) })),
    ...(deep?.events ?? []).map((event) => ({ source: AD.deep.title, at: Date.parse(event.at), ...toldOf('search', AD.deep.outcome[event.outcome] ?? event.outcome, event.results, event.duration_ms) })),
  ].sort((a, b) => b.at - a.at).slice(0, SHOWN)
}

export function SourcesPage() {
  const [live, setLive] = useState<LiveHost | null>(null)
  const [pool, setPool] = useState<Pool | null>(null)
  const [copies, setCopies] = useState<CopiesHost | null>(null)
  const [deep, setDeep] = useState<DeepHost | null>(null)
  const [failed, setFailed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [open, setOpen] = useState<Open>(null)

  const load = useCallback(async () => {
    setFailed(false)
    const got = await Promise.allSettled([send(PATH, 'GET').then(setLive), send(`${PATH}/accounts`, 'GET').then(setPool), send(COPIES_PATH, 'GET').then(setCopies), send(DEEP_PATH, 'GET').then(setDeep)])
    setFailed(got[0].status === 'rejected' && got[2].status === 'rejected')
  }, [])
  useEffect(() => { void load() }, [load])

  const run = async <T,>(work: Promise<T>, show: (answer: T) => void, done?: string) => {
    setBusy(true)
    try {
      show(await work)
      if (done) toast.success(done)
    } catch (failure) {
      toast.error((failure as Error).message)
      throw failure
    } finally { setBusy(false) }
  }
  const quietly = (work: Promise<unknown>) => void work.catch(() => {})

  if (!live && !copies) {
    return <Panel>{failed ? <Empty title={H.unavailable} action={<GlassButton size="md" onClick={() => void load()}>{SZ.tryAgain}</GlassButton>} /> : <Empty title={H.loading} />}</Panel>
  }

  const accounts = pool?.accounts ?? []
  const attention = accounts.filter(lookOf).length
  const events = happened(live, copies, deep)
  const save = (patch: Partial<LiveFlags>) => run(send(PATH, 'POST', patch), (next: LiveHost | LiveFlags) => setLive((now) => ('flags' in next ? next : now && { ...now, flags: next })), H.saved)
  const saveCopies = (patch: Partial<CopiesFlags>) => run(send(COPIES_PATH, 'POST', patch), setCopies, H.saved)
  const saveDeep = (patch: Partial<DeepHost['flags']>) => run(send(DEEP_PATH, 'POST', patch), setDeep, H.saved)
  const account = (path: string, done: string, method = 'POST') => run(send(`${PATH}/accounts${path}`, method, method === 'POST' ? {} : undefined), setPool, done)
  const menu = (name: string, path: string, show: (answer: LiveHost & CopiesHost) => void) => (
    <MoreMenu
      label={AD.common.more(name)}
      disabled={busy}
      entries={[
        { label: H.check, onSelect: () => quietly(run(send(`${path}/check`, 'POST', {}), show, H.checked).then(load)) },
        '-',
        { label: H.clearCache, onSelect: () => setOpen({ clear: path }), destructive: true },
      ]}
    />
  )

  return (
    <>
      <div className="pair pair--top">
        {live && (
          <Panel title={H.title} actions={<><SourceChip flags={live.flags} isPaused={live.circuit?.state === 'open'} />{menu(H.title, PATH, setLive)}</>}>
            <LiveSwitches flags={live.flags} busy={busy} onSave={(patch) => save(patch).catch(() => {})} />
            <Facts rows={hostFacts(live)} />
          </Panel>
        )}
        {copies && (
          <Panel title={MC.title} actions={<><SourceChip flags={copies.flags} isPaused={copies.circuit?.state === 'open'} />{menu(MC.title, COPIES_PATH, setCopies)}</>}>
            <CopiesSwitches flags={copies.flags} busy={busy} onSave={(patch) => saveCopies(patch).catch(() => {})} />
            <Facts rows={copiesFacts(copies)} />
          </Panel>
        )}
      </div>
      <Panel
        title={SZ.accounts}
        actions={(
          <>
            <GlassButton size="md" onClick={() => setOpen('add')}>{SZ.add}</GlassButton>
            <MoreMenu
              label={AD.common.more(SZ.accounts)}
              disabled={busy}
              entries={[
                { label: SZ.addSeveral, onSelect: () => setOpen('several') },
                '-',
                { label: SZ.probeAll, onSelect: () => quietly(account('/probe-all', SZ.probed)), disabled: !accounts.length },
                { label: SZ.resetAll, onSelect: () => quietly(account('/reset-all', SZ.reset)), disabled: !accounts.length },
              ]}
            />
          </>
        )}
      >
        {accounts.length > 0 && (
          <dl className="librarian-sums">
            <div><dt>{SZ.ready}</dt><dd>{`${pool?.available} / ${pool?.enabled}`}</dd></div>
            <div><dt>{SZ.left}</dt><dd>{pool?.quota_known && pool.remaining != null ? `${pool.remaining} / ${pool.limit}` : '—'}</dd></div>
            <div data-tone={attention ? 'warn' : undefined}><dt>{SZ.attention}</dt><dd>{attention}</dd></div>
            <div><dt>{SZ.resets}</dt><dd>{soonStamp(time(pool?.reset_at))}</dd></div>
          </dl>
        )}
        {accounts.length === 0 ? <Empty title={SZ.noAccounts} /> : (
          <div className="librarian-table-scroll">
            <table className="librarian-table">
              <thead><tr><th scope="col">{SZ.account}</th><th scope="col">{SZ.status}</th><th scope="col">{SZ.left}</th><th scope="col">{SZ.lastUsed}</th><th /></tr></thead>
              <tbody>
                {accounts.map((entry) => {
                  const look = lookOf(entry)
                  const at = `/${encodeURIComponent(entry.alias)}`
                  return (
                    <tr key={entry.alias}>
                      <td><span className="item-cell"><span className="item-cell__text"><span className="item-cell__title">{entry.alias}</span>{entry.email && <span className="item-cell__kind">{entry.email}</span>}</span></span></td>
                      <td>{look ? <Chip tone={look.tone} dot title={entry.last_error ?? undefined}>{look.label}</Chip> : <Chip tone="good" dot>{SZ.readyChip}</Chip>}</td>
                      <td data-label={SZ.left}>{downloadsLeft(entry)}</td>
                      <td>{entry.blocked_until ? <>{SZ.until} <Stamp at={time(entry.blocked_until)} /></> : <Stamp at={time(entry.last_ok_at)} />}</td>
                      <td>
                        <MoreMenu
                          label={AD.common.more(entry.alias)}
                          disabled={busy}
                          row
                          entries={[
                            { label: SZ.probe, onSelect: () => quietly(account(`${at}/probe`, SZ.probed)) },
                            { label: SZ.resetOne, onSelect: () => quietly(account(`${at}/reset`, SZ.reset)) },
                            !!entry.has_password && { label: SZ.signInAgain, onSelect: () => quietly(account(`${at}/relogin`, SZ.signedIn)) },
                            '-',
                            { label: SZ.remove, onSelect: () => setOpen({ remove: entry.alias }), destructive: true },
                          ]}
                        />
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
      {deep && <DeepIndexPanel host={deep} busy={busy} onSave={(patch) => saveDeep(patch).catch(() => {})} />}
      <Panel title={AD.overview.activity}>
        {events.length === 0 ? <Empty title={AD.overview.noActivity} /> : (
          <div className="librarian-activity">
            {events.map((event) => (
              <div className="librarian-activity__row librarian-activity__row--from" key={`${event.source}-${event.at}`}>
                <strong>{event.what}</strong>
                <span>{event.source}</span>
                <span>{event.how}</span>
                <Stamp at={event.at} />
              </div>
            ))}
          </div>
        )}
      </Panel>
      {open === 'add' && <AddAccount onClose={() => setOpen(null)} onAdded={setPool} />}
      {open === 'several' && <AddSeveral onClose={() => setOpen(null)} onAdded={setPool} />}
      {open && typeof open === 'object' && 'clear' in open && <ConfirmDialog title={H.clearTitle} text={H.clearText} confirm={H.clear} onClose={() => setOpen(null)} onConfirm={() => run(send(`${open.clear}/clear-cache`, 'POST', {}), () => {}, H.cleared).then(load)} />}
      {open && typeof open === 'object' && 'remove' in open && <ConfirmDialog title={SZ.removeTitle(open.remove)} text={SZ.removeText} confirm={SZ.remove} onClose={() => setOpen(null)} onConfirm={() => account(`/${encodeURIComponent(open.remove)}?purge=1`, SZ.removed, 'DELETE')} />}
    </>
  )
}

type AddProps = { onClose: () => void; onAdded: (pool: Pool) => void }

const addAccount = (entry: { alias?: string; email: string; password: string }): Promise<Pool> => send(`${PATH}/accounts`, 'POST', entry)

function AddAccount({ onClose, onAdded }: AddProps) {
  const [alias, setAlias] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const add = async () => {
    setError(null)
    try {
      onAdded(await addAccount({ alias: alias.trim().toLowerCase() || undefined, email: email.trim(), password }))
      toast.success(SZ.added(1))
    } catch (failure) {
      setError((failure as Error).message)
      throw failure
    }
  }
  return (
    <ConfirmDialog form title={SZ.addTitle} confirm={SZ.add} disabled={!email.includes('@') || !password} onConfirm={add} onClose={onClose}>
      <TextField label={SZ.email} name="pool-email" type="email" value={email} onChange={setEmail} autoComplete="off" />
      <TextField label={SZ.password} name="pool-password" type="password" value={password} onChange={setPassword} autoComplete="new-password" error={error} />
      <TextField label={SZ.name} name="pool-alias" value={alias} onChange={setAlias} placeholder={SZ.automatic} autoComplete="off" />
      <p className="file-note">{SZ.plainText}</p>
    </ConfirmDialog>
  )
}

function AddSeveral({ onClose, onAdded }: AddProps) {
  const [text, setText] = useState('')
  const [progress, setProgress] = useState('')
  const [error, setError] = useState<string | null>(null)
  const lines = text.split(/\r?\n/).map((line) => line.trim()).filter(Boolean)
  const add = async () => {
    const entries = lines.map((line) => ({ email: line.slice(0, line.indexOf(',')).trim(), password: line.slice(line.indexOf(',') + 1) }))
    const bad = lines.findIndex((line, i) => line.indexOf(',') < 1 || !entries[i].password)
    if (bad >= 0) {
      setError(SZ.badLine(bad + 1))
      throw new Error('line')
    }
    setError(null)
    const left: string[] = []
    for (const [i, entry] of entries.entries()) {
      setProgress(SZ.adding(i + 1, entries.length))
      try { onAdded(await addAccount(entry)) } catch { left.push(lines[i]) }
    }
    setProgress('')
    if (entries.length > left.length) toast.success(SZ.added(entries.length - left.length))
    if (left.length) {
      setText(left.join('\n'))
      setError(SZ.notAdded(left.length))
      throw new Error('left')
    }
  }
  return (
    <ConfirmDialog form title={SZ.addSeveral} confirm={SZ.add} disabled={!lines.length} onConfirm={add} onClose={onClose}>
      <TextArea label={SZ.oneEach} name="pool-several" value={text} onChange={setText} placeholder={'name@example.com,password'} rows={5} />
      {(progress || error) && <p className={error ? 'fld__error' : 'file-note'} role="status">{progress || error}</p>}
      <p className="file-note">{SZ.plainText}</p>
    </ConfirmDialog>
  )
}

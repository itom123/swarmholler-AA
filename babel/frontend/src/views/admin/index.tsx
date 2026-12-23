import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { GlassActionButton, GlassButton, GlassTabs } from '@/components/liquid-glass'
import { GlassDialog, GlassDialogClose, GlassDialogContent, GlassDialogDescription, GlassDialogFooter, GlassDialogTitle } from '@/components/liquid-glass/glass-dialog'
import { GlassDropdownMenu, GlassDropdownMenuContent, GlassDropdownMenuItem, GlassDropdownMenuSeparator, GlassDropdownMenuTrigger } from '@/components/liquid-glass/glass-dropdown-menu'
import { GlassSelect } from '@/components/liquid-glass/glass-select'
import { Checkbox } from '@/components/liquid-glass/controls/Checkbox'
import { Switch } from '@/components/liquid-glass/controls/Switch'
import { A, navigate } from '@/app/router'
import { toast } from '@/app/toast'
import { AD } from '@/copy/admin'
import { usePaged } from '@/library/paging'
import { ItemFinder, useItemFinder } from '@/ui/ItemFinder'
import { ListPager } from '@/ui/ListPager'
import { actions, formatDate, formatSize, KIND_LABEL, useStore, userById, type Item, type Job, type Kind, type Mail, type MailTemplate, type Role, type Settings, type User, type WaitlistRequest, type WorkerState } from '@/proto/store'
import { Avatar, Chip, Empty, Facts, Monogram, Notice, PageHead, Panel, Stamp, TextArea, TextField } from '@/ui/kit'
import { dayStamp, fullStamp, monthStamp, stamp } from '@/library/time'
import { FILES } from '@/copy/files'
import { runEach, useSelection, type Selection } from '@/library/file-actions'
import { SelectBox, SelectionBar, useFileActions, type Moderation } from '@/ui/FileActions'
import { DatabaseStudio } from '@/views/studio'
import { LiveAdminPage } from './LiveAdmin'
import './admin.css'

const NAV = [
  { value: 'overview', label: AD.nav.overview, path: '/admin' },
  { value: 'waitlist', label: AD.nav.waitlist, path: '/admin/waitlist' },
  { value: 'members', label: AD.nav.members, path: '/admin/users' },
  { value: 'items', label: AD.nav.items, path: '/admin/items' },
  { value: 'database', label: AD.nav.database, path: '/admin/database' },
  { value: 'worker', label: AD.nav.worker, path: '/admin/worker' },
  { value: 'sourcez', label: 'Source Z', path: '/admin/sourcez' },
  { value: 'settings', label: AD.nav.settings, path: '/admin/settings' },
] as const

type DialogState =
  | { kind: 'approve'; request: WaitlistRequest; resend?: boolean }
  | { kind: 'reject'; request: WaitlistRequest }
  | { kind: 'direct' }
  | { kind: 'member-status'; user: User; next: User['status'] }
  | { kind: 'grant-admin'; user: User }
  | { kind: 'remove-admin'; user: User }
  | { kind: 'reset'; user: User }
  | { kind: 'live-limit'; user: User }
  | { kind: 'item'; item: Item; action: 'unpublish' | 'restore_public' | 'remove' }
  | { kind: 'retry'; item: Item }
  | { kind: 'save-settings' }
  | { kind: 'mail-preview'; mail: Mail }

const TEMPLATE_NAMES: Record<MailTemplate, string> = {
  email_verification: 'Email verification',
  waitlist_received: 'Waiting-list received',
  admin_new_request: 'New waiting-list request',
  waitlist_approved: 'Waiting-list approved',
  waitlist_rejected: 'Waiting-list rejected',
  password_reset: 'Password reset',
  welcome: 'Welcome',
}

function toneForJob(state: WorkerState): 'neutral' | 'accent' | 'good' | 'warn' | 'crit' {
  if (state === 'succeeded') return 'good'
  if (state === 'needs_review') return 'warn'
  if (state === 'failed') return 'crit'
  if (state === 'extracting' || state === 'enriching') return 'accent'
  return 'neutral'
}

function jobLabel(state: WorkerState): string {
  if (state === 'needs_review') return AD.states.needsReview
  if (state === 'succeeded') return AD.states.succeeded
  return AD.states[state]
}

function userName(users: User[], id: number): string {
  return users.find((user) => user.id === id)?.displayName ?? AD.symbols.dash
}

function stateLabel(state: User['status']): string {
  return state === 'active' ? AD.states.active : AD.states.suspended
}

function transportLabel(value: Settings['mailTransport']): string {
  return value ? value : AD.settings.notConfigured
}

function formatAttempts(job: Job): string {
  return `${job.attempts}/${job.maxAttempts}`
}

function copyToClipboard(value: string, success: string = AD.toasts.copied) {
  void navigator.clipboard?.writeText(value).then(() => toast.success(success))
}

function invitationLink(request: WaitlistRequest): string {
  return request.invitation ? `<PUBLIC_ORIGIN>/register?token=${request.invitation.token}` : ''
}

function DialogShell({
  open,
  onOpenChange,
  title,
  description,
  children,
  footer,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: ReactNode
  description?: ReactNode
  children?: ReactNode
  footer: ReactNode
}) {
  return (
    <GlassDialog open={open} onOpenChange={onOpenChange}>
      <GlassDialogContent className="librarian-dialog">
        <GlassDialogTitle>{title}</GlassDialogTitle>
        {description && <GlassDialogDescription>{description}</GlassDialogDescription>}
        {children}
        <GlassDialogFooter>{footer}</GlassDialogFooter>
      </GlassDialogContent>
    </GlassDialog>
  )
}

export function AdminArea({ section }: { section: string }) {
  const waitlist = useStore((s) => s.waitlist)
  const users = useStore((s) => s.users)
  const items = useStore((s) => s.items)
  const settings = useStore((s) => s.settings)
  const worker = useStore((s) => s.worker)
  const outbox = useStore((s) => s.outbox)
  const audit = useStore((s) => s.audit)
  const pendingCount = useMemo(() => waitlist.filter((request) => request.status === 'pending').length, [waitlist])
  const navOptions = useMemo(() => NAV.map((item) => ({ value: item.value, label: item.value === 'waitlist' && pendingCount ? AD.nav.pending(pendingCount) : item.label })), [pendingCount])
  const active = NAV.find((item) => item.path === `/admin/${section}` || item.value === section)?.value ?? 'overview'
  useEffect(() => {
    const frame = requestAnimationFrame(() => {
      const wrap = document.querySelector<HTMLElement>('.librarian-tabs-wrap')
      const tab = wrap?.querySelector<HTMLElement>('[role="radio"][aria-checked="true"]')
      if (!wrap || !tab) return
      const w = wrap.getBoundingClientRect()
      const t = tab.getBoundingClientRect()
      if (t.left < w.left || t.right > w.right - 32) wrap.scrollLeft += t.left - w.left - 16
    })
    return () => cancelAnimationFrame(frame)
  }, [active])

  return (
    <div className="librarian-shell">
      <PageHead label={AD.head.label} title={NAV.find((item) => item.value === active)?.label ?? AD.head.overview} lead={leadFor(active)} />
      <div className="librarian-tabs-wrap">
        <GlassTabs
          aria-label={AD.nav.aria}
          value={active}
          onValueChange={(value) => navigate(NAV.find((item) => item.value === value)?.path ?? '/admin')}
          options={navOptions}
          size="md"
          className="librarian-tabs"
        />
      </div>
      <div className="librarian-content">
        {active === 'overview' && <Overview waitlist={waitlist} users={users} items={items} settings={settings} worker={worker} audit={audit} />}
        {active === 'waitlist' && <WaitlistPage waitlist={waitlist} settings={settings} />}
        {active === 'members' && <MembersPage users={users} items={items} />}
        {active === 'items' && <ItemsPage items={items} users={users} settings={settings} />}
        {active === 'database' && <DatabaseStudio />}
        {active === 'worker' && <WorkerPage items={items} worker={worker} settings={settings} />}
        {active === 'sourcez' && <LiveAdminPage />}
        {active === 'settings' && <SettingsPage settings={settings} outbox={outbox} />}
      </div>
    </div>
  )
}

function leadFor(section: string): string {
  if (section === 'waitlist') return AD.waitlist.lead
  if (section === 'members') return AD.members.lead
  if (section === 'items') return AD.items.lead
  if (section === 'worker') return AD.worker.lead
  if (section === 'sourcez') return 'Live lookup from the Source Z catalogue through the library account. Settings are librarian-only.'
  if (section === 'settings') return AD.settings.lead
  if (section === 'database') return AD.database.lead
  return AD.overview.lead
}

function Overview({ waitlist, users, items, settings, worker, audit }: { waitlist: WaitlistRequest[]; users: User[]; items: Item[]; settings: Settings; worker: { online: boolean; lastHeartbeat: number }; audit: { id: number; actor: string; action: string; target: string; at: number }[] }) {
  const pending = useMemo(() => waitlist.filter((request) => request.status === 'pending'), [waitlist])
  const live = useMemo(() => items.filter((item) => item.deletedAt === null), [items])
  const publicItems = live.filter((item) => item.visibility === 'public')
  const privateItems = live.filter((item) => item.visibility === 'private')
  const queued = live.filter((item) => item.job.state === 'queued').length
  const running = live.filter((item) => item.job.state === 'extracting' || item.job.state === 'enriching').length
  const failed = live.filter((item) => item.job.state === 'failed' || item.job.state === 'needs_review').length
  const used = live.reduce((sum, item) => sum + item.file.size, 0)
  const total = users.length * settings.quotaGiB * 1024 * 1024 * 1024
  const ratio = total > 0 ? Math.min(100, (used / total) * 100) : 0

  return (
    <>
      <div className="librarian-stat-grid">
        <Panel className="librarian-stat" title={AD.overview.pendingRequests}>
          <div className="librarian-stat-value">{pending.length}</div>
          <A className="librarian-inline-link" to="/admin/waitlist">{AD.actions.review}</A>
        </Panel>
        <Panel className="librarian-stat" title={AD.overview.members}>
          <div className="librarian-stat-value">{users.length}</div>
          <A className="librarian-inline-link" to="/admin/users">{AD.nav.members}</A>
        </Panel>
        <Panel className="librarian-stat" title={AD.overview.publishedItems}>
          <div className="librarian-stat-value">{publicItems.length}</div>
          <A className="librarian-inline-link" to="/admin/items">{AD.states.public}</A>
        </Panel>
        <Panel className="librarian-stat" title={AD.overview.privateItems}>
          <div className="librarian-stat-value">{privateItems.length}</div>
          <A className="librarian-inline-link" to="/admin/items">{AD.states.private}</A>
        </Panel>
        <Panel className="librarian-stat librarian-stat--wide" title={AD.overview.worker}>
          <div className="librarian-stat-status"><Chip tone={worker.online ? 'good' : 'crit'} dot>{worker.online ? AD.states.online : AD.states.offline}</Chip></div>
          <p className="librarian-muted">{AD.overview.workerHeartbeat(stamp(worker.lastHeartbeat))}</p>
          <p className="librarian-muted">{AD.overview.queue(queued, running, failed)}</p>
        </Panel>
        <Panel className="librarian-stat librarian-stat--wide" title={AD.overview.storage}>
          <div className="librarian-storage-line"><strong>{formatSize(used)}</strong><span>{AD.overview.storageOf(formatSize(used), formatSize(total))}</span></div>
          <div className="librarian-meter" role="meter" aria-label={AD.overview.storage} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(ratio)}><span style={{ width: `${ratio}%` }} /></div>
          <p className="librarian-muted">{AD.overview.storageHint}</p>
        </Panel>
      </div>

      <div className="librarian-two-col">
        <Panel title={AD.overview.recentRequests} actions={<GlassButton size="sm" onClick={() => navigate('/admin/waitlist')}>{AD.actions.review}</GlassButton>}>
          {pending.length === 0 ? <Empty title={AD.overview.noPending} /> : <div className="librarian-mini-list">{pending.slice(0, 3).map((request) => <MiniRequest key={request.id} request={request} />)}</div>}
        </Panel>
        <Panel title={AD.overview.recentFailedJobs} actions={<GlassButton size="sm" onClick={() => navigate('/admin/worker')}>{AD.nav.worker}</GlassButton>}>
          {live.filter((item) => item.job.state === 'failed').slice(0, 3).length === 0 ? <Empty title={AD.overview.noFailedJobs} /> : <div className="librarian-mini-list">{live.filter((item) => item.job.state === 'failed').slice(0, 3).map((item) => <MiniJob key={item.id} item={item} />)}</div>}
        </Panel>
      </div>

      <Panel title={AD.overview.recentActivity}>
        {audit.length === 0 ? <Empty title={AD.overview.noActivity} /> : <div className="librarian-activity-list">{audit.slice(0, 6).map((entry) => <div className="librarian-activity" key={entry.id}><span className="librarian-activity__action">{entry.action}</span><span>{entry.target}</span><span className="librarian-muted">{entry.actor}</span><Stamp at={entry.at} /></div>)}</div>}
      </Panel>
    </>
  )
}

function MiniRequest({ request }: { request: WaitlistRequest }) {
  return <div className="librarian-mini-row"><Avatar name={request.displayName} size={34} /><div className="librarian-mini-main"><strong>{request.displayName}</strong><span>@{request.desiredUsername}</span></div><Stamp at={request.createdAt} /></div>
}

function MiniJob({ item }: { item: Item }) {
  return <div className="librarian-mini-row"><Monogram title={item.meta.title} hue={item.coverHue} size={32} /><div className="librarian-mini-main"><strong>{item.meta.title}</strong><span>{item.job.errorCode ?? AD.symbols.dash}</span></div><Chip tone="crit">{AD.states.failed}</Chip></div>
}

function WaitlistPage({ waitlist, settings }: { waitlist: WaitlistRequest[]; settings: Settings }) {
  const [filter, setFilter] = useState<'pending' | 'approved' | 'rejected' | 'all'>('pending')
  const [dialog, setDialog] = useState<DialogState | null>(null)
  const [busy, setBusy] = useState(false)
  const [rejectNote, setRejectNote] = useState('')
  const [sendEmail, setSendEmail] = useState(true)
  const [direct, setDirect] = useState({ displayName: '', email: '' })
  const filtered = useMemo(() => {
    if (filter === 'all') return waitlist
    return waitlist.filter((request) => request.status === filter)
  }, [filter, waitlist])
  const pendingCount = waitlist.filter((request) => request.status === 'pending').length
  const shown = usePaged(filtered, filter)
  const approve = async () => {
    if (!dialog || dialog.kind !== 'approve') return
    setBusy(true)
    try {
      const result = await actions[dialog.resend ? 'resendInvitation' : 'approve'](dialog.request.id)
      setDialog(null)
      setBusy(false)
      if (result.mailSent) toast.success(dialog.resend ? AD.waitlist.resentToast : AD.waitlist.approvedToast)
      else toast(AD.waitlist.emailOffToast, { action: { label: AD.actions.copyInvitation, onAction: () => copyToClipboard(result.link, AD.waitlist.copyToast) } })
    } catch {
      setBusy(false)
      toast.error(AD.common.error)
    }
  }
  const reject = async () => {
    if (!dialog || dialog.kind !== 'reject') return
    setBusy(true)
    try {
      await actions.reject(dialog.request.id, rejectNote, sendEmail)
      setDialog(null)
      setBusy(false)
      setRejectNote('')
      toast.success(AD.waitlist.rejectedToast)
    } catch {
      setBusy(false)
      toast.error(AD.common.error)
    }
  }
  const directInvite = async () => {
    if (!direct.displayName.trim() || !direct.email.trim()) return
    setBusy(true)
    try {
      const result = await actions.inviteDirectly(direct)
      setDialog(null)
      setBusy(false)
      setDirect({ displayName: '', email: '' })
      if (result.mailSent) toast.success(AD.waitlist.directToast)
      else toast(AD.waitlist.emailOffToast, { action: { label: AD.actions.copyInvitation, onAction: () => copyToClipboard(result.link, AD.waitlist.copyToast) } })
    } catch {
      setBusy(false)
      toast.error(AD.waitlist.directError)
    }
  }
  const reopen = (id: number) => {
    actions.reopen(id)
    toast.success(AD.waitlist.reopenedToast)
  }
  const revoke = (id: number) => {
    actions.revokeInvitation(id)
    toast.success(AD.waitlist.revokedToast)
  }

  return (
    <>
      {settings.mailTransport === null && <Notice tone="warn" title={AD.waitlist.mailBannerTitle}>{AD.waitlist.mailBannerText}</Notice>}
      <Panel className="librarian-list-panel">
        <div className="librarian-waitlist-toolbar">
          <div className="librarian-filter-row">
            <GlassTabs
              aria-label={AD.waitlist.tabsAria}
              value={filter}
              onValueChange={(value) => setFilter(value as typeof filter)}
              options={[
                { value: 'pending', label: AD.nav.pendingFilter(pendingCount) },
                { value: 'approved', label: AD.waitlist.approved },
                { value: 'rejected', label: AD.waitlist.rejected },
                { value: 'all', label: AD.waitlist.all },
              ]}
              size="sm"
            />
          </div>
          <GlassButton size="md" className="librarian-personal-invite" onClick={() => setDialog({ kind: 'direct' })}>{AD.actions.inviteDirectly}</GlassButton>
        </div>
        {filtered.length === 0 ? <Empty title={filter === 'pending' ? AD.waitlist.noRequests : filter === 'approved' ? AD.waitlist.noApproved : filter === 'rejected' ? AD.waitlist.noRejected : AD.waitlist.noAll} /> : <div data-paged=""><div className="librarian-request-list">{shown.items.map((request) => <WaitlistCard key={request.id} request={request} onApprove={() => setDialog({ kind: 'approve', request })} onReject={() => { setRejectNote(''); setSendEmail(true); setDialog({ kind: 'reject', request }) }} onReopen={() => reopen(request.id)} onResend={() => setDialog({ kind: 'approve', request, resend: true })} onRevoke={() => revoke(request.id)} onCopy={() => copyToClipboard(invitationLink(request), AD.waitlist.copyToast)} />)}</div><ListPager page={shown.page} pages={shown.pages} step={shown.step} label="Waiting-list pages" className="paged__foot" /></div>}
      </Panel>
      <DialogShell open={dialog?.kind === 'approve'} onOpenChange={(open) => !open && setDialog(null)} title={dialog?.kind === 'approve' ? (dialog.resend ? AD.actions.resend : AD.waitlist.approveTitle(dialog.request.displayName)) : AD.actions.approve} description={dialog?.kind === 'approve' ? AD.waitlist.approveDescription(dialog.request.displayName, dialog.request.email, settings.inviteDays) : undefined} footer={<><GlassDialogClose>{AD.common.cancel}</GlassDialogClose><GlassButton material="tinted" className="bg-neutral-900 text-white dark:bg-white dark:text-neutral-900" disabled={busy} onClick={() => void approve()}>{busy ? AD.actions.approving : dialog?.kind === 'approve' && dialog.resend ? AD.actions.resend : AD.actions.approveAndSend}</GlassButton></>} />
      <DialogShell open={dialog?.kind === 'reject'} onOpenChange={(open) => !open && setDialog(null)} title={dialog?.kind === 'reject' ? AD.waitlist.rejectTitle(dialog.request.displayName) : AD.actions.reject} description={AD.waitlist.rejectDescription} footer={<><GlassDialogClose>{AD.common.cancel}</GlassDialogClose><GlassButton material="tinted" className="bg-[#d0263d] text-white" disabled={busy} onClick={() => void reject()}>{busy ? AD.actions.rejecting : AD.actions.reject}</GlassButton></>}>
        <div className="librarian-dialog-fields"><TextArea label={AD.waitlist.rejectNoteLabel} name="reject-note" value={rejectNote} onChange={setRejectNote} optional hint={AD.waitlist.rejectNoteHint} rows={3} /><Checkbox checked={sendEmail} onChange={setSendEmail} label={AD.waitlist.sendShortEmail} /></div>
      </DialogShell>
      <DialogShell open={dialog?.kind === 'direct'} onOpenChange={(open) => !open && setDialog(null)} title={AD.waitlist.inviteTitle} description={AD.waitlist.inviteDescription} footer={<><GlassDialogClose>{AD.common.cancel}</GlassDialogClose><GlassButton material="tinted" className="bg-neutral-900 text-white dark:bg-white dark:text-neutral-900" disabled={busy || !direct.displayName.trim() || !direct.email.trim()} onClick={() => void directInvite()}>{busy ? AD.common.confirming : AD.actions.inviteDirectly}</GlassButton></>}>
        <div className="librarian-dialog-fields"><TextField label={AD.waitlist.displayName} name="direct-name" value={direct.displayName} onChange={(value) => setDirect((current) => ({ ...current, displayName: value }))} required /><TextField label={AD.waitlist.email} name="direct-email" value={direct.email} onChange={(value) => setDirect((current) => ({ ...current, email: value }))} type="email" required /></div>
      </DialogShell>
    </>
  )
}

function WaitlistCard({ request, onApprove, onReject, onReopen, onResend, onRevoke, onCopy }: { request: WaitlistRequest; onApprove: () => void; onReject: () => void; onReopen: () => void; onResend: () => void; onRevoke: () => void; onCopy: () => void }) {
  const invitation = request.invitation
  const approved = request.status === 'approved' && invitation && !invitation.revokedAt
  return (
    <article className="librarian-request-card">
      <div className="librarian-request-card__identity"><Avatar name={request.displayName} size={44} /><div><h2 className="librarian-request-name">{request.displayName}</h2><p className="librarian-request-handle">@{request.desiredUsername}</p></div></div>
      <div className="librarian-request-card__details"><p className="librarian-request-email">{request.email}</p><p className="librarian-muted">{request.emailVerified ? `${AD.symbols.verified} ${AD.states.emailVerified}` : AD.states.emailUnconfirmed}</p><blockquote>{request.note ? `“${request.note}”` : AD.waitlist.noteNone}</blockquote><time className="stamp" title={fullStamp(request.createdAt)}>{AD.waitlist.requested(stamp(request.createdAt))}</time></div>
      <div className="librarian-request-card__state">{approved ? <Chip tone="good">{AD.states.invitationSent(dayStamp(invitation.expiresAt))}</Chip> : request.status !== 'pending' ? <Chip tone={request.status === 'rejected' ? 'crit' : 'neutral'}>{AD.states[request.status]}</Chip> : null}</div>
      <div className="librarian-request-card__actions">{request.status === 'pending' && <><GlassButton className="librarian-reject-button" onClick={onReject}>{AD.actions.reject}</GlassButton><GlassButton className="librarian-approve-button" material="tinted" onClick={onApprove}>{AD.actions.approve}</GlassButton></>}{request.status === 'approved' && approved && <GlassDropdownMenu><GlassDropdownMenuTrigger asChild><GlassButton size="sm" aria-label={AD.common.more}>{AD.common.more}</GlassButton></GlassDropdownMenuTrigger><GlassDropdownMenuContent align="end"><GlassDropdownMenuItem onSelect={onCopy}>{AD.actions.copyInvitation}</GlassDropdownMenuItem><GlassDropdownMenuItem onSelect={onResend}>{AD.actions.resend}</GlassDropdownMenuItem><GlassDropdownMenuSeparator /><GlassDropdownMenuItem onSelect={onRevoke}>{AD.actions.revoke}</GlassDropdownMenuItem></GlassDropdownMenuContent></GlassDropdownMenu>}{request.status === 'rejected' && <GlassButton size="sm" onClick={onReopen}>{AD.actions.reopen}</GlassButton>}</div>
    </article>
  )
}

function MembersPage({ users, items }: { users: User[]; items: Item[] }) {
  const [query, setQuery] = useState('')
  const [dialog, setDialog] = useState<DialogState | null>(null)
  const [busy, setBusy] = useState(false)
  const [limitDraft, setLimitDraft] = useState('10')
  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase()
    if (!needle) return users
    return users.filter((user) => `${user.displayName} ${user.username} ${user.email}`.toLowerCase().includes(needle))
  }, [query, users])
  const uploads = (userId: number) => items.filter((item) => item.ownerId === userId && item.deletedAt === null).length
  const shown = usePaged(filtered, query.trim().toLowerCase())
  const confirmStatus = () => {
    if (!dialog || dialog.kind !== 'member-status') return
    const result = actions.setUserStatus(dialog.user.id, dialog.next)
    if (!result.ok) {
      setDialog(null)
      toast.error(AD.members.lastAdmin)
      return
    }
    setDialog(null)
    toast.success(dialog.next === 'suspended' ? AD.members.suspendedToast : AD.members.reactivatedToast)
  }
  const grantAdmin = async () => {
    if (!dialog || dialog.kind !== 'grant-admin') return
    setBusy(true)
    try {
      const result = actions.setUserRole(dialog.user.id, 'admin')
      setBusy(false)
      if (!result.ok) {
        setDialog(null)
        toast.error(AD.members.grantError, { description: AD.members.lastAdmin })
        return
      }
      setDialog(null)
      toast.success(AD.members.grantSuccess)
    } catch {
      setBusy(false)
      toast.error(AD.members.grantError)
    }
  }
  const removeAdmin = () => {
    if (!dialog || dialog.kind !== 'remove-admin') return
    const result = actions.setUserRole(dialog.user.id, 'member')
    setDialog(null)
    if (!result.ok) toast.error(AD.members.lastAdmin)
    else toast.success(AD.members.removedAdminToast)
  }
  const sendReset = () => {
    if (!dialog || dialog.kind !== 'reset') return
    actions.sendPasswordResetFor(dialog.user.id)
    setDialog(null)
    toast.success(AD.members.resetToast)
  }
  const openLiveLimit = (user: User) => {
    setLimitDraft(String(user.liveLimitOverride ?? user.liveLimit ?? user.liveDefaultLimit ?? 10))
    setDialog({ kind: 'live-limit', user })
  }
  const saveLiveLimit = async (useDefault: boolean) => {
    if (!dialog || dialog.kind !== 'live-limit') return
    let value: number | null = null
    if (!useDefault) {
      const parsed = Number(limitDraft)
      if (!Number.isInteger(parsed) || parsed < 0 || parsed > 1000) {
        toast.error('Enter a whole number from 0 to 1000.')
        return
      }
      value = parsed
    }
    setBusy(true)
    try {
      await actions.setUserLiveLimit(dialog.user.id, value)
      toast.success(useDefault ? 'Live download limit reset to the default.' : `Live download limit set to ${value} per day.`)
      setDialog(null)
    } catch (err) {
      toast.error((err as Error).message || 'Could not save the live download limit.')
    } finally { setBusy(false) }
  }

  return (
    <>
      <Panel className="librarian-list-panel" actions={<TextField label={AD.members.searchLabel} name="member-search" value={query} onChange={setQuery} type="search" placeholder={AD.members.searchPlaceholder} className="librarian-search-field" />}>
        {filtered.length === 0 ? <Empty title={AD.members.noMembers} /> : <div data-paged=""><div className="librarian-members-list">{shown.items.map((user) => <MemberRow key={user.id} user={user} uploadCount={uploads(user.id)} onStatus={() => setDialog({ kind: 'member-status', user, next: user.status === 'active' ? 'suspended' : 'active' })} onGrant={() => setDialog({ kind: 'grant-admin', user })} onRemoveAdmin={() => setDialog({ kind: 'remove-admin', user })} onReset={() => setDialog({ kind: 'reset', user })} onLiveLimit={() => openLiveLimit(user)} />)}</div><ListPager page={shown.page} pages={shown.pages} step={shown.step} label="Member pages" className="paged__foot" /></div>}
      </Panel>
      {dialog?.kind === 'member-status' && <DialogShell open onOpenChange={(open) => !open && setDialog(null)} title={dialog.next === 'suspended' ? AD.members.suspendTitle(dialog.user.displayName) : AD.members.reactivateTitle(dialog.user.displayName)} description={dialog.next === 'suspended' ? AD.members.suspendDescription : AD.members.reactivateDescription} footer={<><GlassDialogClose>{AD.common.cancel}</GlassDialogClose><GlassButton material="tinted" className={dialog.next === 'suspended' ? 'bg-[#d0263d] text-white' : 'bg-neutral-900 text-white dark:bg-white dark:text-neutral-900'} onClick={confirmStatus}>{dialog.next === 'suspended' ? AD.actions.suspend : AD.actions.reactivate}</GlassButton></>} />}
      {dialog?.kind === 'grant-admin' && <DialogShell open onOpenChange={(open) => !open && setDialog(null)} title={AD.members.grantTitle(dialog.user.displayName)} description={AD.members.grantDescription} footer={<GlassDialogClose>{AD.common.cancel}</GlassDialogClose>}><GlassSlideToConfirmFallback user={dialog.user} busy={busy} onConfirm={() => void grantAdmin()} /></DialogShell>}
      {dialog?.kind === 'remove-admin' && <DialogShell open onOpenChange={(open) => !open && setDialog(null)} title={AD.members.removeTitle(dialog.user.displayName)} description={AD.members.removeDescription} footer={<><GlassDialogClose>{AD.common.cancel}</GlassDialogClose><GlassButton material="tinted" className="bg-[#d0263d] text-white" onClick={removeAdmin}>{AD.actions.removeAdmin}</GlassButton></>} />}
      {dialog?.kind === 'reset' && <DialogShell open onOpenChange={(open) => !open && setDialog(null)} title={AD.members.resetTitle(dialog.user.displayName)} description={AD.members.resetDescription} footer={<><GlassDialogClose>{AD.common.cancel}</GlassDialogClose><GlassButton material="tinted" className="bg-neutral-900 text-white dark:bg-white dark:text-neutral-900" onClick={sendReset}>{AD.actions.sendPasswordReset}</GlassButton></>} />}
      {dialog?.kind === 'live-limit' && <DialogShell open onOpenChange={(open) => !open && setDialog(null)} title={`Live download allowance for ${dialog.user.displayName}`} description={`Rolling 24-hour downloads. Used so far: ${dialog.user.liveUsed ?? 0}. Default is ${dialog.user.liveDefaultLimit ?? 10} per day; 0 blocks live downloads without suspending the account.${dialog.user.liveResetAt ? ` Refreshes ${stamp(dialog.user.liveResetAt)} (24 hours after the first active download).` : ' The 24-hour window starts at the first active download.'}`} footer={<><GlassDialogClose>{AD.common.cancel}</GlassDialogClose><GlassButton disabled={busy || dialog.user.liveLimitOverride == null} onClick={() => void saveLiveLimit(true)}>Use default</GlassButton><GlassButton material="tinted" className="bg-neutral-900 text-white dark:bg-white dark:text-neutral-900" disabled={busy} onClick={() => void saveLiveLimit(false)}>{busy ? 'Saving...' : 'Save limit'}</GlassButton></>}><TextField label="Daily live downloads" name="member-live-limit" value={limitDraft} onChange={setLimitDraft} type="number" inputMode="numeric" hint={`Current effective limit: ${dialog.user.liveLimit ?? dialog.user.liveDefaultLimit ?? 10} per day.`} /></DialogShell>}
    </>
  )
}

function GlassSlideToConfirmFallback({ user, busy, onConfirm }: { user: User; busy: boolean; onConfirm: () => void }) {
  return <div className="librarian-slide-confirm"><GlassActionButton material="tinted" className="bg-neutral-900 text-white dark:bg-white dark:text-neutral-900" disabled={busy} onAction={onConfirm} pendingLabel={AD.members.grantPending} successLabel={AD.members.grantSuccess}>{AD.members.grantSlide}</GlassActionButton><p className="librarian-muted">{user.email}</p></div>
}

function MemberRow({ user, uploadCount, onStatus, onGrant, onRemoveAdmin, onReset, onLiveLimit }: { user: User; uploadCount: number; onStatus: () => void; onGrant: () => void; onRemoveAdmin: () => void; onReset: () => void; onLiveLimit: () => void }) {
  const limitText = user.liveUnlimited ? '∞' : String(user.liveLimit ?? user.liveDefaultLimit ?? 10)
  const resetNote = user.liveResetAt ? ` Resets ${stamp(user.liveResetAt)} (24h after first active download).` : ''
  const allowanceTitle = `Downloads ${user.liveUsed ?? 0} / ${limitText} used.${user.liveUnlimited ? ' Admins have unlimited live downloads.' : ` ${user.liveRemaining ?? Math.max(0, (user.liveLimit ?? user.liveDefaultLimit ?? 10) - (user.liveUsed ?? 0))} left.`}${resetNote}`
  return <article className="librarian-member-row"><Avatar name={user.displayName} size={42} /><div className="librarian-member-primary"><strong>{user.displayName}</strong><span>@{user.username}</span><span>{user.email}</span></div><div className="librarian-member-role"><Chip tone={user.role === 'admin' ? 'accent' : 'neutral'}>{user.role === 'admin' ? AD.states.admin : AD.states.member}</Chip><Chip tone={user.status === 'active' ? 'good' : 'crit'}>{stateLabel(user.status)}</Chip></div><div className="librarian-member-meta"><span><b>{AD.members.joined}</b> {monthStamp(user.createdAt)}</span><span><b>{AD.members.uploads}</b> {uploadCount}</span><span title={allowanceTitle}><b>Downloads</b> {user.liveUsed ?? 0} / {limitText} used</span></div><GlassDropdownMenu><GlassDropdownMenuTrigger asChild><GlassButton size="sm" aria-label={AD.common.more}>{AD.common.more}</GlassButton></GlassDropdownMenuTrigger><GlassDropdownMenuContent align="end"><GlassDropdownMenuItem onSelect={onStatus}>{user.status === 'active' ? AD.actions.suspend : AD.actions.reactivate}</GlassDropdownMenuItem>{user.role === 'member' ? <GlassDropdownMenuItem onSelect={onGrant}>{AD.actions.grantAdmin}</GlassDropdownMenuItem> : <GlassDropdownMenuItem onSelect={onRemoveAdmin}>{AD.actions.removeAdmin}</GlassDropdownMenuItem>}<GlassDropdownMenuSeparator />{user.role === 'member' && <GlassDropdownMenuItem onSelect={onLiveLimit}>Set live download limit</GlassDropdownMenuItem>}<GlassDropdownMenuItem onSelect={onReset}>{AD.actions.sendPasswordReset}</GlassDropdownMenuItem></GlassDropdownMenuContent></GlassDropdownMenu></article>
}

function ItemsPage({ items, users, settings }: { items: Item[]; users: User[]; settings: Settings }) {
  const [dialog, setDialog] = useState<DialogState | null>(null)
  const [view, setView] = useState<'library' | 'trash'>('library')
  const inTrash = view === 'trash'
  const source = useMemo(() => items.filter((item) => (item.deletedAt !== null) === inTrash), [items, inTrash])
  const ownerName = useCallback((item: Item) => userName(users, item.ownerId), [users])
  const finder = useItemFinder(source, { ownerName, resetKey: view })
  const { paged } = finder
  const selection = useSelection(finder.results)
  const moderateAll = async (action: Moderation, list: Item[]) => {
    const { done, failed } = await runEach(list, (item) => actions.moderateItem(item.id, action))
    if (done.length) toast.success(action === 'unpublish' ? AD.items.madePrivateToast : action === 'restore_public' ? AD.items.restoredToast : AD.items.removedToast)
    if (failed) toast.error(AD.items.moderationError)
  }
  const moderate = () => {
    if (!dialog || dialog.kind !== 'item') return
    void moderateAll(dialog.action, [dialog.item])
    setDialog(null)
  }
  return <>
    <Panel className="librarian-list-panel" actions={<GlassTabs aria-label={AD.items.view} value={view} onValueChange={(next: 'library' | 'trash') => { setView(next); selection.clear() }} options={[{ value: 'library', label: FILES.libraryTab }, { value: 'trash', label: FILES.trashTab }]} size="sm" />}>
      <ItemFinder finder={finder} label="Search every upload" visibility state />
      {inTrash && <p className="file-note">{FILES.trashNote(settings.softDeleteDays)}</p>}
      {paged.total === 0 ? <Empty title={inTrash && !source.length ? FILES.trashEmpty : AD.items.noItems} /> : <div data-paged=""><SelectionBar page={paged.items} selection={selection} trashed={inTrash} onModerate={moderateAll} /><div className="librarian-table-scroll"><table className="librarian-table"><thead><tr><th scope="col">{AD.items.item}</th><th scope="col">{AD.items.owner}</th><th scope="col">{AD.items.visibilityLabel}</th><th scope="col">{AD.items.worker}</th><th scope="col">{AD.items.size}</th><th scope="col">{inTrash ? FILES.labels.deleted : AD.items.uploaded}</th><th scope="col"><span className="visually-hidden">{AD.common.more}</span></th></tr></thead><tbody>{paged.items.map((item) => <ItemRow key={item.id} item={item} owner={userName(users, item.ownerId)} selection={selection} onModerate={(action) => setDialog({ kind: 'item', item, action })} />)}</tbody></table></div><ListPager page={paged.page} pages={paged.pages} step={paged.step} label="Upload pages" className="paged__foot" /></div>}
    </Panel>
    {dialog?.kind === 'item' && <DialogShell open onOpenChange={(open) => !open && setDialog(null)} title={dialog.action === 'remove' ? AD.items.removeTitle(dialog.item.meta.title) : dialog.action === 'unpublish' ? AD.items.makePrivateTitle(dialog.item.meta.title) : AD.items.restorePublicTitle(dialog.item.meta.title)} description={dialog.action === 'remove' ? (settings.softDeleteDays === 0 ? AD.items.removeManualDescription(dialog.item.file.name) : AD.items.removeDescription(dialog.item.file.name, settings.softDeleteDays)) : dialog.action === 'unpublish' ? AD.items.makePrivateDescription : AD.items.restorePublicDescription} footer={<><GlassDialogClose>{AD.common.cancel}</GlassDialogClose><GlassButton material="tinted" className={dialog.action === 'remove' ? 'bg-[#d0263d] text-white' : 'bg-neutral-900 text-white dark:bg-white dark:text-neutral-900'} onClick={moderate}>{dialog.action === 'remove' ? FILES.trash : dialog.action === 'unpublish' ? AD.actions.makePrivate : AD.actions.restorePublic}</GlassButton></>} />}
  </>
}

function ItemRow({ item, owner, selection, onModerate }: { item: Item; owner: string; selection: Selection; onModerate: (action: Moderation) => void }) {
  const files = useFileActions(item, { onModerate })
  const trashed = item.deletedAt !== null
  return <tr className={item.visibility === 'private' ? 'librarian-row-private' : undefined} data-selected={selection.has(item.id) || undefined} {...files.rowProps}><td><div className="librarian-item-cell"><SelectBox item={item} selection={selection} /><Monogram title={item.meta.title} hue={item.coverHue} size={38} /><div><strong>{item.meta.title}</strong><span>{KIND_LABEL[item.kind] ?? item.kind} {AD.symbols.dash} {item.file.name}</span></div></div></td><td data-label={AD.items.owner}>{owner}</td><td data-label={AD.items.visibilityLabel}><Chip tone={item.visibility === 'public' ? 'good' : 'neutral'}>{item.visibility === 'public' ? AD.states.public : AD.states.private}</Chip></td><td data-label={AD.items.worker}><Chip tone={toneForJob(item.job.state)}>{jobLabel(item.job.state)}</Chip></td><td className="mono" data-label={AD.items.size}>{formatSize(item.file.size)}</td><td data-label={trashed ? FILES.labels.deleted : AD.items.uploaded}><Stamp at={trashed ? item.deletedAt : item.createdAt} /></td><td className="librarian-td-actions"><div className="librarian-table-actions">{!trashed && <A className="librarian-inline-link" to={`/item/${item.id}`}>{AD.actions.view}</A>}{files.menu(<GlassDropdownMenuTrigger asChild><GlassButton size="sm" aria-label={AD.common.more}>{AD.common.more}</GlassButton></GlassDropdownMenuTrigger>)}</div>{files.dialogs}</td></tr>
}

function WorkerPage({ items, worker, settings }: { items: Item[]; worker: { online: boolean; lastHeartbeat: number; model: string; version: string }; settings: Settings }) {
  const [dialog, setDialog] = useState<DialogState | null>(null)
  const live = useMemo(() => items.filter((item) => item.deletedAt === null), [items])
  const finder = useItemFinder(live)
  const { paged } = finder
  const counts = useMemo(() => ({ queued: live.filter((item) => item.job.state === 'queued').length, running: live.filter((item) => item.job.state === 'extracting' || item.job.state === 'enriching').length, succeeded: live.filter((item) => item.job.state === 'succeeded').length, needs: live.filter((item) => item.job.state === 'needs_review').length, failed: live.filter((item) => item.job.state === 'failed').length }), [live])
  const retry = () => {
    if (!dialog || dialog.kind !== 'retry') return
    actions.retryJob(dialog.item.id)
    setDialog(null)
    toast.success(AD.worker.retryToast)
  }
  const toggleOnline = (online: boolean) => {
    actions.setWorkerOnline(online)
    toast(online ? AD.worker.onlineToast : AD.worker.offlineToast)
  }
  return <>
    {!worker.online && <Notice tone="warn" title={AD.worker.offlineTitle}>{AD.worker.offlineText}</Notice>}
    <div className="librarian-worker-grid"><Panel title={AD.worker.status}><div className="librarian-worker-status"><Chip tone={worker.online ? 'good' : 'crit'} dot>{worker.online ? AD.states.online : AD.states.offline}</Chip><span>{AD.worker.heartbeat} <Stamp at={worker.lastHeartbeat} /></span></div><Facts rows={[[AD.worker.version, worker.version], [AD.worker.model, worker.model], [AD.worker.llm, settings.llmEnabled ? AD.worker.llmOn : AD.worker.llmOff], [AD.worker.concurrency, String(settings.workerConcurrency)]]} /><p className="librarian-muted librarian-api-key">{AD.worker.apiKey}</p><div className="librarian-prototype-control"><Switch checked={worker.online} onChange={toggleOnline} label={AD.worker.simulate} description={AD.worker.simulateDescription} /></div></Panel><Panel title={AD.worker.queues}><div className="librarian-queue-grid"><QueueMetric label={AD.worker.queueQueued} value={counts.queued} tone="neutral" /><QueueMetric label={AD.worker.queueRunning} value={counts.running} tone="accent" /><QueueMetric label={AD.worker.queueSucceeded} value={counts.succeeded} tone="good" /><QueueMetric label={AD.worker.queueNeedsReview} value={counts.needs} tone="warn" /><QueueMetric label={AD.worker.queueFailed} value={counts.failed} tone="crit" /></div></Panel></div>
    <Panel title={AD.worker.jobs}>{live.length === 0 ? <Empty title={AD.worker.noJobs} /> : <><ItemFinder finder={finder} label="Search jobs" state />{paged.total === 0 ? <Empty title={AD.items.noItems} /> : <div data-paged=""><div className="librarian-table-scroll"><table className="librarian-table librarian-jobs-table"><thead><tr><th scope="col">{AD.worker.item}</th><th scope="col">{AD.worker.state}</th><th scope="col">{AD.worker.attempts}</th><th scope="col">{AD.worker.errorCode}</th><th scope="col">{AD.worker.started}</th><th scope="col">{AD.worker.finished}</th><th scope="col"><span className="visually-hidden">{AD.common.more}</span></th></tr></thead><tbody>{paged.items.map((item) => <tr key={item.id}><td><strong>{item.meta.title}</strong><span className="librarian-table-secondary">{item.file.name}</span></td><td data-label={AD.worker.state}><Chip tone={toneForJob(item.job.state)}>{jobLabel(item.job.state)}</Chip></td><td className="mono" data-label={AD.worker.attempts}>{formatAttempts(item.job)}</td><td className="mono" data-label={AD.worker.errorCode}>{item.job.errorCode ?? AD.symbols.dash}</td><td data-label={AD.worker.started}>{item.job.startedAt ? <Stamp at={item.job.startedAt} /> : AD.symbols.dash}</td><td data-label={AD.worker.finished}>{item.job.finishedAt ? <Stamp at={item.job.finishedAt} /> : AD.symbols.dash}</td><td className="librarian-td-actions">{(item.job.state === 'failed' || item.job.state === 'needs_review') && <GlassButton size="sm" onClick={() => setDialog({ kind: 'retry', item })}>{AD.actions.retry}</GlassButton>}</td></tr>)}</tbody></table></div><ListPager page={paged.page} pages={paged.pages} step={paged.step} label="Job pages" className="paged__foot" /></div>}</>}</Panel>
    {dialog?.kind === 'retry' && <DialogShell open onOpenChange={(open) => !open && setDialog(null)} title={`${AD.actions.retry} ${dialog.item.meta.title}?`} description={AD.worker.retryToast} footer={<><GlassDialogClose>{AD.common.cancel}</GlassDialogClose><GlassButton material="tinted" className="bg-neutral-900 text-white dark:bg-white dark:text-neutral-900" onClick={retry}>{AD.actions.retry}</GlassButton></>} />}
  </>
}

function QueueMetric({ label, value, tone }: { label: string; value: number; tone: 'neutral' | 'accent' | 'good' | 'warn' | 'crit' }) {
  return <div className="librarian-queue-metric"><Chip tone={tone}>{label}</Chip><strong>{value}</strong></div>
}

function SettingsPage({ settings, outbox }: { settings: Settings; outbox: Mail[] }) {
  const [draft, setDraft] = useState<Settings>(settings)
  const [dialog, setDialog] = useState<DialogState | null>(null)
  const mails = usePaged(outbox)
  useEffect(() => setDraft(settings), [settings])
  const setNumber = (key: keyof Settings, value: string) => setDraft((current) => ({ ...current, [key]: Number(value) }))
  const invalid = (key: keyof Settings, allowZero = false) => {
    const value = draft[key]
    return typeof value !== 'number' || !Number.isInteger(value) || (allowZero ? value < 0 : value <= 0)
  }
  const save = () => {
    const checks: [keyof Settings, boolean][] = [['maxFileMiB', false], ['quotaGiB', false], ['coverMaxMiB', false], ['inviteDays', false], ['resetMinutes', false], ['softDeleteDays', true], ['rejectCooldownDays', true], ['workerConcurrency', false]]
    if (checks.some(([key, allowZero]) => invalid(key, allowZero))) {
      toast.error(AD.settings.validationInteger)
      return
    }
    actions.saveSettings(draft)
    setDialog(null)
    toast.success(AD.settings.savedToast)
  }
  const templateMail = (mail: Mail) => {
    const template = AD.mailTemplates[mail.template]
    const vars: Record<string, string> = { display_name: mail.vars.display_name ?? 'Applicant One', desired_username: mail.vars.desired_username ?? 'applicant_one', email: mail.recipient, note_or_none: mail.vars.note_or_none ?? AD.waitlist.noteNone, created_at: formatDate(mail.createdAt), admin_waitlist_url: '<PUBLIC_ORIGIN>/admin/waitlist', verification_url: '<PUBLIC_ORIGIN>/waitlist/verify', expiry_hours: '24', invitation_url: '<PUBLIC_ORIGIN>/register?token=<INVITATION_TOKEN>', invite_url: '<PUBLIC_ORIGIN>/register?token=<INVITATION_TOKEN>', expires_at: mail.vars.expires_on ?? formatDate(Date.now() + 7 * 24 * 3600 * 1000), expires_on: mail.vars.expires_on ?? formatDate(Date.now() + 7 * 24 * 3600 * 1000), optional_note: '', reapply_after: '30 days', reset_url: '<PUBLIC_ORIGIN>/reset-password?token=<RESET_TOKEN>', expiry_minutes: mail.vars.expires_minutes ?? '60', profile_url: '<PUBLIC_ORIGIN>/me' }
    const fill = (text: string) => text.replace(/\{\{(\w+)\}\}/g, (_, key: string) => vars[key] ?? `{{${key}}}`)
    return { subject: fill(template.subject), body: fill(template.body) }
  }
  return <>
    <div className="librarian-settings-grid"><Panel title={AD.settings.limits}><div className="librarian-form-grid"><NumberSetting label={AD.settings.uploadLimit} value={draft.maxFileMiB} onChange={(value) => setNumber('maxFileMiB', value)} invalid={invalid('maxFileMiB')} /><NumberSetting label={AD.settings.memberQuota} value={draft.quotaGiB} onChange={(value) => setNumber('quotaGiB', value)} invalid={invalid('quotaGiB')} /><NumberSetting label={AD.settings.coverLimit} value={draft.coverMaxMiB} onChange={(value) => setNumber('coverMaxMiB', value)} invalid={invalid('coverMaxMiB')} /><NumberSetting label={AD.settings.invitationExpiry} value={draft.inviteDays} onChange={(value) => setNumber('inviteDays', value)} invalid={invalid('inviteDays')} /><NumberSetting label={AD.settings.resetExpiry} value={draft.resetMinutes} onChange={(value) => setNumber('resetMinutes', value)} invalid={invalid('resetMinutes')} /><NumberSetting label={AD.settings.softDelete} hint={AD.settings.softDeleteHint} value={draft.softDeleteDays} onChange={(value) => setNumber('softDeleteDays', value)} invalid={invalid('softDeleteDays', true)} /><NumberSetting label={AD.settings.rejectedCooldown} value={draft.rejectCooldownDays} onChange={(value) => setNumber('rejectCooldownDays', value)} invalid={invalid('rejectCooldownDays', true)} /></div></Panel><Panel title={AD.settings.access}><div className="librarian-switch-list"><Switch checked={draft.registrationOpen} onChange={(value) => setDraft((current) => ({ ...current, registrationOpen: value }))} label={AD.settings.registrationOpen} description={AD.settings.registrationOpenDescription} /><Switch checked={draft.emailVerification} onChange={(value) => setDraft((current) => ({ ...current, emailVerification: value }))} label={AD.settings.emailVerification} description={AD.settings.emailVerificationDescription} /></div></Panel><Panel title={AD.settings.enrichment}><div className="librarian-switch-list"><Switch checked={draft.llmEnabled} onChange={(value) => setDraft((current) => ({ ...current, llmEnabled: value }))} label={AD.settings.modelCalls} description={AD.settings.modelCallsDescription} /><NumberSetting label={AD.settings.concurrency} value={draft.workerConcurrency} onChange={(value) => setNumber('workerConcurrency', value)} invalid={invalid('workerConcurrency')} /></div></Panel><Panel title={AD.settings.mail}><Facts rows={[[AD.settings.transport, <Chip key="transport" tone={settings.mailTransport ? 'good' : 'warn'}>{transportLabel(settings.mailTransport)}</Chip>], [AD.settings.configuredNote, AD.settings.configuredNote]]} /></Panel></div>
    <div className="librarian-settings-actions"><GlassButton material="tinted" className="bg-neutral-900 text-white dark:bg-white dark:text-neutral-900" onClick={() => setDialog({ kind: 'save-settings' })}>{AD.actions.saveSettings}</GlassButton></div>
    <Panel title={AD.settings.outbox}><p className="librarian-panel-lead">{AD.settings.outboxLead}</p>{outbox.length === 0 ? <Empty title={AD.settings.noOutbox} /> : <div data-paged=""><div className="librarian-table-scroll"><table className="librarian-table"><thead><tr><th scope="col">{AD.settings.template}</th><th scope="col">{AD.settings.recipient}</th><th scope="col">{AD.settings.status}</th><th scope="col">{AD.settings.time}</th><th scope="col"><span className="visually-hidden">{AD.actions.preview}</span></th></tr></thead><tbody>{mails.items.map((mail) => <tr key={mail.id}><td>{TEMPLATE_NAMES[mail.template]}</td><td className="mono" data-label={AD.settings.recipient}>{mail.recipient}</td><td data-label={AD.settings.status}><Chip tone={mail.status === 'sent' ? 'good' : mail.status === 'failed' ? 'crit' : 'neutral'}>{mail.status === 'sent' ? AD.states.sent : mail.status === 'failed' ? AD.states.failed : mail.status === 'sending' ? AD.states.sending : AD.states.queued}</Chip></td><td data-label={AD.settings.time}><Stamp at={mail.createdAt} /></td><td className="librarian-td-actions"><GlassButton size="sm" onClick={() => setDialog({ kind: 'mail-preview', mail })}>{AD.actions.preview}</GlassButton></td></tr>)}</tbody></table></div><ListPager page={mails.page} pages={mails.pages} step={mails.step} label="Outbox pages" className="paged__foot" /></div>}</Panel>
    {dialog?.kind === 'save-settings' && <DialogShell open onOpenChange={(open) => !open && setDialog(null)} title={AD.settings.saveConfirmTitle} description={AD.settings.saveConfirmDescription} footer={<><GlassDialogClose>{AD.common.cancel}</GlassDialogClose><GlassButton material="tinted" className="bg-neutral-900 text-white dark:bg-white dark:text-neutral-900" onClick={save}>{AD.settings.saveConfirm}</GlassButton></>} />}
    {dialog?.kind === 'mail-preview' && <MailPreviewDialog mail={dialog.mail} content={templateMail(dialog.mail)} onClose={() => setDialog(null)} />}
  </>
}

function NumberSetting({ label, value, onChange, invalid, hint }: { label: string; value: number; onChange: (value: string) => void; invalid: boolean; hint?: string }) {
  return <TextField label={label} name={label.toLowerCase().replace(/[^a-z]+/g, '-')} value={String(value)} onChange={onChange} type="number" inputMode="numeric" hint={invalid ? AD.settings.validationInteger : hint} error={invalid ? AD.settings.validationInteger : undefined} />
}

function MailPreviewDialog({ mail, content, onClose }: { mail: Mail; content: { subject: string; body: string }; onClose: () => void }) {
  return <GlassDialog open onOpenChange={(open) => !open && onClose()}><GlassDialogContent className="librarian-mail-dialog"><GlassDialogTitle>{AD.settings.previewTitle}</GlassDialogTitle><GlassDialogDescription>{AD.settings.previewValues}</GlassDialogDescription><div className="librarian-mail-preview"><Facts rows={[[AD.settings.template, TEMPLATE_NAMES[mail.template]], [AD.settings.recipient, mail.recipient], [AD.settings.subject, content.subject]]} /><h3>{AD.settings.body}</h3><pre>{content.body}</pre></div><GlassDialogFooter><GlassDialogClose>{AD.common.close}</GlassDialogClose></GlassDialogFooter></GlassDialogContent></GlassDialog>
}

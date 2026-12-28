import { useCallback, useEffect, useMemo, useState } from 'react'
import { GlassActionButton, GlassButton } from '@/components/liquid-glass'
import { Checkbox } from '@/components/liquid-glass/controls/Checkbox'
import { GlassDialog, GlassDialogClose, GlassDialogContent, GlassDialogFooter, GlassDialogTitle } from '@/components/liquid-glass/glass-dialog'
import { navigate, useRoute } from '@/app/router'
import { toast } from '@/app/toast'
import { AD } from '@/copy/admin'
import { FILES } from '@/copy/files'
import { copyWithToast } from '@/library/clipboard'
import { restoreItems, retryItem, runEach, useSelection, type Selection } from '@/library/file-actions'
import { usePaged } from '@/library/paging'
import { dayStamp, monthStamp, stamp } from '@/library/time'
import { isBusy, WORKER_LOOK } from '@/library/worker-state'
import { actions, formatSize, send, useStore, type Item, type Mail, type MailTemplate, type Settings, type User, type WaitlistRequest, type WorkerState } from '@/proto/store'
import { ConfirmDialog } from '@/ui/ConfirmDialog'
import { SelectBox, SelectionBar, useFileActions, type Moderation } from '@/ui/FileActions'
import { SearchField } from '@/ui/GlassField'
import { GlassStrip } from '@/ui/GlassStrip'
import { ItemCell } from '@/ui/ItemCell'
import { Thumb } from '@/ui/Cover'
import { FinderRange, ItemFinder, NothingFound, useItemFinder } from '@/ui/ItemFinder'
import { Avatar, Chip, Empty, Facts, Notice, NumberRow, PageHead, Panel, Rows, Stamp, Stat, SwitchRow, TextArea, TextField, VisibilityChip } from '@/ui/kit'
import { ListPager } from '@/ui/ListPager'
import { MoreMenu } from '@/ui/MoreMenu'
import { INK } from '@/ui/tones'
import { DatabaseStudio } from '@/views/studio'
import { LiveAdminPage } from './LiveAdmin'
import { Repositories } from './repositories'
import './admin.css'

const NAV = [
  { value: 'overview', path: '/admin' },
  { value: 'waitlist', path: '/admin/waitlist' },
  { value: 'members', path: '/admin/users' },
  { value: 'items', path: '/admin/items' },
  { value: 'repositories', path: '/admin/repositories', feature: 'repositories' },
  { value: 'database', path: '/admin/database' },
  { value: 'worker', path: '/admin/worker' },
  { value: 'sourcez', path: '/admin/sourcez' },
  { value: 'settings', path: '/admin/settings' },
] as const satisfies readonly { value: string; path: string; feature?: string }[]

type Section = (typeof NAV)[number]['value']

const PAGE: Record<Exclude<Section, 'repositories'>, () => React.ReactNode> = {
  overview: () => <Overview />,
  waitlist: () => <WaitlistPage />,
  members: () => <MembersPage />,
  items: () => <ItemsPage />,
  database: () => <DatabaseStudio />,
  worker: () => <WorkerPage />,
  sourcez: () => <LiveAdminPage />,
  settings: () => <SettingsPage />,
}

const ASIDE: Partial<Record<Section, () => React.ReactNode>> = {
  waitlist: () => <Invite />,
  items: () => <ItemsView />,
}

const isPending = (request: WaitlistRequest) => request.status === 'pending'
const isLive = (item: Item) => item.deletedAt === null
const nameOf = (users: User[], id: number) => users.find((user) => user.id === id)?.displayName ?? '—'

export function AdminArea({ section }: { section: string }) {
  const pending = useStore((s) => s.waitlist.filter(isPending).length)
  const beta = useStore((s) => s.beta)
  const nav = useMemo(() => NAV.filter((item) => !('feature' in item) || beta?.includes(item.feature)), [beta])
  const active = nav.find((item) => item.path === `/admin/${section}` || item.value === section)?.value ?? 'overview'
  useEffect(() => {
    const frame = requestAnimationFrame(() => {
      const wrap = document.querySelector<HTMLElement>('.librarian-tabs')
      const tab = wrap?.querySelector<HTMLElement>('[role="radio"][aria-checked="true"]')
      if (!wrap || !tab) return
      const w = wrap.getBoundingClientRect()
      const t = tab.getBoundingClientRect()
      if (t.left < w.left || t.right > w.right - 32) wrap.scrollLeft += t.left - w.left - 16
    })
    return () => cancelAnimationFrame(frame)
  }, [active])
  const tabs = (
    <div className="librarian-tabs">
      <GlassStrip
        aria-label={AD.nav.aria}
        value={active}
        onValueChange={(value: Section) => navigate(NAV.find((item) => item.value === value)?.path ?? '/admin')}
        options={nav.map(({ value }) => ({ value, label: value === 'waitlist' ? AD.nav.count(AD.nav.waitlist, pending) : AD.nav[value] }))}
        size="md"
      />
    </div>
  )
  if (active === 'repositories') return <Repositories tabs={tabs} />
  return (
    <>
      <PageHead title={AD.nav[active]} aside={ASIDE[active]?.()} />
      {tabs}
      {PAGE[active]()}
    </>
  )
}

function Overview() {
  const waitlist = useStore((s) => s.waitlist)
  const users = useStore((s) => s.users)
  const items = useStore((s) => s.items)
  const quota = useStore((s) => s.settings.quotaGiB)
  const online = useStore((s) => s.worker.online)
  const audit = useStore((s) => s.audit)
  const pending = useMemo(() => waitlist.filter(isPending), [waitlist])
  const live = useMemo(() => items.filter(isLive), [items])
  const inState = (...states: WorkerState[]) => live.filter((item) => states.includes(item.job.state))
  const failed = inState('failed')
  const publicCount = live.filter((item) => item.visibility === 'public').length
  const used = live.reduce((sum, item) => sum + item.file.size, 0)
  const total = users.length * quota * 1024 ** 3
  const ratio = total > 0 ? Math.min(100, (used / total) * 100) : 0
  return (
    <>
      <div className="stats">
        <Stat label={AD.overview.requests} value={pending.length} to="/admin/waitlist" />
        <Stat label={AD.overview.members} value={users.length} to="/admin/users" />
        <Stat label={AD.overview.publicItems} value={publicCount} to="/admin/items" />
        <Stat label={AD.overview.privateItems} value={live.length - publicCount} to="/admin/items" />
        <Stat
          label={AD.overview.storage}
          value={formatSize(used)}
          meter={<div className="librarian-meter" role="meter" aria-label={AD.overview.storageOf(formatSize(used), formatSize(total))} title={AD.overview.storageOf(formatSize(used), formatSize(total))} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(ratio)}><span style={{ width: `${ratio}%` }} /></div>}
        />
      </div>
      <div className="pair">
        <Panel title={AD.overview.requests} to="/admin/waitlist">
          {pending.length === 0 ? <Empty title={AD.overview.noRequests} /> : (
            <div className="librarian-list">
              {pending.slice(0, 3).map((request) => (
                <div className="librarian-list__row" key={request.id}>
                  <Avatar name={request.displayName} size={34} />
                  <strong>{request.displayName}</strong>
                  <Stamp at={request.createdAt} />
                </div>
              ))}
            </div>
          )}
        </Panel>
        <Panel title={AD.overview.failedJobs} to="/admin/worker">
          {failed.length === 0 ? <Empty title={AD.overview.noFailedJobs} /> : (
            <div className="librarian-list">
              {failed.slice(0, 3).map((item) => (
                <div className="librarian-list__row" key={item.id}>
                  <Thumb book={item} size={28} />
                  <strong>{item.meta.title}</strong>
                  <span className="mono">{item.job.errorCode}</span>
                </div>
              ))}
            </div>
          )}
        </Panel>
      </div>
      <div className="pair">
        <Panel title={AD.nav.worker} to="/admin/worker" actions={<OnlineChip online={online} />}>
          <Facts rows={[
            [WORKER_LOOK.queued.label, inState('queued').length],
            [AD.worker.running, inState('extracting', 'enriching').length],
            [WORKER_LOOK.needs_review.label, inState('needs_review').length],
            [WORKER_LOOK.succeeded.label, inState('succeeded').length],
          ]} />
        </Panel>
        <Panel title={AD.overview.activity}>
          {audit.length === 0 ? <Empty title={AD.overview.noActivity} /> : (
            <div className="librarian-activity">
              {audit.slice(0, 4).map((entry) => (
                <div className="librarian-activity__row" key={entry.id}>
                  <strong title={entry.target}>{AD.activity[entry.action] ?? entry.action}</strong>
                  <span>{entry.actor}</span>
                  <Stamp at={entry.at} />
                </div>
              ))}
            </div>
          )}
        </Panel>
      </div>
    </>
  )
}

function OnlineChip({ online }: { online: boolean }) {
  return <Chip tone={online ? 'good' : 'crit'} dot>{online ? AD.common.online : AD.common.offline}</Chip>
}

type RequestFilter = 'pending' | 'approved' | 'rejected' | 'all'
type RequestDialog = { kind: 'approve' | 'resend' | 'reject' | 'revoke'; request: WaitlistRequest } | null
type Sent = { link: string; mailSent: boolean }

const copyInvitation = (link: string) => void copyWithToast(link, AD.waitlist.copyToast)

function announce(result: Sent | { libraryAccess: 'granted' }) {
  if ('libraryAccess' in result) toast.success(AD.waitlist.grantedToast)
  else if (result.mailSent) toast.success(AD.waitlist.approvedToast)
  else toast(AD.waitlist.emailOffToast, { action: { label: AD.waitlist.copyLink, onAction: () => copyInvitation(result.link) } })
}

async function guard<T>(work: Promise<T>, message: string): Promise<T> {
  try { return await work } catch (failure) { toast.error(message); throw failure }
}

function Invite() {
  const [open, setOpen] = useState(false)
  const [guest, setGuest] = useState({ displayName: '', email: '' })
  const invite = async () => {
    announce(await guard(actions.inviteDirectly(guest), AD.waitlist.inviteError))
    setGuest({ displayName: '', email: '' })
  }
  return (
    <>
      <GlassButton size="md" onClick={() => setOpen(true)}>{AD.waitlist.invite}</GlassButton>
      {open && (
        <ConfirmDialog form title={AD.waitlist.inviteTitle} confirm={AD.waitlist.invite} disabled={!guest.displayName.trim() || !guest.email.trim()} onConfirm={invite} onClose={() => setOpen(false)}>
          <TextField label={AD.waitlist.name} name="direct-name" value={guest.displayName} onChange={(displayName) => setGuest((current) => ({ ...current, displayName }))} />
          <TextField label={AD.waitlist.email} name="direct-email" type="email" value={guest.email} onChange={(email) => setGuest((current) => ({ ...current, email }))} />
        </ConfirmDialog>
      )}
    </>
  )
}

function WaitlistPage() {
  const waitlist = useStore((s) => s.waitlist)
  const inviteDays = useStore((s) => s.settings.inviteDays)
  const mailOff = useStore((s) => s.settings.mailTransport === null)
  const [filter, setFilter] = useState<RequestFilter>('pending')
  const [dialog, setDialog] = useState<RequestDialog>(null)
  const [note, setNote] = useState('')
  const [sendEmail, setSendEmail] = useState(true)
  const filtered = useMemo(() => filter === 'all' ? waitlist : waitlist.filter(({ status, linkedAccount }) =>
    status === filter || (filter === 'approved' && linkedAccount && status === 'registered')), [filter, waitlist])
  const shown = usePaged(filtered, filter)
  const close = () => setDialog(null)
  const linkOf = (request: WaitlistRequest) => `${location.origin}/register?token=${request.invitation?.token ?? ''}`
  const send = async (request: WaitlistRequest, again: boolean) => announce(await guard(actions[again ? 'resendInvitation' : 'approve'](request.id), AD.common.error))
  const reject = async (request: WaitlistRequest) => {
    await guard(actions.reject(request.id, note, sendEmail), AD.common.error)
    toast.success(AD.waitlist.rejectedToast)
  }
  const then = (work: Promise<unknown>, message: string) => void work.then(() => toast.success(message), () => toast.error(AD.common.error))
  return (
    <>
      {mailOff && <Notice tone="warn">{AD.waitlist.mailOff}</Notice>}
      <Panel toolbar={(
        <GlassStrip
          aria-label={AD.waitlist.filter}
          value={filter}
          onValueChange={(value: RequestFilter) => setFilter(value)}
          options={[
            { value: 'pending', label: AD.waitlist.pending },
            { value: 'approved', label: AD.waitlist.approved },
            { value: 'rejected', label: AD.waitlist.rejected },
            { value: 'all', label: AD.waitlist.all },
          ]}
          size="md"
        />
      )}>
        {filtered.length === 0 ? <Empty title={AD.waitlist.empty} /> : (
          <div data-paged="">
            <div className="librarian-requests">
              {shown.items.map((request) => (
                <RequestCard
                  key={request.id}
                  request={request}
                  onApprove={() => setDialog({ kind: 'approve', request })}
                  onReject={() => { setNote(''); setSendEmail(true); setDialog({ kind: 'reject', request }) }}
                  onReopen={() => then(actions.reopen(request.id), AD.waitlist.reopenedToast)}
                  onResend={() => setDialog({ kind: 'resend', request })}
                  onRevoke={() => request.linkedAccount ? setDialog({ kind: 'revoke', request }) : then(actions.revokeWaitlist(request.id), AD.waitlist.revokedToast)}
                  onCopy={() => copyInvitation(linkOf(request))}
                />
              ))}
            </div>
            <ListPager page={shown.page} pages={shown.pages} step={shown.step} label="Waiting-list pages" />
          </div>
        )}
      </Panel>
      {(dialog?.kind === 'approve' || dialog?.kind === 'resend') && (
        <ConfirmDialog
          title={dialog.kind === 'resend' ? AD.waitlist.resendTitle(dialog.request.displayName) : AD.waitlist.approveTitle(dialog.request.displayName)}
          text={dialog.request.linkedAccount ? AD.waitlist.grantText(dialog.request.email) : AD.waitlist.approveText(dialog.request.email, inviteDays)}
          confirm={dialog.kind === 'resend' ? AD.waitlist.resend : AD.waitlist.approve}
          onConfirm={() => send(dialog.request, dialog.kind === 'resend')}
          onClose={close}
        />
      )}
      {dialog?.kind === 'revoke' && (
        <ConfirmDialog
          title={AD.waitlist.revokeTitle(dialog.request.displayName)}
          confirm={AD.waitlist.revokeAccess}
          onConfirm={async () => {
            await guard(actions.revokeWaitlist(dialog.request.id), AD.common.error)
            toast.success(AD.waitlist.accessRevoked)
          }}
          onClose={close}
        />
      )}
      {dialog?.kind === 'reject' && (
        <ConfirmDialog form title={AD.waitlist.rejectTitle(dialog.request.displayName)} confirm={AD.waitlist.reject} onConfirm={() => reject(dialog.request)} onClose={close}>
          <TextArea label={AD.waitlist.rejectNote} name="reject-note" value={note} onChange={setNote} optional rows={3} />
          <Checkbox checked={sendEmail} onChange={setSendEmail} label={AD.waitlist.sendEmail} color="#0a6cff" />
        </ConfirmDialog>
      )}
    </>
  )
}

type CardProps = { request: WaitlistRequest; onApprove: () => void; onReject: () => void; onReopen: () => void; onResend: () => void; onRevoke: () => void; onCopy: () => void }

function RequestCard({ request, onApprove, onReject, onReopen, onResend, onRevoke, onCopy }: CardProps) {
  const { invitation, status } = request
  const invited = !request.linkedAccount && status === 'approved' && invitation && !invitation.revokedAt
  return (
    <article className="librarian-request-card">
      <Avatar name={request.displayName} size={44} />
      <div className="librarian-request-card__who">
        <h2>{request.displayName}</h2>
        <p className="handles"><span>@{request.desiredUsername}</span><span>{request.email}</span></p>
        {request.note && <blockquote>{request.note}</blockquote>}
      </div>
      <div className="librarian-request-card__state">
        {status === 'pending' && !request.emailVerified && <Chip tone="warn">{AD.waitlist.unverified}</Chip>}
        {status === 'approved' && !invitation && <Chip>{AD.waitlist.approved}</Chip>}
        {invited && <Chip>{AD.waitlist.expires(dayStamp(invitation.expiresAt))}</Chip>}
        {(status === 'registered' || status === 'expired' || status === 'withdrawn') && <Chip>{AD.waitlist[status]}</Chip>}
        <Stamp at={request.createdAt} />
      </div>
      <div className="librarian-request-card__actions">
        {status === 'pending' && (
          <>
            <GlassButton size="md" onClick={onReject}>{AD.waitlist.reject}</GlassButton>
            <GlassButton size="md" material="tinted" className={INK} onClick={onApprove}>{AD.waitlist.approve}</GlassButton>
          </>
        )}
        {invited && (
          <MoreMenu
            label={AD.common.more(request.displayName)}
            entries={[
              { label: AD.waitlist.copyLink, onSelect: onCopy },
              { label: AD.waitlist.resend, onSelect: onResend },
              '-',
              { label: AD.waitlist.revoke, onSelect: onRevoke, destructive: true },
            ]}
          />
        )}
        {request.linkedAccount && status === 'registered' && <GlassButton size="md" onClick={onRevoke}>{AD.waitlist.revokeAccess}</GlassButton>}
        {status === 'rejected' && <GlassButton size="md" onClick={onReopen}>{AD.waitlist.reopen}</GlassButton>}
      </div>
    </article>
  )
}

type MemberDialog = { kind: 'suspend' | 'make-admin' | 'remove-admin' | 'reset' | 'limit'; user: User } | null

function MembersPage() {
  const users = useStore((s) => s.users)
  const items = useStore((s) => s.items)
  const [query, setQuery] = useState('')
  const [dialog, setDialog] = useState<MemberDialog>(null)
  const [limit, setLimit] = useState('')
  const needle = query.trim().toLowerCase()
  const filtered = useMemo(() => users.filter((user) => `${user.displayName} ${user.username} ${user.email}`.toLowerCase().includes(needle)), [needle, users])
  const uploads = useMemo(() => {
    const count = new Map<number, number>()
    for (const item of items) if (isLive(item)) count.set(item.ownerId, (count.get(item.ownerId) ?? 0) + 1)
    return count
  }, [items])
  const shown = usePaged(filtered, needle)
  const settle = (result: { ok: boolean }, message: string) => { if (result.ok) toast.success(message); else toast.error(AD.members.lastAdmin) }
  const reactivate = (user: User) => settle(actions.setUserStatus(user.id, 'active'), AD.members.reactivatedToast)
  const openLimit = (user: User) => { setLimit(user.liveLimitOverride == null ? '' : String(user.liveLimitOverride)); setDialog({ kind: 'limit', user }) }
  const saveLimit = async (user: User) => {
    const value = limit.trim() === '' ? null : Number(limit)
    if (value !== null && value > 1000) { toast.error(AD.members.limitError); throw new Error('limit') }
    try { await actions.setUserLiveLimit(user.id, value) } catch (failure) { toast.error((failure as Error).message); throw failure }
    toast.success(AD.members.limitToast)
  }
  const run: Record<'suspend' | 'make-admin' | 'remove-admin' | 'reset', { title: (name: string) => string; text?: string; confirm: string; act: (user: User) => unknown }> = {
    suspend: { title: AD.members.suspendTitle, text: AD.members.suspendText, confirm: AD.members.suspend, act: (user) => settle(actions.setUserStatus(user.id, 'suspended'), AD.members.suspendedToast) },
    'make-admin': { title: AD.members.makeAdminTitle, text: AD.members.makeAdminText, confirm: AD.members.makeAdmin, act: (user) => settle(actions.setUserRole(user.id, 'admin'), AD.members.adminToast) },
    'remove-admin': { title: AD.members.removeAdminTitle, confirm: AD.members.removeAdmin, act: (user) => settle(actions.setUserRole(user.id, 'member'), AD.members.removedAdminToast) },
    reset: { title: AD.members.resetTitle, confirm: AD.members.sendReset, act: (user) => actions.sendPasswordResetFor(user.id).then(() => toast.success(AD.members.resetToast)) },
  }
  return (
    <>
      <Panel>
        <div className="librarian-search"><SearchField label={AD.members.search} name="member-search" value={query} onChange={setQuery} /></div>
        {filtered.length === 0 ? <Empty title={AD.members.noMembers} /> : (
          <div data-paged="">
            <div className="librarian-table-scroll">
              <table className="librarian-table">
                <thead><tr><th scope="col">{AD.members.member}</th><th scope="col">{AD.members.items}</th><th scope="col">{AD.members.downloads}</th><th scope="col">{AD.members.joined}</th><th /></tr></thead>
                <tbody>
                  {shown.items.map((user) => {
                    const cap = user.liveUnlimited ? '∞' : String(user.liveLimit ?? user.liveDefaultLimit ?? 10)
                    return (
                      <tr key={user.id}>
                        <td>
                          <span className="item-cell">
                            <Avatar name={user.displayName} size={36} />
                            <span className="item-cell__text">
                              <span className="item-cell__title">{user.displayName}{user.role === 'admin' && <Chip tone="accent">{AD.members.admin}</Chip>}{user.status === 'suspended' && <Chip tone="crit">{AD.members.suspended}</Chip>}</span>
                              <span className="item-cell__kind handles"><span>@{user.username}</span><span>{user.email}</span></span>
                            </span>
                          </span>
                        </td>
                        <td data-label={AD.members.items}>{uploads.get(user.id) ?? 0}</td>
                        <td data-label={AD.members.downloads} title={AD.members.allowance(user.liveUsed ?? 0, cap, user.liveResetAt ? stamp(user.liveResetAt) : '')}>{user.liveUsed ?? 0} / {cap}</td>
                        <td className="librarian-mid">{monthStamp(user.createdAt)}</td>
                        <td>
                          <MoreMenu
                            label={AD.common.more(user.displayName)}
                            entries={[
                              { label: AD.members.sendReset, onSelect: () => setDialog({ kind: 'reset', user }) },
                              user.role === 'member' && { label: AD.members.setLimit, onSelect: () => openLimit(user) },
                              '-',
                              user.role === 'member' ? { label: AD.members.makeAdmin, onSelect: () => setDialog({ kind: 'make-admin', user }) } : { label: AD.members.removeAdmin, onSelect: () => setDialog({ kind: 'remove-admin', user }), destructive: true },
                              user.status === 'active' ? { label: AD.members.suspend, onSelect: () => setDialog({ kind: 'suspend', user }), destructive: true } : { label: AD.members.reactivate, onSelect: () => reactivate(user) },
                            ]}
                          />
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
            <ListPager page={shown.page} pages={shown.pages} step={shown.step} label="Member pages" />
          </div>
        )}
      </Panel>
      {dialog && dialog.kind !== 'limit' && (
        <ConfirmDialog title={run[dialog.kind].title(dialog.user.displayName)} text={run[dialog.kind].text} confirm={run[dialog.kind].confirm} onConfirm={() => run[dialog.kind as 'reset'].act(dialog.user)} onClose={() => setDialog(null)} />
      )}
      {dialog?.kind === 'limit' && (
        <ConfirmDialog form title={AD.members.limitTitle(dialog.user.displayName)} confirm={AD.members.save} onConfirm={() => saveLimit(dialog.user)} onClose={() => setDialog(null)}>
          <TextField label={AD.members.limitLabel} name="member-live-limit" type="number" value={limit} onChange={setLimit} placeholder={AD.members.limitDefault(dialog.user.liveDefaultLimit ?? 10)} />
        </ConfirmDialog>
      )}
    </>
  )
}

const useTrashView = () => useRoute().query.get('view') === 'trash'

function ItemsView() {
  return (
    <GlassStrip
      aria-label={AD.items.view}
      value={useTrashView() ? 'trash' : 'library'}
      onValueChange={(next: 'library' | 'trash') => navigate(next === 'trash' ? '/admin/items?view=trash' : '/admin/items', { keep: true })}
      options={[{ value: 'library', label: FILES.libraryTab }, { value: 'trash', label: FILES.trashTab }]}
      size="md"
    />
  )
}

function ItemsPage() {
  const items = useStore((s) => s.items)
  const users = useStore((s) => s.users)
  const inTrash = useTrashView()
  const source = useMemo(() => items.filter((item) => (item.deletedAt !== null) === inTrash), [items, inTrash])
  const ownerName = useCallback((item: Item) => nameOf(users, item.ownerId), [users])
  const finder = useItemFinder(source, { ownerName, resetKey: String(inTrash) })
  const { paged } = finder
  const selection = useSelection(finder.results)
  const moderate = async (action: Moderation, list: Item[]) => {
    const { done, failed } = await runEach(list, (item) => actions.moderateItem(item.id, action))
    if (done.length && action === 'remove') toast(FILES.trashed(done.length), { action: { label: FILES.undo, onAction: () => void restoreItems(done) } })
    else if (done.length) toast.success(action === 'unpublish' ? AD.items.privateToast : AD.items.publicToast)
    if (failed) toast.error(FILES.failed(failed))
  }
  return (
    <Panel>
      <ItemFinder finder={finder} label="Search items" visibility state />
      {paged.total === 0 ? <NothingFound finder={finder} empty={inTrash ? FILES.trashEmpty : AD.items.empty} /> : (
        <div data-paged="">
          <SelectionBar page={paged.items} selection={selection} trashed={inTrash} onModerate={moderate}><FinderRange finder={finder} /></SelectionBar>
          <div className="librarian-table-scroll">
            <table className="librarian-table">
              <thead><tr><th scope="col">{AD.items.item}</th><th scope="col">{AD.items.owner}</th><th scope="col">{AD.items.visibility}</th><th scope="col">{AD.items.worker}</th><th scope="col" className="librarian-wide">{AD.items.size}</th><th scope="col">{inTrash ? FILES.labels.deleted : AD.items.added}</th><th /></tr></thead>
              <tbody>{paged.items.map((item) => <ItemRow key={item.id} item={item} owner={ownerName(item)} selection={selection} onModerate={(action) => moderate(action, [item])} />)}</tbody>
            </table>
          </div>
          <ListPager page={paged.page} pages={paged.pages} step={paged.step} label="Item pages" />
        </div>
      )}
    </Panel>
  )
}

function StateChip({ state }: { state: WorkerState }) {
  return state === 'succeeded' ? null : <Chip tone={WORKER_LOOK[state].tone}>{WORKER_LOOK[state].label}</Chip>
}

function ItemRow({ item, owner, selection, onModerate }: { item: Item; owner: string; selection: Selection; onModerate: (action: Moderation) => Promise<void> }) {
  const files = useFileActions(item, { onModerate })
  return (
    <tr data-selected={selection.has(item.id) || undefined} {...files.rowProps}>
      <td><span className="item-cell"><SelectBox item={item} selection={selection} /><ItemCell item={item} /></span></td>
      <td>{owner}</td>
      <td><VisibilityChip visibility={item.visibility} /></td>
      <td><StateChip state={item.job.state} /></td>
      <td className="librarian-wide">{formatSize(item.file.size)}</td>
      <td><Stamp at={item.deletedAt ?? item.createdAt} /></td>
      <td>{files.menu}{files.dialogs}</td>
    </tr>
  )
}

function WorkerPage() {
  const items = useStore((s) => s.items)
  const worker = useStore((s) => s.worker)
  const settings = useStore((s) => s.settings)
  const live = useMemo(() => items.filter(isLive), [items])
  const finder = useItemFinder(live)
  const { paged } = finder
  const count = (...states: WorkerState[]) => live.filter((item) => states.includes(item.job.state)).length
  return (
    <>
      <div className="stats">
        <Stat label={WORKER_LOOK.queued.label} value={count('queued')} />
        <Stat label={AD.worker.running} value={count('extracting', 'enriching')} />
        <Stat label={WORKER_LOOK.succeeded.label} value={count('succeeded')} />
        <Stat label={WORKER_LOOK.needs_review.label} value={count('needs_review')} tone={count('needs_review') ? 'warn' : undefined} />
        <Stat label={WORKER_LOOK.failed.label} value={count('failed')} tone={count('failed') ? 'crit' : undefined} />
      </div>
      <Panel title={AD.nav.worker} actions={<OnlineChip online={worker.online} />}>
        <Facts rows={[
          [AD.worker.model, worker.model],
          [AD.worker.version, worker.version],
          [AD.worker.mode, settings.llmEnabled ? AD.worker.modeModel : AD.worker.modeLocal],
          [AD.worker.concurrency, settings.workerConcurrency],
          ...(worker.online ? [] : [[AD.worker.heartbeat, <Stamp at={worker.lastHeartbeat} />] as const]),
        ]} />
      </Panel>
      <Panel title={AD.worker.jobs}>
        <ItemFinder finder={finder} label="Search jobs" state />
        {paged.total === 0 ? <NothingFound finder={finder} empty={AD.worker.noJobs} /> : (
          <div data-paged="">
            <div className="file-bar"><FinderRange finder={finder} /></div>
            <div className="librarian-table-scroll">
              <table className="librarian-table">
                <thead><tr><th scope="col">{AD.items.item}</th><th scope="col">{AD.worker.state}</th><th scope="col">{AD.worker.attempts}</th><th scope="col" className="librarian-wide">{AD.worker.started}</th><th scope="col">{AD.worker.finished}</th><th /></tr></thead>
                <tbody>
                  {paged.items.map((item) => {
                    const { state, errorCode, attempts, maxAttempts, startedAt, finishedAt } = item.job
                    return (
                      <tr key={item.id}>
                        <td><ItemCell item={item} /></td>
                        <td><Chip tone={WORKER_LOOK[state].tone} title={errorCode ?? undefined}>{WORKER_LOOK[state].label}</Chip>{errorCode && <span className="librarian-error mono">{errorCode}</span>}</td>
                        <td data-label={AD.worker.attempts}>{maxAttempts ? `${attempts} of ${maxAttempts}` : ''}</td>
                        <td className="librarian-wide">{startedAt ? <Stamp at={startedAt} /> : null}</td>
                        <td data-label={AD.worker.finished}>{finishedAt ? <Stamp at={finishedAt} /> : null}</td>
                        <td>{!isBusy(state) && state !== 'succeeded' && <GlassButton size="md" onClick={() => void retryItem(item)}>{AD.worker.retry}</GlassButton>}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
            <ListPager page={paged.page} pages={paged.pages} step={paged.step} label="Job pages" />
          </div>
        )}
      </Panel>
    </>
  )
}

type NumberKey = 'maxFileMiB' | 'quotaGiB' | 'coverMaxMiB' | 'inviteDays' | 'resetMinutes' | 'softDeleteDays' | 'rejectCooldownDays' | 'workerConcurrency'

const LIMITS: { key: NumberKey; label: string; unit: string }[] = [
  { key: 'maxFileMiB', label: AD.settings.uploadLimit, unit: 'MiB' },
  { key: 'quotaGiB', label: AD.settings.memberQuota, unit: 'GiB' },
  { key: 'coverMaxMiB', label: AD.settings.coverLimit, unit: 'MiB' },
  { key: 'inviteDays', label: AD.settings.invitationExpiry, unit: 'days' },
  { key: 'resetMinutes', label: AD.settings.resetExpiry, unit: 'min' },
  { key: 'softDeleteDays', label: AD.settings.softDelete, unit: 'days' },
  { key: 'rejectCooldownDays', label: AD.settings.cooldown, unit: 'days' },
]
const NUMBERS: NumberKey[] = [...LIMITS.map(({ key }) => key), 'workerConcurrency']
const ZERO_ALLOWED = new Set<NumberKey>(['softDeleteDays', 'rejectCooldownDays'])

function SettingsPage() {
  const saved = useStore((s) => s.settings)
  const [changes, setChanges] = useState<Partial<Settings>>({})
  const [done, setDone] = useState('')
  const draft = { ...saved, ...changes }
  const current = JSON.stringify(draft)
  const set = (patch: Partial<Settings>) => setChanges((before) => ({ ...before, ...patch }))
  const wrong = (key: NumberKey) => !Number.isInteger(draft[key]) || draft[key] < (ZERO_ALLOWED.has(key) ? 0 : 1)
  const save = async () => {
    await actions.saveSettings(changes)
    setChanges({})
    setDone(current)
  }
  const number = (key: NumberKey, label: string, unit?: string) => (
    <NumberRow key={key} name={key} label={label} unit={key === 'softDeleteDays' && draft[key] === 0 ? AD.settings.never : unit} value={String(draft[key])} onChange={(value) => set({ [key]: Number(value) })} error={wrong(key) ? AD.settings.invalid : null} />
  )
  return (
    <>
      <div className="pair pair--top">
        <Panel title={AD.settings.limits}><Rows>{LIMITS.map(({ key, label, unit }) => number(key, label, unit))}</Rows></Panel>
        <div>
          <Panel title={AD.settings.access}>
            <Rows>
              <SwitchRow label={AD.settings.registrationOpen} checked={draft.registrationOpen} onChange={(registrationOpen) => set({ registrationOpen })} />
              <SwitchRow label={AD.settings.emailVerification} checked={draft.emailVerification} onChange={(emailVerification) => set({ emailVerification })} />
            </Rows>
          </Panel>
          <Panel title={AD.settings.worker}>
            <Rows>
              <SwitchRow label={AD.settings.modelCalls} checked={draft.llmEnabled} onChange={(llmEnabled) => set({ llmEnabled })} />
              {number('workerConcurrency', AD.settings.concurrency)}
            </Rows>
          </Panel>
          <div className="librarian-save">
            <GlassActionButton size="lg" material="tinted" className={INK} resetKey={current} disabled={NUMBERS.some(wrong) || (current === JSON.stringify(saved) && current !== done)} onAction={save} pendingLabel={AD.settings.saving} successLabel={AD.settings.saved} errorLabel={AD.settings.notSaved}>
              {AD.settings.save}
            </GlassActionButton>
          </div>
        </div>
      </div>
      <Outbox transport={saved.mailTransport} />
    </>
  )
}

const TEMPLATE_NAMES: Record<MailTemplate, string> = {
  email_verification: 'Email verification',
  waitlist_received: 'Request received',
  admin_new_request: 'New request',
  waitlist_approved: 'Invitation',
  waitlist_rejected: 'Request rejected',
  password_reset: 'Password reset',
  welcome: 'Welcome',
}

const MAIL_TONE: Record<Mail['status'], 'neutral' | 'good' | 'crit'> = { queued: 'neutral', sending: 'neutral', sent: 'good', failed: 'crit', cancelled: 'neutral' }

type Letter = Mail & { subject: string; body: string }

function Outbox({ transport }: { transport: Settings['mailTransport'] }) {
  const outbox = useStore((s) => s.outbox)
  const mails = usePaged(outbox)
  const [open, setOpen] = useState<Letter | null>(null)
  const read = (mail: Mail) => void send(`/api/v2/admin/outbox/${mail.id}`, 'GET').then((letter) => setOpen({ ...mail, ...letter }), (failure: Error) => toast.error(failure.message))
  return (
    <Panel title={AD.settings.mail} actions={<Chip tone={transport ? 'neutral' : 'warn'}>{transport ?? AD.settings.mailOff}</Chip>}>
      {outbox.length === 0 ? <Empty title={AD.settings.noMail} /> : (
        <div data-paged="">
          <div className="librarian-table-scroll">
            <table className="librarian-table">
              <thead><tr><th scope="col">{AD.settings.message}</th><th scope="col">{AD.settings.recipient}</th><th scope="col">{AD.settings.status}</th><th scope="col">{AD.settings.time}</th></tr></thead>
              <tbody>
                {mails.items.map((mail) => (
                  <tr key={mail.id}>
                    <td><button type="button" className="item-cell__title" onClick={() => read(mail)}>{TEMPLATE_NAMES[mail.template]}</button></td>
                    <td>{mail.recipient}</td>
                    <td><Chip tone={MAIL_TONE[mail.status]}>{AD.settings[mail.status]}</Chip></td>
                    <td><Stamp at={mail.createdAt} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <ListPager page={mails.page} pages={mails.pages} step={mails.step} label="Mail pages" />
        </div>
      )}
      {open && (
        <GlassDialog open onOpenChange={(next: boolean) => !next && setOpen(null)}>
          <GlassDialogContent>
            <GlassDialogTitle>{TEMPLATE_NAMES[open.template]}</GlassDialogTitle>
            <Facts rows={[[AD.settings.recipient, open.recipient], [AD.settings.subject, open.subject]]} />
            <pre className="librarian-mail">{open.body}</pre>
            <GlassDialogFooter><GlassDialogClose>{AD.common.close}</GlassDialogClose></GlassDialogFooter>
          </GlassDialogContent>
        </GlassDialog>
      )}
    </Panel>
  )
}

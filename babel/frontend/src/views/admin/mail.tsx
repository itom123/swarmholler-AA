import { useState } from 'react'
import { GlassDialog, GlassDialogClose, GlassDialogContent, GlassDialogFooter, GlassDialogTitle } from '@/components/liquid-glass/glass-dialog'
import { toast } from '@/app/toast'
import { AD } from '@/copy/admin'
import { usePaged } from '@/library/paging'
import { actions, send, useStore, type Mail, type MailTemplate } from '@/proto/store'
import { Chip, Empty, Facts, Panel, Stamp } from '@/ui/kit'
import { ListPager } from '@/ui/ListPager'
import { MoreMenu } from '@/ui/MoreMenu'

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

export function TransportChip() {
  const transport = useStore((s) => s.settings.mailTransport)
  return <Chip tone={transport === 'smtp' || transport === 'cloudflare' ? 'good' : 'warn'} dot>{transport ? AD.mail.transport[transport] : AD.mail.off}</Chip>
}

export function MailPage() {
  const outbox = useStore((s) => s.outbox)
  const mails = usePaged(outbox)
  const [open, setOpen] = useState<Letter | null>(null)
  const read = (mail: Mail) => void send(`/api/v2/admin/outbox/${mail.id}`, 'GET').then((letter) => setOpen({ ...mail, ...letter }), (failure: Error) => toast.error(failure.message))
  const change = (mail: Mail, action: 'retry' | 'cancel', done: string) => void actions.changeMail(mail.id, action).then(() => toast.success(done), (failure: Error) => toast.error(failure.message))
  return (
    <Panel>
      {outbox.length === 0 ? <Empty title={AD.mail.empty} /> : (
        <div data-paged="">
          <div className="librarian-table-scroll">
            <table className="librarian-table">
              <thead><tr><th scope="col">{AD.mail.message}</th><th scope="col">{AD.mail.recipient}</th><th scope="col">{AD.mail.status}</th><th scope="col">{AD.mail.time}</th><th /></tr></thead>
              <tbody>
                {mails.items.map((mail) => (
                  <tr key={mail.id}>
                    <td><button type="button" className="item-cell__title" onClick={() => read(mail)}>{TEMPLATE_NAMES[mail.template]}</button></td>
                    <td>{mail.recipient}</td>
                    <td><Chip tone={MAIL_TONE[mail.status]}>{AD.mail[mail.status]}</Chip></td>
                    <td><Stamp at={mail.createdAt} /></td>
                    <td>
                      <MoreMenu
                        label={AD.common.more(`${TEMPLATE_NAMES[mail.template]}, ${mail.recipient}`)}
                        row
                        entries={[
                          { label: AD.mail.read, onSelect: () => read(mail) },
                          (mail.status === 'failed' || mail.status === 'cancelled') && { label: AD.mail.again, onSelect: () => change(mail, 'retry', AD.mail.againToast) },
                          mail.status === 'queued' && { label: AD.mail.cancel, onSelect: () => change(mail, 'cancel', AD.mail.cancelToast), destructive: true },
                        ]}
                      />
                    </td>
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
            <Facts rows={[[AD.mail.recipient, open.recipient], [AD.mail.subject, open.subject]]} />
            <pre className="librarian-mail">{open.body}</pre>
            <GlassDialogFooter><GlassDialogClose>{AD.common.close}</GlassDialogClose></GlassDialogFooter>
          </GlassDialogContent>
        </GlassDialog>
      )}
    </Panel>
  )
}

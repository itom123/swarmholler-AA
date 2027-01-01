import { AD } from '@/copy/admin'
import { moneyLeft, moneySpent } from '@/library/money'
import { soonStamp } from '@/library/time'
import { Chip, NumberSetting, Panel, Rows, Stamp, SwitchRow } from '@/ui/kit'

type Flags = { search_enabled: boolean; daily_dollars: number }
type Member = { id: number; name: string; username: string; searches: number; spent: number; left: number; lastAt: string }
export type DeepHost = {
  flags: Flags
  spent: number
  searches: number
  reset_at: number
  members: Member[]
  events: { at: string; outcome: string; results: number | null; duration_ms: number | null }[]
  has_key: boolean
  credit: number | null
  error: string | null
}

const D = AD.deep
const MOST = 100

function StateChip({ host }: { host: DeepHost }) {
  if (!host.has_key) return <Chip tone="warn" dot>{D.noKey}</Chip>
  if (!host.flags.search_enabled) return <Chip dot>{D.off}</Chip>
  if (host.error) return <Chip tone="warn" dot title={host.error}>{D.silent}</Chip>
  if (host.credit !== null && host.credit <= 0) return <Chip tone="warn" dot>{D.noCredit}</Chip>
  return <Chip tone="good" dot>{D.on}</Chip>
}

export function DeepIndexPanel({ host, busy, onSave }: { host: DeepHost; busy: boolean; onSave: (patch: Partial<Flags>) => Promise<unknown> }) {
  const { flags, members, credit } = host
  const isLow = credit !== null && credit < flags.daily_dollars
  return (
    <Panel title={D.title} id="deep-index" actions={<StateChip host={host} />}>
      <dl className="librarian-sums">
        <div data-tone={isLow ? 'warn' : undefined}><dt>{D.credit}</dt><dd>{credit === null ? '—' : moneyLeft(credit)}</dd></div>
        <div><dt>{D.spent}</dt><dd>{moneySpent(host.spent)}</dd></div>
        <div><dt>{D.searchesToday}</dt><dd>{host.searches}</dd></div>
        <div><dt>{D.resets}</dt><dd>{soonStamp(host.reset_at)}</dd></div>
      </dl>
      <Rows>
        <SwitchRow label={D.search} checked={flags.search_enabled} disabled={busy} onChange={(search_enabled) => void onSave({ search_enabled })} />
        <NumberSetting label={D.budget} name="deep-daily-budget" unit={D.perDay} money saved={flags.daily_dollars} most={MOST} disabled={!flags.search_enabled} onSave={(daily_dollars) => onSave({ daily_dollars })} />
      </Rows>
      {members.length > 0 && (
        <div className="librarian-table-scroll">
          <table className="librarian-table">
            <thead><tr><th scope="col">{D.member}</th><th scope="col">{D.searches}</th><th scope="col">{D.used}</th><th scope="col">{D.left}</th><th scope="col">{D.lastUsed}</th></tr></thead>
            <tbody>
              {members.map((member) => (
                <tr key={member.id}>
                  <td><span className="item-cell"><span className="item-cell__text"><span className="item-cell__title">{member.name}</span><span className="item-cell__kind">{member.username}</span></span></span></td>
                  <td data-label={D.searches}>{member.searches}</td>
                  <td data-label={D.used}>{moneySpent(member.spent)}</td>
                  <td data-label={D.left}>{moneyLeft(member.left)}</td>
                  <td><Stamp at={Date.parse(member.lastAt)} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  )
}
